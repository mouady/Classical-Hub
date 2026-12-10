from flask import Flask
from splent_framework.blueprints.base_blueprint import BaseBlueprint

from app.features.dataset.dataset_types import register_dataset_type
from app.features.musicxml.dataset_type import MusicXMLDatasetType

musicxml_bp = BaseBlueprint("musicxml", __name__, template_folder="templates")


def init_feature(app: Flask) -> None:  # noqa: ARG001
    register_dataset_type(MusicXMLDatasetType())
