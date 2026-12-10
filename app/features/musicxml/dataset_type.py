from app.features.dataset.dataset_types import DatasetType
from app.features.musicxml.services import validate_musicxml_path


class MusicXMLDatasetType(DatasetType):
    name = "musicxml"
    label = "MusicXML"
    extensions = (".musicxml",)

    def validate(self, path: str) -> list[str]:
        return validate_musicxml_path(path)
