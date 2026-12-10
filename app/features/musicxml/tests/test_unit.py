"""Unit tests for the musicxml feature — XSD validation and metadata extraction."""

from pathlib import Path

import pytest

from app.features.musicxml.dataset_type import MusicXMLDatasetType
from app.features.musicxml.services import extract_musicxml_metadata, validate_musicxml_path

pytestmark = pytest.mark.unit

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "musicxml_examples"


def test_musicxml_dataset_type_contract():
    dtype = MusicXMLDatasetType()
    assert dtype.name == "musicxml"
    assert dtype.label == "MusicXML"
    assert dtype.extensions == (".musicxml",)
    assert dtype.accepted_files() == ".musicxml"
    assert dtype.accepts("symphony.musicxml")
    assert dtype.accepts("SYMPHONY.MUSICXML")
    assert not dtype.accepts("model.uvl")
    assert not dtype.accepts("archive.mxl")


@pytest.mark.parametrize(
    "filename",
    [
        "bach_prelude_bwv846.musicxml",
        "bach_minuet_g_major.musicxml",
        "mozart_eine_kleine_nachtmusik_k525.musicxml",
        "mozart_twinkle_theme_k265.musicxml",
        "beethoven_ode_to_joy_op125.musicxml",
        "beethoven_fur_elise_woo59.musicxml",
    ],
)
def test_all_seeded_classical_scores_validate_against_official_xsd(filename):
    path = EXAMPLES_DIR / filename
    assert path.is_file()
    assert validate_musicxml_path(str(path)) == []


def test_validate_rejects_missing_file(tmp_path):
    errors = validate_musicxml_path(str(tmp_path / "missing.musicxml"))
    assert errors


def test_validate_rejects_malformed_xml(tmp_path):
    broken = tmp_path / "broken.musicxml"
    broken.write_text("<score-partwise><unclosed>", encoding="utf-8")
    errors = validate_musicxml_path(str(broken))
    assert errors
    assert "syntax" in errors[0].lower()


def test_validate_rejects_wrong_root_element(tmp_path):
    wrong_root = tmp_path / "wrong.musicxml"
    wrong_root.write_text('<?xml version="1.0"?><catalog><item/></catalog>', encoding="utf-8")
    errors = validate_musicxml_path(str(wrong_root))
    assert errors
    assert "Unsupported root element" in errors[0]


def test_validate_rejects_schema_invalid_musicxml(tmp_path):
    invalid = tmp_path / "invalid.musicxml"
    invalid.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<score-partwise version="4.0"><unexpected-tag/></score-partwise>',
        encoding="utf-8",
    )
    errors = validate_musicxml_path(str(invalid))
    assert errors


def test_extract_metadata_from_mozart_quartet():
    meta = extract_musicxml_metadata(str(EXAMPLES_DIR / "mozart_eine_kleine_nachtmusik_k525.musicxml"))
    assert meta == {
        "work_title": "Eine kleine Nachtmusik, K. 525 (Allegro)",
        "composer": "Wolfgang Amadeus Mozart",
        "key_signature": "G major",
        "time_signature": "4/4",
        "part_count": 4,
        "measure_count": 4,
    }


def test_extract_metadata_from_beethoven_minor_score():
    meta = extract_musicxml_metadata(str(EXAMPLES_DIR / "beethoven_fur_elise_woo59.musicxml"))
    assert meta == {
        "work_title": "Bagatelle No. 25 in A minor, WoO 59 (Fur Elise)",
        "composer": "Ludwig van Beethoven",
        "key_signature": "A minor",
        "time_signature": "3/8",
        "part_count": 1,
        "measure_count": 8,
    }
