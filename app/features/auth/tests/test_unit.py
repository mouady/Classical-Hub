"""Unit tests for the auth feature — pure logic, no Flask app, no DB."""

import re
import time

import pyotp
import pytest

from app.features.auth.models import RecoveryCode, User
from app.features.auth.services import TwoFactorService

pytestmark = pytest.mark.unit

# 160-bit base32 secret, the length pyotp.random_base32() produces.
SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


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


def test_verify_code_accepts_the_current_code():
    secret = TwoFactorService.generate_secret()
    assert TwoFactorService.verify_code(secret, pyotp.TOTP(secret).now()) is True


def test_verify_code_accepts_the_previous_interval_and_spaces():
    secret = TwoFactorService.generate_secret()
    previous = pyotp.TOTP(secret).at(time.time() - 30)
    assert TwoFactorService.verify_code(secret, f" {previous[:3]} {previous[3:]} ") is True


def test_verify_code_rejects_an_old_code():
    secret = TwoFactorService.generate_secret()
    old = pyotp.TOTP(secret).at(time.time() - 300)
    assert TwoFactorService.verify_code(secret, old) is False


@pytest.mark.parametrize("code", ["", None, "12345", "1234567", "abcdef", "12a456"])
def test_verify_code_rejects_malformed_codes(code):
    assert TwoFactorService.verify_code(TwoFactorService.generate_secret(), code) is False


def test_verify_code_rejects_a_missing_secret():
    assert TwoFactorService.verify_code(None, "123456") is False


def test_provisioning_uri_includes_issuer_email_and_secret():
    uri = TwoFactorService.provisioning_uri(SECRET, "alice@example.com")
    assert uri.startswith("otpauth://totp/")
    assert "Classical-Hub" in uri
    assert "alice%40example.com" in uri
    assert f"secret={SECRET}" in uri


def test_qr_data_uri_is_an_svg_image():
    uri = TwoFactorService.provisioning_uri(SECRET, "alice@example.com")
    assert TwoFactorService.qr_data_uri(uri).startswith("data:image/svg+xml")


def test_format_secret_groups_by_four():
    assert TwoFactorService.format_secret(SECRET) == "JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP"


def test_generate_recovery_codes_returns_ten_distinct_codes():
    codes = TwoFactorService.generate_recovery_codes()
    assert len(codes) == 10
    assert len(set(codes)) == 10
    assert all(re.fullmatch(r"[0-9a-f]{5}-[0-9a-f]{5}", code) for code in codes)


@pytest.mark.parametrize(
    "raw",
    ["a1b2c-3d4e5", "A1B2C-3D4E5", "a1b2c3d4e5", " a1b2c - 3d4e5 ", "A1B2C3D4E5\n"],
)
def test_normalize_recovery_code_accepts_common_variants(raw):
    assert TwoFactorService.normalize_recovery_code(raw) == "a1b2c-3d4e5"


@pytest.mark.parametrize("raw", [None, "", "123456", "a1b2c-3d4e", "g1b2c-3d4e5", "a1b2c--3d4e5"])
def test_normalize_recovery_code_rejects_other_shapes(raw):
    assert TwoFactorService.normalize_recovery_code(raw) is None


@pytest.mark.parametrize("code", ["123456", " 123 456 "])
def test_is_totp_code_recognises_six_digits(code):
    assert TwoFactorService.is_totp_code(code) is True


@pytest.mark.parametrize("code", [None, "", "12345", "1234567", "a1b2c-3d4e5", "a1b2c3d4e5"])
def test_is_totp_code_rejects_recovery_codes_and_other_values(code):
    assert TwoFactorService.is_totp_code(code) is False
