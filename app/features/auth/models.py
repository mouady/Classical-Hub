from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import false
from werkzeug.security import check_password_hash, generate_password_hash

from app import db


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)

    email = db.Column(db.String(256), unique=True, nullable=False)
    password = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    two_factor_enabled = db.Column(db.Boolean, nullable=False, default=False, server_default=false())
    totp_secret = db.Column(db.String(32), nullable=True)

    data_sets = db.relationship("DataSet", backref="user", lazy=True)
    profile = db.relationship("UserProfile", backref="user", uselist=False)
    recovery_codes = db.relationship("RecoveryCode", backref="user", lazy=True, cascade="all, delete-orphan")

    def __init__(self, **kwargs):
        super(User, self).__init__(**kwargs)
        if "password" in kwargs:
            self.set_password(kwargs["password"])

    def __repr__(self):
        return f"<User {self.email}>"

    def set_password(self, password):
        self.password = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password, password)

    def temp_folder(self) -> str:
        from app.features.auth.services import AuthenticationService

        return AuthenticationService().temp_folder_by_user(self)


class RecoveryCode(db.Model):
    """Single-use code that replaces the TOTP code when the user loses their authenticator.

    Only the hash is stored, so the plain code is shown to the user once, when it is generated.
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash = db.Column(db.String(256), nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)

    def __init__(self, **kwargs):
        code = kwargs.pop("code", None)
        super().__init__(**kwargs)
        if code is not None:
            self.set_code(code)

    def __repr__(self):
        return f"<RecoveryCode user={self.user_id} used={self.used_at is not None}>"

    def set_code(self, code: str) -> None:
        self.code_hash = generate_password_hash(code)

    def check_code(self, code: str) -> bool:
        return check_password_hash(self.code_hash, code)
