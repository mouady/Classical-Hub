from splent_framework.seeders.BaseSeeder import BaseSeeder

from app.features.auth.models import User
from app.features.profile.models import UserProfile

SEEDED_TOTP_SECRET = "UFMNPKDJQX33TDR4GKGLFYGMCPPAMFDT"


class AuthSeeder(BaseSeeder):

    priority = 1  # Higher priority

    def run(self):

        # Seeding users
        users = [
            User(email="user1@example.com", password="1234"),
            User(email="user2@example.com", password="1234"),
            User(
                email="user3@example.com",
                password="tess-factor-2fa",
                two_factor_enabled=True,
                totp_secret=SEEDED_TOTP_SECRET,
            ),
        ]

        # Inserted users with their assigned IDs are returned by `self.seed`.
        seeded_users = self.seed(users)

        # Create profiles for each user inserted.
        user_profiles = []
        names = [("John", "Doe"), ("Jane", "Doe"), ("Tess", "Factor")]

        for user, name in zip(seeded_users, names):
            profile_data = {
                "user_id": user.id,
                "orcid": "",
                "affiliation": "Some University",
                "name": name[0],
                "surname": name[1],
            }
            user_profile = UserProfile(**profile_data)
            user_profiles.append(user_profile)

        # Seeding user profiles
        self.seed(user_profiles)
