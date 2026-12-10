from flask_wtf import FlaskForm
from wtforms import FieldList, FormField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import URL, DataRequired, Optional

from app.features.dataset.models import PublicationType


class AuthorForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired()])
    affiliation = StringField("Affiliation")
    orcid = StringField("ORCID")
    gnd = StringField("GND")

    class Meta:
        csrf = False  # disable CSRF because is subform

    def get_author(self):
        return {
            "name": self.name.data,
            "affiliation": self.affiliation.data,
            "orcid": self.orcid.data,
        }


class FeatureModelForm(FlaskForm):
    uvl_filename = StringField("UVL Filename", validators=[DataRequired()])
    title = StringField("Title", validators=[Optional()])
    desc = TextAreaField("Description", validators=[Optional()])
    publication_type = SelectField(
        "Publication type",
        choices=[(pt.value, pt.name.replace("_", " ").title()) for pt in PublicationType],
        validators=[Optional()],
    )
    publication_doi = StringField("Publication DOI", validators=[Optional(), URL()])
    tags = StringField("Tags (separated by commas)")
    version = StringField("UVL Version")
    authors = FieldList(FormField(AuthorForm))

    class Meta:
        csrf = False  # disable CSRF because is subform

    def get_authors(self):
        return [author.get_author() for author in self.authors]

    def get_fmmetadata(self):
        return {
            "uvl_filename": self.uvl_filename.data,
            "title": self.title.data,
            "description": self.desc.data,
            "publication_type": self.publication_type.data,
            "publication_doi": self.publication_doi.data,
            "tags": self.tags.data,
            "uvl_version": self.version.data,
        }


class BaseDataSetMetaDataForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired()])
    desc = TextAreaField("Description", validators=[DataRequired()])
    publication_type = SelectField(
        "Publication type",
        choices=[(pt.value, pt.name.replace("_", " ").title()) for pt in PublicationType],
        default=PublicationType.NONE.value,
        validators=[DataRequired()],
    )
    publication_doi = StringField("Publication DOI", validators=[Optional(), URL()])
    tags = StringField("Tags (separated by commas)")
    authors = FieldList(FormField(AuthorForm))

    submit = SubmitField("Submit")

    def get_dsmetadata(self):
        publication_type_converted = self.convert_publication_type(self.publication_type.data)

        return {
            "title": self.title.data,
            "description": self.desc.data,
            "publication_type": publication_type_converted,
            "publication_doi": self.publication_doi.data,
            "tags": self.tags.data,
        }

    def convert_publication_type(self, value):
        for pt in PublicationType:
            if pt.value == value:
                return pt.name
        return "NONE"

    def get_authors(self):
        return [author.get_author() for author in self.authors]


class CuratedDataSetForm(BaseDataSetMetaDataForm):
    """Metadata form for creating a curated dataset from selected models."""


class MusicXMLScoreForm(FlaskForm):
    filename = StringField("MusicXML Filename", validators=[DataRequired()])
    work_title = StringField("Work title", validators=[Optional()])
    composer = StringField("Composer", validators=[Optional()])

    class Meta:
        csrf = False  # disable CSRF because is subform


class DataSetForm(BaseDataSetMetaDataForm):
    dataset_type = StringField("Dataset Type", default="uvl", validators=[Optional()])
    dataset_doi = StringField("Dataset DOI", validators=[Optional(), URL()])
    feature_models = FieldList(FormField(FeatureModelForm), min_entries=0)
    musicxml_files = FieldList(FormField(MusicXMLScoreForm), min_entries=0)

    def validate(self, extra_validators=None):
        is_valid = super().validate(extra_validators=extra_validators)
        dtype = (self.dataset_type.data or "uvl").strip().lower()
        if dtype == "musicxml":
            if len(self.musicxml_files.entries) < 1:
                self.musicxml_files.errors.append("At least one MusicXML file is required.")
                return False
        else:
            if len(self.feature_models.entries) < 1:
                self.feature_models.errors.append("At least one feature model is required.")
                return False
        return is_valid

    def get_dsmetadata(self):
        metadata = super().get_dsmetadata()
        metadata["dataset_doi"] = self.dataset_doi.data
        return metadata

    def get_feature_models(self):
        return [fm.get_feature_model() for fm in self.feature_models]
