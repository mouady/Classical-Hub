import os
import re
import secrets
import time
from datetime import datetime, timezone
from enum import Enum

import pyotp
import segno
from flask import session
from flask_login import current_user, login_user
from splent_framework.configuration.configuration import uploads_folder_name
from splent_framework.services.BaseService import BaseService

from app.features.auth.models import User
from app.features.auth.repositories import RecoveryCodeRepository, UserRepository
from app.features.profile.models import UserProfile
from app.features.profile.repositories import UserProfileRepository


class LoginResult(Enum):
    SUCCESS = "success"
    TWO_FACTOR_REQUIRED = "two_factor_required"
    INVALID_CREDENTIALS = "invalid_credentials"


class TwoFactorLoginResult(Enum):
    SUCCESS = "success"
    INVALID_CODE = "invalid_code"
    EXPIRED = "expired"
    TOO_MANY_ATTEMPTS = "too_many_attempts"


class AuthenticationService(BaseService):
    def __init__(self):
        super().__init__(UserRepository())
        self.user_profile_repository = UserProfileRepository()

    def login(self, email, password, remember=True, session_store=None) -> LoginResult:
        store = session if session_store is None else session_store
        two_factor_service = TwoFactorService()
        two_factor_service.clear_pending_login(store)
        user = self.repository.get_by_email(email)
        if user is None or not user.check_password(password):
            return LoginResult.INVALID_CREDENTIALS
        if user.two_factor_enabled:
            two_factor_service.start_pending_login(user, remember, store)
            return LoginResult.TWO_FACTOR_REQUIRED
        login_user(user, remember=remember)
        return LoginResult.SUCCESS

    def is_email_available(self, email: str) -> bool:
        return self.repository.get_by_email(email) is None

    def create_with_profile(self, **kwargs):
        try:
            email = kwargs.pop("email", None)
            password = kwargs.pop("password", None)
            name = kwargs.pop("name", None)
            surname = kwargs.pop("surname", None)

            if not email:
                raise ValueError("Email is required.")
            if not password:
                raise ValueError("Password is required.")
            if not name:
                raise ValueError("Name is required.")
            if not surname:
                raise ValueError("Surname is required.")

            user_data = {"email": email, "password": password}

            profile_data = {
                "name": name,
                "surname": surname,
            }

            user = self.create(commit=False, **user_data)
            profile_data["user_id"] = user.id
            self.user_profile_repository.create(**profile_data)
            self.repository.session.commit()
        except Exception as exc:
            self.repository.session.rollback()
            raise exc
        return user

    def get_authenticated_user(self) -> User | None:
        if current_user.is_authenticated:
            return current_user
        return None

    def get_authenticated_user_profile(self) -> UserProfile | None:
        if current_user.is_authenticated:
            return current_user.profile
        return None

    def temp_folder_by_user(self, user: User) -> str:
        return os.path.join(uploads_folder_name(), "temp", str(user.id))


