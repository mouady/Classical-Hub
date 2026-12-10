from splent_framework.seeders.BaseSeeder import BaseSeeder

from app.features.auth.models import User
from app.features.profile.models import UserProfile

SEEDED_TOTP_SECRET = "UFMNPKDJQX33TDR4GKGLFYGMCPPAMFDT"

_SEEDED_USERS = (
    {
        "email": "user1@example.com",
        "password": "1234",
        "name": "John",
        "surname": "Doe",
        "two_factor_enabled": False,
        "totp_secret": None,
    },
    {
        "email": "user2@example.com",
        "password": "1234",
        "name": "Jane",
        "surname": "Doe",
        "two_factor_enabled": False,
        "totp_secret": None,
    },
    {
        "email": "user3@example.com",
        "password": "tess-factor-2fa",
        "name": "Tess",
        "surname": "Factor",
        "two_factor_enabled": True,
        "totp_secret": SEEDED_TOTP_SECRET,
    },
)


class AuthSeeder(BaseSeeder):

    priority = 1  # Higher priority

    def run(self):
        for spec in _SEEDED_USERS:
            user = User.query.filter_by(email=spec["email"]).first()
            if user is None:
                user = User(
                    email=spec["email"],
                    password=spec["password"],
                    two_factor_enabled=spec["two_factor_enabled"],
                    totp_secret=spec["totp_secret"],
                )
                user = self.seed([user])[0]

            profile = UserProfile.query.filter_by(user_id=user.id).first()
            if profile is None:
                profile = UserProfile(
                    user_id=user.id,
                    orcid="",
                    affiliation="Some University",
                    name=spec["name"],
                    surname=spec["surname"],
                )
                self.seed([profile])
