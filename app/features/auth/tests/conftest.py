from types import SimpleNamespace

import pyotp
import pytest

from app.features.auth.services import AuthenticationService, TwoFactorService

TWO_FACTOR_EMAIL = "twofactor@example.com"
TWO_FACTOR_PASSWORD = "twofactorpass"


@pytest.fixture
def user_with_2fa(test_app, test_client):
    with test_app.app_context():
        user = AuthenticationService().create_with_profile(
            email=TWO_FACTOR_EMAIL, password=TWO_FACTOR_PASSWORD, name="Tess", surname="Factor"
        )
        service = TwoFactorService()
        secret = service.generate_secret()
        recovery_codes = service.enable(user, secret, pyotp.TOTP(secret).now())
        return SimpleNamespace(
            id=user.id,
            email=TWO_FACTOR_EMAIL,
            password=TWO_FACTOR_PASSWORD,
            secret=secret,
            recovery_codes=recovery_codes,
        )
