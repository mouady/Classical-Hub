"""Unit tests for the auth feature — pure logic, no Flask app, no DB."""

import pytest

from app.features.auth.models import RecoveryCode, User

pytestmark = pytest.mark.unit


def test_set_password_hashes_value():
    user = User(email="alice@example.com")
    user.set_password("secret")
    assert user.password != "secret"
    assert user.check_password("secret") is True


def test_check_password_rejects_wrong_value():
    user = User(email="alice@example.com")
    user.set_password("secret")
    assert user.check_password("nope") is False


def test_recovery_code_stores_only_a_hash():
    recovery_code = RecoveryCode(code="a1b2c-3d4e5")
    assert recovery_code.code_hash != "a1b2c-3d4e5"
    assert recovery_code.check_code("a1b2c-3d4e5") is True


def test_recovery_code_rejects_a_different_code():
    recovery_code = RecoveryCode(code="a1b2c-3d4e5")
    assert recovery_code.check_code("00000-00000") is False
