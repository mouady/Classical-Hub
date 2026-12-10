import os
from datetime import datetime
from enum import Enum

from flask import current_app, has_request_context, request, url_for
from sqlalchemy import Enum as SQLAlchemyEnum

from app import db


class PublicationType(Enum):
    NONE = "none"
    ANNOTATION_COLLECTION = "annotationcollection"
    BOOK = "book"
    BOOK_SECTION = "section"
    CONFERENCE_PAPER = "conferencepaper"
    DATA_MANAGEMENT_PLAN = "datamanagementplan"
    JOURNAL_ARTICLE = "article"
    PATENT = "patent"
    PREPRINT = "preprint"
    PROJECT_DELIVERABLE = "deliverable"
    PROJECT_MILESTONE = "milestone"
    PROPOSAL = "proposal"
    REPORT = "report"
    SOFTWARE_DOCUMENTATION = "softwaredocumentation"
    TAXONOMIC_TREATMENT = "taxonomictreatment"
    TECHNICAL_NOTE = "technicalnote"
    THESIS = "thesis"
    WORKING_PAPER = "workingpaper"
    OTHER = "other"


class Author(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    affiliation = db.Column(db.String(120))
    orcid = db.Column(db.String(120))
    ds_meta_data_id = db.Column(db.Integer, db.ForeignKey("ds_meta_data.id"))
    fm_meta_data_id = db.Column(db.Integer, db.ForeignKey("fm_meta_data.id"))

    def to_dict(self):
        return {"name": self.name, "affiliation": self.affiliation, "orcid": self.orcid}


class DSMetrics(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number_of_models = db.Column(db.String(120))
    number_of_features = db.Column(db.String(120))

    def __repr__(self):
        return f"DSMetrics<models={self.number_of_models}, features={self.number_of_features}>"


class DSMetaData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    deposition_id = db.Column(db.Integer)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    publication_type = db.Column(SQLAlchemyEnum(PublicationType), nullable=False)
    publication_doi = db.Column(db.String(120))
    dataset_doi = db.Column(db.String(120))
    tags = db.Column(db.String(120))
    ds_metrics_id = db.Column(db.Integer, db.ForeignKey("ds_metrics.id"))
    ds_metrics = db.relationship("DSMetrics", uselist=False, backref="ds_meta_data", cascade="all, delete")
    authors = db.relationship("Author", backref="ds_meta_data", lazy=True, cascade="all, delete")


class DataSet(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

    ds_meta_data_id = db.Column(db.Integer, db.ForeignKey("ds_meta_data.id"), nullable=False)
    dataset_type = db.Column(db.String(32), nullable=False, server_default="uvl", default="uvl")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    ds_meta_data = db.relationship("DSMetaData", backref=db.backref("data_set", uselist=False))
    feature_models = db.relationship("FeatureModel", backref="data_set", lazy=True, cascade="all, delete")
    musicxml_scores = db.relationship("MusicXMLScore", backref="data_set", lazy=True, cascade="all, delete-orphan")

    def name(self):
        return self.ds_meta_data.title

    def is_musicxml(self) -> bool:
        return (getattr(self, "dataset_type", None) or "uvl") == "musicxml"

    def get_dataset_type_label(self) -> str:
        from app.features.dataset.dataset_types import get_dataset_type

        dtype_name = getattr(self, "dataset_type", None) or "uvl"
        dtype = get_dataset_type(dtype_name)
        return dtype.label if dtype else dtype_name.upper()

    def files(self):
        scores = list(getattr(self, "musicxml_scores", None) or [])
        return [file for fm in self.feature_models for file in fm.files] + scores

    def delete(self):
        db.session.delete(self)
        db.session.commit()

    def get_cleaned_publication_type(self):
        return self.ds_meta_data.publication_type.name.replace("_", " ").title()

    def get_zenodo_url(self):
        if not (self.ds_meta_data.dataset_doi and self.ds_meta_data.deposition_id):
            return None

        if (
            has_request_context()
            and current_app.config.get("FAKENODO_PRE_ENABLED")
            and self.ds_meta_data.dataset_doi.startswith("10.5072/zenodo.")
        ):
            return url_for("fakenodo.get_record", dep_id=self.ds_meta_data.deposition_id, _external=True)

        api_url = os.getenv("ZENODO_API_URL")
        if not api_url:
            flask_env = os.getenv("FLASK_ENV", "development")
            if flask_env == "production":
                api_url = "https://zenodo.org/api/deposit/depositions"
            else:
                api_url = "https://sandbox.zenodo.org/api/deposit/depositions"

        base_url = api_url.rstrip("/")
        if base_url.endswith("/api/deposit/depositions"):
            base_url = base_url[: -len("/api/deposit/depositions")]

        return f"{base_url}/records/{self.ds_meta_data.deposition_id}"

    def get_files_count(self):
        scores = getattr(self, "musicxml_scores", None) or []
        return sum(len(fm.files) for fm in self.feature_models) + len(scores)

    def get_file_total_size(self):
        scores = getattr(self, "musicxml_scores", None) or []
        return sum(file.size for fm in self.feature_models for file in fm.files) + sum(s.size for s in scores)

    def get_file_total_size_for_human(self):
        from app.features.dataset.services import SizeService

        return SizeService().get_human_readable_size(self.get_file_total_size())

    def get_uvlhub_doi(self):
        from app.features.dataset.services import DataSetService

        return DataSetService().get_uvlhub_doi(self)

    def to_dict(self):
        scores = getattr(self, "musicxml_scores", None) or []
        files = [file.to_dict() for fm in self.feature_models for file in fm.files] + [
            score.to_dict() for score in scores
        ]
        return {
            "title": self.ds_meta_data.title,
            "id": self.id,
            "dataset_type": getattr(self, "dataset_type", None) or "uvl",
            "dataset_type_label": self.get_dataset_type_label(),
            "created_at": self.created_at,
            "created_at_timestamp": int(self.created_at.timestamp()),
            "description": self.ds_meta_data.description,
            "authors": [author.to_dict() for author in self.ds_meta_data.authors],
            "publication_type": self.get_cleaned_publication_type(),
            "publication_doi": self.ds_meta_data.publication_doi,
            "dataset_doi": self.ds_meta_data.dataset_doi,
            "tags": self.ds_meta_data.tags.split(",") if self.ds_meta_data.tags else [],
            "url": self.get_uvlhub_doi(),
            "download": f'{request.host_url.rstrip("/")}/dataset/download/{self.id}',
            "zenodo": self.get_zenodo_url(),
            "files": files,
            "scores": [score.to_dict() for score in scores],
            "files_count": self.get_files_count(),
            "total_size_in_bytes": self.get_file_total_size(),
            "total_size_in_human_format": self.get_file_total_size_for_human(),
        }

    def __repr__(self):
        return f"DataSet<{self.id}>"


class DSDownloadRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    dataset_id = db.Column(db.Integer, db.ForeignKey("data_set.id"))
    download_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    download_cookie = db.Column(db.String(36), nullable=False)  # Assuming UUID4 strings

    def __repr__(self):
        return (
            f"<Download id={self.id} "
            f"dataset_id={self.dataset_id} "
            f"date={self.download_date} "
            f"cookie={self.download_cookie}>"
        )


class DSViewRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    dataset_id = db.Column(db.Integer, db.ForeignKey("data_set.id"))
    view_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    view_cookie = db.Column(db.String(36), nullable=False)  # Assuming UUID4 strings

    def __repr__(self):
        return f"<View id={self.id} dataset_id={self.dataset_id} date={self.view_date} cookie={self.view_cookie}>"


class DOIMapping(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    dataset_doi_old = db.Column(db.String(120))
    dataset_doi_new = db.Column(db.String(120))
