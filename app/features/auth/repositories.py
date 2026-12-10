from splent_framework.repositories.BaseRepository import BaseRepository

from app.features.auth.models import RecoveryCode, User


class UserRepository(BaseRepository):
    def __init__(self):
        super().__init__(User)

    def create(self, commit: bool = True, **kwargs):
        password = kwargs.pop("password")
        instance = self.model(**kwargs)
        instance.set_password(password)
        self.session.add(instance)
        if commit:
            self.session.commit()
        else:
            self.session.flush()
        return instance

    def get_by_email(self, email: str):
        return self.model.query.filter_by(email=email).first()


class RecoveryCodeRepository(BaseRepository):
    def __init__(self):
        super().__init__(RecoveryCode)

    def get_by_user(self, user_id: int) -> list[RecoveryCode]:
        return self.get_by_column("user_id", user_id)

    def get_unused_by_user(self, user_id: int) -> list[RecoveryCode]:
        return [code for code in self.get_by_user(user_id) if code.used_at is None]
