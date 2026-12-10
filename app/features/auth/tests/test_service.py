"""Service-level tests for auth — exercise services + repos with a real DB."""

import time

import pyotp
import pytest
from flask_login import current_user

from app.features.auth.repositories import RecoveryCodeRepository, UserRepository
from app.features.auth.services import AuthenticationService, LoginResult, TwoFactorLoginResult, TwoFactorService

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


def _wrong_totp(secret):
    return "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"


def _start_two_factor_login(user_with_2fa, store, remember=False):
    return AuthenticationService().login(
        user_with_2fa.email, user_with_2fa.password, remember=remember, session_store=store
    )


def test_login_with_two_factor_waits_for_the_second_step(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}

        result = _start_two_factor_login(user_with_2fa, store, remember=True)

        assert result is LoginResult.TWO_FACTOR_REQUIRED
        assert not current_user.is_authenticated
        pending = store[TwoFactorService.PENDING_LOGIN_SESSION_KEY]
        assert pending["user_id"] == user_with_2fa.id
        assert pending["remember"] is True
        assert pending["attempts"] == 0


def test_login_without_two_factor_still_logs_in(test_app):
    with test_app.test_request_context():
        _new_user(AuthenticationService(), "plainlogin@example.com")
        store = {}

        result = AuthenticationService().login("plainlogin@example.com", "pass1234", session_store=store)

        assert result is LoginResult.SUCCESS
        assert current_user.is_authenticated
        assert store == {}


def test_failed_password_clears_a_previous_pending_login(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}
        _start_two_factor_login(user_with_2fa, store)

        result = AuthenticationService().login(user_with_2fa.email, "wrong", session_store=store)

        assert result is LoginResult.INVALID_CREDENTIALS
        assert store == {}


def test_complete_pending_login_with_a_valid_code(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}
        _start_two_factor_login(user_with_2fa, store)

        result = TwoFactorService().complete_pending_login(pyotp.TOTP(user_with_2fa.secret).now(), store)

        assert result is TwoFactorLoginResult.SUCCESS
        assert current_user.is_authenticated
        assert current_user.id == user_with_2fa.id
        assert store == {}


def test_complete_pending_login_with_an_invalid_code_counts_the_attempt(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}
        _start_two_factor_login(user_with_2fa, store)
        service = TwoFactorService()

        result = service.complete_pending_login(_wrong_totp(user_with_2fa.secret), store)

        assert result is TwoFactorLoginResult.INVALID_CODE
        assert not current_user.is_authenticated
        assert service.remaining_attempts(store) == TwoFactorService.MAX_ATTEMPTS - 1


def test_fifth_invalid_code_ends_the_pending_login(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}
        _start_two_factor_login(user_with_2fa, store)
        service = TwoFactorService()
        wrong = _wrong_totp(user_with_2fa.secret)

        results = [service.complete_pending_login(wrong, store) for _ in range(TwoFactorService.MAX_ATTEMPTS)]

        assert results[:-1] == [TwoFactorLoginResult.INVALID_CODE] * (TwoFactorService.MAX_ATTEMPTS - 1)
        assert results[-1] is TwoFactorLoginResult.TOO_MANY_ATTEMPTS
        assert store == {}
        assert service.complete_pending_login(pyotp.TOTP(user_with_2fa.secret).now(), store) is (
            TwoFactorLoginResult.EXPIRED
        )


def test_expired_pending_login_is_rejected(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}
        _start_two_factor_login(user_with_2fa, store)
        key = TwoFactorService.PENDING_LOGIN_SESSION_KEY
        store[key] = {**store[key], "started_at": int(time.time()) - TwoFactorService.PENDING_LOGIN_TTL - 1}

        result = TwoFactorService().complete_pending_login(pyotp.TOTP(user_with_2fa.secret).now(), store)

        assert result is TwoFactorLoginResult.EXPIRED
        assert not current_user.is_authenticated
        assert store == {}


def test_complete_pending_login_with_a_recovery_code_spends_it(test_app, user_with_2fa):
    with test_app.test_request_context():
        store = {}
        _start_two_factor_login(user_with_2fa, store)

        result = TwoFactorService().complete_pending_login(user_with_2fa.recovery_codes[0], store)

        assert result is TwoFactorLoginResult.SUCCESS
        assert len(RecoveryCodeRepository().get_unused_by_user(user_with_2fa.id)) == 9


def test_disable_two_factor_with_a_valid_code(test_app, user_with_2fa):
    with test_app.app_context():
        user = _stored_user(user_with_2fa.id)

        assert TwoFactorService().disable(user, pyotp.TOTP(user_with_2fa.secret).now()) is True
        assert user.two_factor_enabled is False
        assert user.totp_secret is None
        assert RecoveryCodeRepository().get_by_user(user.id) == []


def test_disable_two_factor_with_a_recovery_code(test_app, user_with_2fa):
    with test_app.app_context():
        user = _stored_user(user_with_2fa.id)

        assert TwoFactorService().disable(user, user_with_2fa.recovery_codes[3]) is True
        assert user.two_factor_enabled is False
        assert RecoveryCodeRepository().get_by_user(user.id) == []


def test_disable_two_factor_with_an_invalid_code_keeps_it(test_app, user_with_2fa):
    with test_app.app_context():
        user = _stored_user(user_with_2fa.id)

        assert TwoFactorService().disable(user, _wrong_totp(user_with_2fa.secret)) is False
        assert user.two_factor_enabled is True
        assert user.totp_secret == user_with_2fa.secret
        assert len(RecoveryCodeRepository().get_unused_by_user(user.id)) == 10


def test_disable_two_factor_for_a_user_without_it(test_app):
    with test_app.app_context():
        user = _new_user(AuthenticationService(), "nodisable@example.com")

        assert TwoFactorService().disable(user, "123456") is False
        assert user.two_factor_enabled is False