class TwoFactorService(BaseService):
    """TOTP second factor: secrets, QR codes, code verification and recovery codes.

    The static methods are pure helpers (no database), so they can be unit tested on their own.
    """

    ISSUER = "Classical-Hub"
    RECOVERY_CODES_COUNT = 10
    # Accept the code of the previous and next 30-second interval to absorb clock drift.
    VALID_WINDOW = 1
    PENDING_LOGIN_SESSION_KEY = "two_factor_pending"
    PENDING_LOGIN_TTL = 300
    MAX_ATTEMPTS = 5

    def __init__(self):
        super().__init__(UserRepository())
        self.recovery_code_repository = RecoveryCodeRepository()

    @staticmethod
    def generate_secret() -> str:
        return pyotp.random_base32()

    @staticmethod
    def provisioning_uri(secret: str, email: str) -> str:
        return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=TwoFactorService.ISSUER)

    @staticmethod
    def qr_data_uri(uri: str) -> str:
        """Render *uri* as a QR code in an SVG ``data:`` URI, ready for an ``<img src>``."""
        return segno.make(uri, error="m").svg_data_uri(scale=5, border=2, light="white")

    @staticmethod
    def format_secret(secret: str) -> str:
        """Split the secret in groups of four characters so it is easier to type by hand."""
        return " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))

    @staticmethod
    def verify_code(secret: str | None, code: str | None) -> bool:
        if not secret or not code:
            return False
        code = "".join(code.split())
        if not re.fullmatch(r"\d{6}", code):
            return False
        return pyotp.TOTP(secret).verify(code, valid_window=TwoFactorService.VALID_WINDOW)

    @staticmethod
    def generate_recovery_codes(count: int = RECOVERY_CODES_COUNT) -> list[str]:
        """Return *count* distinct codes shaped like ``a1b2c-3d4e5``."""
        codes: list[str] = []
        while len(codes) < count:
            raw = secrets.token_hex(5)
            code = f"{raw[:5]}-{raw[5:]}"
            if code not in codes:
                codes.append(code)
        return codes

    def enable(self, user: User, secret: str, code: str) -> list[str] | None:
        """Turn on 2FA for *user* once *code* proves their app holds *secret*.

        Returns the plain recovery codes, which are not stored anywhere and must be shown
        to the user right away, or ``None`` when 2FA is already on or the code is wrong.
        """
        if user.two_factor_enabled or not self.verify_code(secret, code):
            return None

        recovery_codes = self.generate_recovery_codes()
        try:
            user.totp_secret = secret
            user.two_factor_enabled = True
            user.recovery_codes.clear()
            for recovery_code in recovery_codes:
                self.recovery_code_repository.create(commit=False, user_id=user.id, code=recovery_code)
            self.repository.session.commit()
        except Exception:
            self.repository.session.rollback()
            raise
        return recovery_codes

    @staticmethod
    def is_totp_code(code: str | None) -> bool:
        return bool(code) and re.fullmatch(r"\d{6}", "".join(code.split())) is not None

    @staticmethod
    def normalize_recovery_code(code: str | None) -> str | None:
        if not code:
            return None
        normalized = "".join(code.split()).lower()
        if re.fullmatch(r"[0-9a-f]{10}", normalized):
            normalized = f"{normalized[:5]}-{normalized[5:]}"
        return normalized if re.fullmatch(r"[0-9a-f]{5}-[0-9a-f]{5}", normalized) else None

    def use_recovery_code(self, user: User, code: str | None) -> bool:
        normalized = self.normalize_recovery_code(code)
        if normalized is None:
            return False
        for recovery_code in self.recovery_code_repository.get_unused_by_user(user.id):
            if recovery_code.check_code(normalized):
                recovery_code.used_at = datetime.now(timezone.utc)
                self.repository.session.commit()
                return True
        return False

    def verify_second_factor(self, user: User, code: str | None) -> bool:
        if not user.two_factor_enabled:
            return False
        if self.is_totp_code(code):
            return self.verify_code(user.totp_secret, code)
        return self.use_recovery_code(user, code)

    def start_pending_login(self, user: User, remember: bool, session_store) -> None:
        session_store[self.PENDING_LOGIN_SESSION_KEY] = {
            "user_id": user.id,
            "remember": bool(remember),
            "started_at": int(time.time()),
            "attempts": 0,
        }

    def clear_pending_login(self, session_store) -> None:
        session_store.pop(self.PENDING_LOGIN_SESSION_KEY, None)

    def get_pending_login(self, session_store) -> dict | None:
        pending = session_store.get(self.PENDING_LOGIN_SESSION_KEY)
        if not isinstance(pending, dict):
            return None
        if time.time() - pending.get("started_at", 0) > self.PENDING_LOGIN_TTL:
            self.clear_pending_login(session_store)
            return None
        return pending

    def remaining_attempts(self, session_store) -> int:
        pending = self.get_pending_login(session_store)
        return 0 if pending is None else self.MAX_ATTEMPTS - pending["attempts"]

    def complete_pending_login(self, code: str | None, session_store) -> TwoFactorLoginResult:
        pending = self.get_pending_login(session_store)
        if pending is None:
            return TwoFactorLoginResult.EXPIRED
        user = self.repository.get_by_id(pending["user_id"])
        if user is None or not user.two_factor_enabled:
            self.clear_pending_login(session_store)
            return TwoFactorLoginResult.EXPIRED
        if self.verify_second_factor(user, code):
            self.clear_pending_login(session_store)
            login_user(user, remember=pending["remember"])
            return TwoFactorLoginResult.SUCCESS
        attempts = pending["attempts"] + 1
        if attempts >= self.MAX_ATTEMPTS:
            self.clear_pending_login(session_store)
            return TwoFactorLoginResult.TOO_MANY_ATTEMPTS
        session_store[self.PENDING_LOGIN_SESSION_KEY] = {**pending, "attempts": attempts}
        return TwoFactorLoginResult.INVALID_CODE

    def disable(self, user: User, code: str | None) -> bool:
        if not user.two_factor_enabled or not self.verify_second_factor(user, code):
            return False
        try:
            user.two_factor_enabled = False
            user.totp_secret = None
            user.recovery_codes.clear()
            self.repository.session.commit()
        except Exception:
            self.repository.session.rollback()
            raise
        return True
