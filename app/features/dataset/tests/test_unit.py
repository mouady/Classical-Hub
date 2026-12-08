"""Unit tests for dataset — pure logic, no app context and no database.

The helpers under test are either module-level functions or methods that only
read attributes off ``self``, so they are exercised against lightweight stubs
instead of persisted rows.
"""

import hashlib
from types import SimpleNamespace

import pytest

from app.features.dataset import dataset_types as dataset_types_module
from app.features.dataset.dataset_types import DatasetType, dataset_types, get_dataset_type, register_dataset_type
from app.features.dataset.forms import DataSetForm
from app.features.dataset.models import DataSet, PublicationType
from app.features.dataset.services import (
    SELECTED_MODELS_SESSION_KEY,
    ModelSelectionService,
    SizeService,
    calculate_checksum_and_size,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "size, expected",
    [
        (0, "0 bytes"),
        (512, "512 bytes"),
        (1023, "1023 bytes"),
        (1024, "1.0 KB"),
        (1536, "1.5 KB"),
        (1024**2, "1.0 MB"),
        (5 * 1024**2, "5.0 MB"),
        (1024**3, "1.0 GB"),
    ],
)
def test_get_human_readable_size_picks_the_right_unit(size, expected):
    assert SizeService().get_human_readable_size(size) == expected


def test_calculate_checksum_and_size_matches_file_contents(tmp_path):
    content = b"features\n\tRoot\n"
    uvl = tmp_path / "model.uvl"
    uvl.write_bytes(content)

    checksum, size = calculate_checksum_and_size(str(uvl))

    assert checksum == hashlib.md5(content).hexdigest()
    assert size == len(content)


def test_convert_publication_type_maps_enum_value_to_name():
    assert DataSetForm.convert_publication_type(None, "article") == "JOURNAL_ARTICLE"
    assert DataSetForm.convert_publication_type(None, "datamanagementplan") == "DATA_MANAGEMENT_PLAN"


def test_convert_publication_type_falls_back_to_none_for_unknown_values():
    assert DataSetForm.convert_publication_type(None, "not-a-publication-type") == "NONE"


def test_get_cleaned_publication_type_humanises_the_enum_name():
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(publication_type=PublicationType.DATA_MANAGEMENT_PLAN))

    assert DataSet.get_cleaned_publication_type(dataset) == "Data Management Plan"


def test_get_zenodo_url_is_none_without_a_dataset_doi():
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(deposition_id=42, dataset_doi=None))

    assert DataSet.get_zenodo_url(dataset) is None


def test_get_zenodo_url_is_none_without_a_deposition_id():
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(deposition_id=None, dataset_doi="10.1234/dataset1"))

    assert DataSet.get_zenodo_url(dataset) is None


def test_get_zenodo_url_points_at_the_deposition_record(monkeypatch):
    monkeypatch.delenv("ZENODO_API_URL", raising=False)
    monkeypatch.delenv("FLASK_ENV", raising=False)
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(deposition_id=42, dataset_doi="10.1234/dataset1"))

    assert DataSet.get_zenodo_url(dataset) == "https://sandbox.zenodo.org/records/42"


def test_get_zenodo_url_uses_production_zenodo_when_flask_env_is_production(monkeypatch):
    monkeypatch.delenv("ZENODO_API_URL", raising=False)
    monkeypatch.setenv("FLASK_ENV", "production")
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(deposition_id=42, dataset_doi="10.1234/dataset1"))

    assert DataSet.get_zenodo_url(dataset) == "https://zenodo.org/records/42"


def test_get_zenodo_url_uses_fakenodo_from_zenodo_api_url(monkeypatch):
    monkeypatch.setenv("ZENODO_API_URL", "http://localhost:5000/fakenodo/api/deposit/depositions")
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(deposition_id=42, dataset_doi="10.1234/dataset1"))

    assert DataSet.get_zenodo_url(dataset) == "http://localhost:5000/fakenodo/records/42"


def test_get_zenodo_url_strips_trailing_slash_from_zenodo_api_url(monkeypatch):
    monkeypatch.setenv("ZENODO_API_URL", "http://localhost:5000/fakenodo/api/deposit/depositions/")
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(deposition_id=42, dataset_doi="10.1234/dataset1"))

    assert DataSet.get_zenodo_url(dataset) == "http://localhost:5000/fakenodo/records/42"


def test_files_and_sizes_are_aggregated_across_feature_models():
    dataset = SimpleNamespace(
        feature_models=[
            SimpleNamespace(files=[SimpleNamespace(size=100), SimpleNamespace(size=200)]),
            SimpleNamespace(files=[SimpleNamespace(size=724)]),
        ]
    )

    assert DataSet.get_files_count(dataset) == 3
    assert DataSet.get_file_total_size(dataset) == 1024
    assert len(DataSet.files(dataset)) == 3


def test_publication_type_none_is_the_documented_default_value():
    assert PublicationType.NONE.value == "none"
    assert PublicationType("article") is PublicationType.JOURNAL_ARTICLE


class _FakeDatasetType(DatasetType):
    name = "fake"
    label = "Fake"
    extensions = (".fake", ".fk")

    def validate(self, path):
        return []


def test_dataset_type_accepts_only_its_extensions_case_insensitively():
    dataset_type = _FakeDatasetType()

    assert dataset_type.accepts("model.fake")
    assert dataset_type.accepts("MODEL.FK")
    assert not dataset_type.accepts("model.uvl")
    assert not dataset_type.accepts("")


