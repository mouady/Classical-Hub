"""Repository-level tests for auth — UserRepository against the DB."""

import pytest

from app.features.auth.repositories import RecoveryCodeRepository, UserRepository

pytestmark = pytest.mark.repository


def test_get_by_email_returns_none_when_absent(test_app):
    with test_app.app_context():
        assert UserRepository().get_by_email("ghost@example.com") is None


def test_create_then_get_by_email(test_app):
    with test_app.app_context():
        repo = UserRepository()
        repo.create(email="dave@example.com", password="davepass")
        found = repo.get_by_email("dave@example.com")
        assert found is not None
        assert found.email == "dave@example.com"
        assert found.check_password("davepass") is True


def test_new_user_has_two_factor_disabled(test_app):
    with test_app.app_context():
        user = UserRepository().create(email="no2fa@example.com", password="pass")
        assert user.two_factor_enabled is False
        assert user.totp_secret is None
        assert user.recovery_codes == []


def test_recovery_codes_are_listed_by_user(test_app):
    with test_app.app_context():
        user = UserRepository().create(email="codes@example.com", password="pass")
        repo = RecoveryCodeRepository()
        repo.create(user_id=user.id, code="a1b2c-3d4e5")
        repo.create(user_id=user.id, code="f6a7b-8c9d0")

        codes = repo.get_by_user(user.id)

        assert len(codes) == 2
        assert all(code.used_at is None for code in codes)
        assert any(code.check_code("f6a7b-8c9d0") for code in codes)


def test_deleting_a_user_deletes_their_recovery_codes(test_app):
    with test_app.app_context():
        users = UserRepository()
        user = users.create(email="gone@example.com", password="pass")
        RecoveryCodeRepository().create(user_id=user.id, code="a1b2c-3d4e5")
        user_id = user.id

        users.delete(user_id)

        assert RecoveryCodeRepository().get_by_user(user_id) == []
