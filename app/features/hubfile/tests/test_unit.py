"""Unit tests for the hubfile feature — pure logic, no Flask app, no DB."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.features.hubfile.models import Hubfile, HubfileDownloadRecord, HubfileViewRecord

pytestmark = pytest.mark.unit


def test_formatted_size_reports_raw_bytes_below_one_kilobyte():
    hubfile = Hubfile(name="tiny.uvl", checksum="abc", size=512, feature_model_id=1)
    assert hubfile.get_formatted_size() == "512 bytes"


def test_formatted_size_switches_to_kilobytes_at_the_boundary():
    below = Hubfile(name="a.uvl", checksum="abc", size=1023, feature_model_id=1)
    at = Hubfile(name="b.uvl", checksum="abc", size=1024, feature_model_id=1)
    assert below.get_formatted_size() == "1023 bytes"
    assert at.get_formatted_size() == "1.0 KB"


def test_formatted_size_scales_to_megabytes():
    hubfile = Hubfile(name="big.uvl", checksum="abc", size=5 * 1024**2, feature_model_id=1)
    assert hubfile.get_formatted_size() == "5.0 MB"


def test_hubfile_repr_exposes_the_id():
    hubfile = Hubfile(name="model.uvl", checksum="abc", size=10, feature_model_id=1)
    hubfile.id = 7
    assert repr(hubfile) == "File<7>"


def test_view_record_repr_exposes_the_id():
    record = HubfileViewRecord(file_id=3, view_cookie="cookie-a")
    record.id = 11
    assert repr(record) == "<FileViewRecord 11>"


def test_download_record_repr_exposes_file_and_cookie():
    record = HubfileDownloadRecord(
        file_id=42,
        download_date=datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        download_cookie="cookie-b",
    )
    record.id = 9

    text = repr(record)
    assert "id=9" in text
    assert "file_id=42" in text
    assert "cookie=cookie-b" in text


def test_hubfile_provenance_fields_default_to_none():
    hubfile = Hubfile(name="model.uvl", checksum="abc", size=10, feature_model_id=1)

    assert hubfile.source_dataset_id is None
    assert hubfile.source_doi is None


def test_hubfile_accepts_optional_provenance_fields():
    hubfile = Hubfile(
        name="curated.uvl",
        checksum="abc",
        size=10,
        feature_model_id=1,
        source_dataset_id=42,
        source_doi="10.1234/source",
    )

    assert hubfile.source_dataset_id == 42
    assert hubfile.source_doi == "10.1234/source"


def test_hubfile_table_schema_defines_nullable_provenance_columns_and_fk():
    columns = Hubfile.__table__.columns

    source_dataset_col = columns["source_dataset_id"]
    assert source_dataset_col.nullable is True
    fks = list(source_dataset_col.foreign_keys)
    assert len(fks) == 1
    assert fks[0].target_fullname == "data_set.id"
    assert fks[0].name == "fk_file_source_dataset_id_data_set"
    assert fks[0].ondelete == "SET NULL"

    source_doi_col = columns["source_doi"]
    assert source_doi_col.nullable is True
    assert source_doi_col.type.length == 120


def test_get_source_doi_url_formats_bare_dois_and_preserves_urls():
    assert Hubfile(name="a.uvl", checksum="x", size=1, feature_model_id=1).get_source_doi_url() is None
    empty_doi = Hubfile(name="a.uvl", checksum="x", size=1, feature_model_id=1, source_doi="   ")
    assert empty_doi.get_source_doi_url() is None

    bare = Hubfile(name="a.uvl", checksum="x", size=1, feature_model_id=1, source_doi=" 10.1234/src ")
    assert bare.get_source_doi_url() == "https://doi.org/10.1234/src"

    full_url = Hubfile(
        name="b.uvl",
        checksum="x",
        size=1,
        feature_model_id=1,
        source_doi="https://doi.org/10.1234/full",
    )
    assert full_url.get_source_doi_url() == "https://doi.org/10.1234/full"


def test_get_source_dataset_doi_prefers_related_dataset_and_falls_back_to_bare_doi():
    linked = SimpleNamespace(
        source_dataset=SimpleNamespace(ds_meta_data=SimpleNamespace(dataset_doi=" 10.1234/linked ")),
        source_doi="https://doi.org/10.1234/linked",
    )
    assert Hubfile.get_source_dataset_doi(linked) == "10.1234/linked"

    unlinked_bare = SimpleNamespace(source_dataset=None, source_doi="10.1234/bare")
    assert Hubfile.get_source_dataset_doi(unlinked_bare) == "10.1234/bare"

    unlinked_url = SimpleNamespace(source_dataset=None, source_doi="https://doi.org/10.1234/url-only")
    assert Hubfile.get_source_dataset_doi(unlinked_url) is None

    without_provenance = SimpleNamespace(source_dataset=None, source_doi=None)
    assert Hubfile.get_source_dataset_doi(without_provenance) is None