def test_dataset_type_accepted_files_joins_extensions_for_dropzone():
    assert _FakeDatasetType().accepted_files() == ".fake,.fk"


def test_registered_dataset_types_can_be_looked_up_by_name(monkeypatch):
    monkeypatch.setattr(dataset_types_module, "_registry", {})
    fake = _FakeDatasetType()

    register_dataset_type(fake)

    assert get_dataset_type("fake") is fake
    assert get_dataset_type("missing") is None
    assert dataset_types() == [fake]


class _FakeHubfileRepository:
    def __init__(self, entries):
        self._entries = entries

    def get_by_id(self, hubfile_id: int):
        entry = self._entries.get(hubfile_id)
        return entry[0] if entry else None

    def get_dataset_by_hubfile(self, hubfile):
        entry = self._entries.get(hubfile.id)
        return entry[1] if entry else None


def _make_stub_entry(hubfile_id: int, doi):
    hubfile = SimpleNamespace(id=hubfile_id)
    dataset = SimpleNamespace(ds_meta_data=SimpleNamespace(dataset_doi=doi))
    return (hubfile, dataset)


def test_model_selection_adds_published_model_without_duplicates():
    repo = _FakeHubfileRepository(
        {
            10: _make_stub_entry(10, "10.1234/ds1"),
            20: _make_stub_entry(20, "10.1234/ds2"),
        }
    )
    service = ModelSelectionService(hubfile_repository=repo)
    session_store = {}

    first = service.toggle_model(10, session_store)
    second = service.toggle_model(20, session_store)

    assert first == {
        "status": "ok",
        "code": 200,
        "hubfile_id": 10,
        "selected": True,
        "selected_ids": [10],
        "count": 1,
    }
    assert second == {
        "status": "ok",
        "code": 200,
        "hubfile_id": 20,
        "selected": True,
        "selected_ids": [10, 20],
        "count": 2,
    }
    assert session_store[SELECTED_MODELS_SESSION_KEY] == [10, 20]


def test_model_selection_toggles_existing_model_off_and_decrements_count():
    repo = _FakeHubfileRepository(
        {
            10: _make_stub_entry(10, "10.1234/ds1"),
            20: _make_stub_entry(20, "10.1234/ds2"),
        }
    )
    service = ModelSelectionService(hubfile_repository=repo)
    session_store = {SELECTED_MODELS_SESSION_KEY: [10, 20]}

    removed_first = service.toggle_model(10, session_store)
    assert removed_first["status"] == "ok"
    assert removed_first["selected"] is False
    assert removed_first["selected_ids"] == [20]
    assert removed_first["count"] == 1

    removed_second = service.toggle_model(20, session_store)
    assert removed_second["status"] == "ok"
    assert removed_second["selected"] is False
    assert removed_second["selected_ids"] == []
    assert removed_second["count"] == 0


def test_model_selection_deduplicates_and_normalizes_session_ids_without_mutating():
    service = ModelSelectionService(hubfile_repository=_FakeHubfileRepository({}))
    session_store = {SELECTED_MODELS_SESSION_KEY: [5, "5", True, "bad", 3.14, 9, 5, "9"]}

    summary = service.get_selection_summary(session_store)

    assert summary == {"selected_model_ids": [5, 9], "selected_models_count": 2}
    assert session_store[SELECTED_MODELS_SESSION_KEY] == [5, "5", True, "bad", 3.14, 9, 5, "9"]
    assert service.get_selected_ids({SELECTED_MODELS_SESSION_KEY: "corrupt"}) == []


def test_model_selection_rejects_missing_hubfile_without_modifying_session():
    service = ModelSelectionService(hubfile_repository=_FakeHubfileRepository({}))
    empty_session = {}

    result_empty = service.toggle_model(999, empty_session)

    assert result_empty["status"] == "error"
    assert result_empty["code"] == 404
    assert result_empty["selected"] is False
    assert result_empty["count"] == 0
    assert empty_session == {}

    populated_session = {SELECTED_MODELS_SESSION_KEY: [10]}
    result_populated = service.toggle_model(999, populated_session)

    assert result_populated["code"] == 404
    assert result_populated["selected_ids"] == [10]
    assert result_populated["count"] == 1
    assert populated_session == {SELECTED_MODELS_SESSION_KEY: [10]}


@pytest.mark.parametrize("doi", [None, "", "   "])
def test_model_selection_rejects_unpublished_dataset_without_modifying_session(doi):
    repo = _FakeHubfileRepository({15: _make_stub_entry(15, doi)})
    service = ModelSelectionService(hubfile_repository=repo)
    session_store = {SELECTED_MODELS_SESSION_KEY: [10]}

    result = service.toggle_model(15, session_store)

    assert result["status"] == "error"
    assert result["code"] == 400
    assert result["selected"] is False
    assert result["selected_ids"] == [10]
    assert result["count"] == 1
    assert session_store == {SELECTED_MODELS_SESSION_KEY: [10]}


def test_model_selection_clear_empties_session_and_resets_summary():
    service = ModelSelectionService(hubfile_repository=_FakeHubfileRepository({}))
    session_store = {SELECTED_MODELS_SESSION_KEY: [1, 2, 3]}

    cleared = service.clear_selection(session_store)

    assert cleared == {"status": "ok", "code": 200, "selected_ids": [], "count": 0}
    assert SELECTED_MODELS_SESSION_KEY not in session_store
    assert service.get_selection_summary(session_store) == {
        "selected_model_ids": [],
        "selected_models_count": 0,
    }
