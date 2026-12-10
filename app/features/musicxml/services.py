import logging
import os
from functools import lru_cache
from pathlib import Path

from lxml import etree  # nosec B410
from splent_framework.services.BaseService import BaseService

from app.features.musicxml.models import MusicXMLScore
from app.features.musicxml.repositories import MusicXMLScoreRepository

logger = logging.getLogger(__name__)

_SCHEMA_DIR = Path(__file__).resolve().parent / "schema"

_MAJOR_KEYS = {
    -7: "Cb major",
    -6: "Gb major",
    -5: "Db major",
    -4: "Ab major",
    -3: "Eb major",
    -2: "Bb major",
    -1: "F major",
    0: "C major",
    1: "G major",
    2: "D major",
    3: "A major",
    4: "E major",
    5: "B major",
    6: "F# major",
    7: "C# major",
}

_MINOR_KEYS = {
    -7: "Ab minor",
    -6: "Eb minor",
    -5: "Bb minor",
    -4: "F minor",
    -3: "C minor",
    -2: "G minor",
    -1: "D minor",
    0: "A minor",
    1: "E minor",
    2: "B minor",
    3: "F# minor",
    4: "C# minor",
    5: "G# minor",
    6: "D# minor",
    7: "A# minor",
}


class _LocalSchemaResolver(etree.Resolver):
    """Resolve MusicXML XSD imports locally so validation never touches the network."""

    def resolve(self, system_url, public_id, context):  # noqa: ARG002
        filename = Path(system_url).name
        local_path = _SCHEMA_DIR / filename
        if local_path.is_file():
            return self.resolve_filename(str(local_path), context)
        return None


def _safe_xml_parser() -> etree.XMLParser:
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
    )
    parser.resolvers.add(_LocalSchemaResolver())
    return parser


@lru_cache(maxsize=1)
def _get_musicxml_schema() -> etree.XMLSchema:
    schema_path = _SCHEMA_DIR / "musicxml.xsd"
    parser = _safe_xml_parser()
    schema_doc = etree.parse(str(schema_path), parser=parser)  # nosec B320
    return etree.XMLSchema(schema_doc)


def _format_key_signature(fifths_text: str | None, mode_text: str | None) -> str | None:
    if fifths_text is None:
        return None
    try:
        fifths = int(fifths_text.strip())
    except (TypeError, ValueError):
        return None
    mode = (mode_text or "major").strip().lower()
    if mode == "minor":
        return _MINOR_KEYS.get(fifths, f"{fifths} fifths (minor)")
    return _MAJOR_KEYS.get(fifths, f"{fifths} fifths ({mode})")


def _first_nonempty_text(root: etree._Element, xpath_exprs: tuple[str, ...]) -> str | None:
    for expr in xpath_exprs:
        for node in root.xpath(expr):
            text = (node.text or "").strip() if hasattr(node, "text") else str(node).strip()
            if text:
                return text
    return None


def validate_musicxml_path(path: str) -> list[str]:
    """Validate a ``.musicxml`` file against the official W3C MusicXML 4.0 XSD."""
    if not path or not os.path.isfile(path):
        return ["File not found"]

    parser = _safe_xml_parser()
    try:
        doc = etree.parse(path, parser=parser)  # nosec B320
    except etree.XMLSyntaxError as exc:
        return [f"XML syntax error: {exc}"]
    except Exception as exc:
        return [f"Could not parse MusicXML file: {exc}"]

    root_tag = etree.QName(doc.getroot()).localname
    if root_tag not in ("score-partwise", "score-timewise"):
        return [f"Unsupported root element <{root_tag}>; expected <score-partwise> or <score-timewise>."]

    schema = _get_musicxml_schema()
    if not schema.validate(doc):
        errors = [f"Line {entry.line}: {entry.message}" for entry in schema.error_log]
        return errors[:10] or ["MusicXML document failed XSD validation."]

    return []


def extract_musicxml_metadata(path: str) -> dict:
    """Extract musical metadata and metrics from a validated MusicXML file."""
    parser = _safe_xml_parser()
    doc = etree.parse(path, parser=parser)  # nosec B320
    root = doc.getroot()
    root_tag = etree.QName(root).localname

    work_title = _first_nonempty_text(
        root,
        (
            "./work/work-title",
            "./movement-title",
            "./credit/credit-words",
        ),
    )

    composer = _first_nonempty_text(
        root,
        (
            "./identification/creator[@type='composer']",
            "./identification/creator",
        ),
    )

    fifths_text = _first_nonempty_text(root, (".//attributes/key/fifths",))
    mode_text = _first_nonempty_text(root, (".//attributes/key/mode",))
    key_signature = _format_key_signature(fifths_text, mode_text)

    beats = _first_nonempty_text(root, (".//attributes/time/beats",))
    beat_type = _first_nonempty_text(root, (".//attributes/time/beat-type",))
    time_signature = f"{beats}/{beat_type}" if beats and beat_type else None

    score_parts = root.xpath("./part-list/score-part")
    if root_tag == "score-timewise":
        measures = root.xpath("./measure")
        part_count = len(score_parts) or (len(measures[0].xpath("./part")) if measures else 0)
        measure_count = len(measures)
    else:
        parts = root.xpath("./part")
        part_count = len(score_parts) or len(parts)
        measure_count = max((len(part.xpath("./measure")) for part in parts), default=0)

    return {
        "work_title": work_title,
        "composer": composer,
        "key_signature": key_signature,
        "time_signature": time_signature,
        "part_count": part_count,
        "measure_count": measure_count,
    }


class MusicXMLService(BaseService):
    def __init__(self):
        super().__init__(MusicXMLScoreRepository())

    def get_path_by_score(self, score: MusicXMLScore) -> str:
        dataset = score.data_set
        working_dir = os.getenv("WORKING_DIR", "")
        return os.path.join(
            working_dir,
            "uploads",
            f"user_{dataset.user_id}",
            f"dataset_{dataset.id}",
            score.filename,
        )

    def directory_for(self, score: MusicXMLScore) -> str:
        return os.path.dirname(self.get_path_by_score(score))

    def read_text(self, score: MusicXMLScore) -> str | None:
        path = self.get_path_by_score(score)
        if not os.path.isfile(path):
            return None
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()

    def validate_score(self, score: MusicXMLScore) -> list[str]:
        return validate_musicxml_path(self.get_path_by_score(score))

    def count_scores(self) -> int:
        return self.repository.count_scores()
