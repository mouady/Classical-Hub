"""Service-level tests for auth — exercise services + repos with a real DB."""

import pyotp
import pytest

from app.features.auth.repositories import RecoveryCodeRepository, UserRepository
from app.features.auth.services import AuthenticationService, TwoFactorService

pytestmark = pytest.mark.service


def test_email_available_for_unused_address(test_app):
    with test_app.app_context():
        service = AuthenticationService()
        assert service.is_email_available("ghost@example.com") is True


def test_create_with_profile_persists_user(test_app):
    with test_app.app_context():
        service = AuthenticationService()
        user = service.create_with_profile(
            email="bob@example.com",
            password="bobpass",
            name="Bob",
            surname="Smith",
        )
        assert user.id is not None
        assert service.is_email_available("bob@example.com") is False


def _new_user(service, email):
    return service.create_with_profile(email=email, password="pass1234", name="Ada", surname="Lovelace")


def test_enable_two_factor_with_a_valid_code(test_app):
    with test_app.app_context():
        user = _new_user(AuthenticationService(), "enable2fa@example.com")
        service = TwoFactorService()
        secret = service.generate_secret()

        codes = service.enable(user, secret, pyotp.TOTP(secret).now())

        assert codes is not None and len(codes) == 10
        assert user.two_factor_enabled is True
        assert user.totp_secret == secret
        stored = RecoveryCodeRepository().get_by_user(user.id)
        assert len(stored) == 10
        assert all(code.code_hash not in codes for code in stored)
        assert all(any(rc.check_code(code) for rc in stored) for code in codes)


def test_enable_two_factor_with_an_invalid_code_changes_nothing(test_app):
    with test_app.app_context():
        user = _new_user(AuthenticationService(), "wrong2fa@example.com")
        service = TwoFactorService()
        secret = service.generate_secret()
        wrong = "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"

        assert service.enable(user, secret, wrong) is None
        assert user.two_factor_enabled is False
        assert user.totp_secret is None
        assert RecoveryCodeRepository().get_by_user(user.id) == []


def test_enable_two_factor_twice_keeps_the_first_secret(test_app):
    with test_app.app_context():
        user = _new_user(AuthenticationService(), "twice2fa@example.com")
        service = TwoFactorService()
        first = service.generate_secret()
        service.enable(user, first, pyotp.TOTP(first).now())
        second = service.generate_secret()

        assert service.enable(user, second, pyotp.TOTP(second).now()) is None
        assert user.totp_secret == first
        assert len(RecoveryCodeRepository().get_by_user(user.id)) == 10


def _stored_user(user_id):
    return UserRepository().get_by_id(user_id)


def test_recovery_code_works_once(test_app, user_with_2fa):
    with test_app.app_context():
        service = TwoFactorService()
        user = _stored_user(user_with_2fa.id)
        code = user_with_2fa.recovery_codes[0]

        assert service.use_recovery_code(user, code.upper().replace("-", "")) is True
        assert service.use_recovery_code(user, code) is False
        unused = RecoveryCodeRepository().get_unused_by_user(user.id)
        assert len(unused) == 9
        used = [rc for rc in RecoveryCodeRepository().get_by_user(user.id) if rc.used_at is not None]
        assert len(used) == 1 and used[0].check_code(code)


def test_unknown_recovery_code_is_rejected(test_app, user_with_2fa):
    with test_app.app_context():
        user = _stored_user(user_with_2fa.id)
        unknown = "fffff-fffff" if "fffff-fffff" not in user_with_2fa.recovery_codes else "eeeee-eeeee"

        assert TwoFactorService().use_recovery_code(user, unknown) is False
        assert TwoFactorService().use_recovery_code(user, "not-a-code") is False
        assert len(RecoveryCodeRepository().get_unused_by_user(user.id)) == 10


def test_verify_second_factor_accepts_totp_and_recovery_codes(test_app, user_with_2fa):
    with test_app.app_context():
        service = TwoFactorService()
        user = _stored_user(user_with_2fa.id)

        assert service.verify_second_factor(user, pyotp.TOTP(user_with_2fa.secret).now()) is True
        assert service.verify_second_factor(user, user_with_2fa.recovery_codes[1]) is True
        assert service.verify_second_factor(user, "") is False


def test_verify_second_factor_rejects_users_without_two_factor(test_app):
    with test_app.app_context():
        user = _new_user(AuthenticationService(), "plain2fa@example.com")

        assert TwoFactorService().verify_second_factor(user, "123456") is False
