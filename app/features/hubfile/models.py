from datetime import datetime, timezone
from typing import Optional

from flask import current_app, has_app_context, request

from app import db
from app.features.auth.models import User
from app.features.dataset.models import DataSet


class Hubfile(db.Model):
    __tablename__ = "file"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    checksum = db.Column(db.String(120), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    feature_model_id = db.Column(db.Integer, db.ForeignKey("feature_model.id"), nullable=False)
    source_dataset_id = db.Column(
        db.Integer,
        db.ForeignKey("data_set.id", name="fk_file_source_dataset_id_data_set", ondelete="SET NULL"),
        nullable=True,
    )
    source_doi = db.Column(db.String(120), nullable=True)

    source_dataset = db.relationship(
        "DataSet",
        foreign_keys=[source_dataset_id],
        backref=db.backref("derived_files", lazy=True),
    )

    def get_formatted_size(self):
        from app.features.dataset.services import SizeService

        return SizeService().get_human_readable_size(self.size)

    def get_owner_user(self) -> User:
        from app.features.hubfile.services import HubfileService

        return HubfileService().get_owner_user_by_hubfile(self)

    def get_dataset(self) -> DataSet:
        from app.features.hubfile.services import HubfileService

        return HubfileService().get_dataset_by_hubfile(self)

    def get_path(self) -> str:
        from app.features.hubfile.services import HubfileService

        return HubfileService().get_path_by_hubfile(self)

    def get_source_doi_url(self) -> Optional[str]:
        """Return a resolvable URL for ``source_doi`` if present."""
        if not isinstance(self.source_doi, str):
            return None
        cleaned = self.source_doi.strip()
        if not cleaned:
            return None
        if cleaned.startswith(("http://", "https://")):
            return cleaned
        if (
            has_app_context()
            and current_app.config.get("FAKENODO_PRE_ENABLED")
            and cleaned.startswith("10.5072/zenodo.")
            and self.source_dataset
        ):
            return self.source_dataset.get_zenodo_url()
        return f"https://doi.org/{cleaned}"

    def get_source_dataset_doi(self) -> Optional[str]:
        """Return the hub DOI identifier for the original dataset when available."""
        source_meta = getattr(self.source_dataset, "ds_meta_data", None) if self.source_dataset else None
        dataset_doi = getattr(source_meta, "dataset_doi", None)
        if isinstance(dataset_doi, str) and dataset_doi.strip():
            return dataset_doi.strip()
        if isinstance(self.source_doi, str):
            cleaned = self.source_doi.strip()
            if cleaned and not cleaned.startswith(("http://", "https://")):
                return cleaned
        return None

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "checksum": self.checksum,
            "size_in_bytes": self.size,
            "size_in_human_format": self.get_formatted_size(),
            "url": f'{request.host_url.rstrip("/")}/file/download/{self.id}',
        }

    def __repr__(self):
        return f"File<{self.id}>"


class HubfileViewRecord(db.Model):
    __tablename__ = "file_view_record"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    file_id = db.Column(db.Integer, db.ForeignKey("file.id"), nullable=False)
    view_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    view_cookie = db.Column(db.String(36))

    def __repr__(self):
        return "<FileViewRecord {}>".format(self.id)


class HubfileDownloadRecord(db.Model):
    __tablename__ = "file_download_record"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    file_id = db.Column(db.Integer, db.ForeignKey("file.id"))
    download_date = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    download_cookie = db.Column(db.String(36), nullable=False)

    def __repr__(self):
        return (
            f"<FileDownload id={self.id} "
            f"file_id={self.file_id} "
            f"date={self.download_date} "
            f"cookie={self.download_cookie}>"
        )
