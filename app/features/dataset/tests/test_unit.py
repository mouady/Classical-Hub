"""Unit tests for dataset — pure logic, no app context and no database.

The helpers under test are either module-level functions or methods that only
read attributes off ``self``, so they are exercised against lightweight stubs
instead of persisted rows.
"""

import hashlib
import shutil
from types import SimpleNamespace

import pytest

from app.features.dataset import dataset_types as dataset_types_module
from app.features.dataset.dataset_types import DatasetType, dataset_types, get_dataset_type, register_dataset_type
from app.features.dataset.forms import BaseDataSetMetaDataForm, CuratedDataSetForm, DataSetForm
from app.features.dataset.models import DataSet, PublicationType
from app.features.dataset.services import (
    SELECTED_MODELS_SESSION_KEY,
    DataSetService,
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


def test_model_selection_get_selected_models_enriches_published_entries_and_skips_invalid():
    pub1 = (
        SimpleNamespace(id=10, name="alpha.uvl", size=2048),
        SimpleNamespace(id=101, ds_meta_data=SimpleNamespace(title="Dataset Alpha", dataset_doi="10.1234/alpha")),
    )
    pub2 = (
        SimpleNamespace(id=20, name="beta.uvl", size=512),
        SimpleNamespace(id=102, ds_meta_data=SimpleNamespace(title="Dataset Beta", dataset_doi=" 10.1234/beta ")),
    )
    draft = (
        SimpleNamespace(id=30, name="draft.uvl", size=128),
        SimpleNamespace(id=103, ds_meta_data=SimpleNamespace(title="Draft", dataset_doi=None)),
    )
    repo = _FakeHubfileRepository({10: pub1, 20: pub2, 30: draft})
    service = ModelSelectionService(hubfile_repository=repo)
    session_store = {SELECTED_MODELS_SESSION_KEY: [10, 999, 30, 20, "10"]}

    selected = service.get_selected_models(session_store)

    assert selected == [
        {
            "hubfile_id": 10,
            "name": "alpha.uvl",
            "formatted_size": "2.0 KB",
            "source_dataset_id": 101,
            "source_dataset_title": "Dataset Alpha",
            "source_doi": "10.1234/alpha",
        },
        {
            "hubfile_id": 20,
            "name": "beta.uvl",
            "formatted_size": "512 bytes",
            "source_dataset_id": 102,
            "source_dataset_title": "Dataset Beta",
            "source_doi": "10.1234/beta",
        },
    ]
    assert session_store[SELECTED_MODELS_SESSION_KEY] == [10, 999, 30, 20, "10"]
    assert service.get_selected_models({}) == []


def test_curated_dataset_form_reuses_metadata_fields_without_feature_models():
    assert issubclass(CuratedDataSetForm, BaseDataSetMetaDataForm)
    assert issubclass(DataSetForm, BaseDataSetMetaDataForm)

    for field_name in ("title", "desc", "publication_type", "publication_doi", "tags", "authors"):
        assert hasattr(CuratedDataSetForm, field_name)
    assert not hasattr(CuratedDataSetForm, "feature_models")
    assert hasattr(DataSetForm, "feature_models")

    fake_form = SimpleNamespace(
        title=SimpleNamespace(data="Curated Collection"),
        desc=SimpleNamespace(data="A curated set of UVL models"),
        publication_type=SimpleNamespace(data="article"),
        publication_doi=SimpleNamespace(data="https://doi.org/10.1234/paper"),
        tags=SimpleNamespace(data="curated,uvl"),
        authors=[
            SimpleNamespace(
                get_author=lambda: {
                    "name": "Ada Lovelace",
                    "affiliation": "Analytical Engine",
                    "orcid": "0000-0001-2345-6789",
                }
            )
        ],
        convert_publication_type=lambda value: CuratedDataSetForm.convert_publication_type(None, value),
    )

    assert CuratedDataSetForm.get_dsmetadata(fake_form) == {
        "title": "Curated Collection",
        "description": "A curated set of UVL models",
        "publication_type": "JOURNAL_ARTICLE",
        "publication_doi": "https://doi.org/10.1234/paper",
        "tags": "curated,uvl",
    }
    assert CuratedDataSetForm.get_authors(fake_form) == [
        {"name": "Ada Lovelace", "affiliation": "Analytical Engine", "orcid": "0000-0001-2345-6789"}
    ]


class _FakeUnitSession:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class _FakeTableRepo:
    def __init__(self, session, factory=None, start_id=1):
        self.session = session
        self._factory = factory
        self._next_id = start_id
        self.items = {}
        self.created = []
        self.updates = []

    def create(self, commit=True, **kwargs):
        item_id = self._next_id
        self._next_id += 1
        data = dict(self._factory() if self._factory else {})
        data.update(kwargs)
        data["id"] = item_id
        obj = SimpleNamespace(**data)
        self.items[item_id] = obj
        self.created.append((commit, kwargs, obj))
        if commit:
            self.session.commit()
        return obj

    def get_by_id(self, item_id):
        return self.items.get(item_id)

    def update(self, item_id, **kwargs):
        obj = self.items.get(item_id)
        if obj is None:
            return None
        for key, value in kwargs.items():
            setattr(obj, key, value)
        self.updates.append((item_id, kwargs))
        self.session.commit()
        return obj


class _FakeCuratedHubfileRepo(_FakeTableRepo):
    def __init__(self, session, source_entries=None):
        super().__init__(session, start_id=100)
        self._datasets_by_id = {}
        for hubfile, dataset in source_entries or []:
            self.items[hubfile.id] = hubfile
            self._datasets_by_id[hubfile.id] = dataset

    def get_dataset_by_hubfile(self, hubfile):
        return self._datasets_by_id.get(hubfile.id)


def _build_unit_dataset_service(source_entries=None):
    session = _FakeUnitSession()
    service = DataSetService()
    service.repository = _FakeTableRepo(
        session, factory=lambda: {"feature_models": [], "ds_meta_data": None}, start_id=50
    )
    service.dsmetadata_repository = _FakeTableRepo(
        session, factory=lambda: {"authors": [], "dataset_doi": None, "deposition_id": None}, start_id=10
    )
    service.author_repository = _FakeTableRepo(session, start_id=20)
    service.fmmetadata_repository = _FakeTableRepo(session, factory=lambda: {"authors": []}, start_id=30)
    service.feature_model_repository = _FakeTableRepo(
        session, factory=lambda: {"files": [], "fm_meta_data": None}, start_id=40
    )
    service.hubfilerepository = _FakeCuratedHubfileRepo(session, source_entries=source_entries)
    return service, session


def _make_source_model(
    tmp_path,
    *,
    hubfile_id,
    dataset_id,
    owner_id,
    doi,
    filename,
    content,
    fm_title=None,
    fm_authors=None,
):
    if doi is not None:
        file_dir = tmp_path / "uploads" / f"user_{owner_id}" / f"dataset_{dataset_id}"
        file_dir.mkdir(parents=True, exist_ok=True)
        (file_dir / filename).write_bytes(content)

    ds_meta = SimpleNamespace(id=dataset_id, title=f"Source {dataset_id}", dataset_doi=doi)
    dataset = SimpleNamespace(id=dataset_id, user_id=owner_id, ds_meta_data=ds_meta)
    fm_meta = SimpleNamespace(
        uvl_filename=filename,
        title=fm_title or f"Model {filename}",
        description="Model desc",
        publication_type=PublicationType.SOFTWARE_DOCUMENTATION,
        publication_doi="10.1000/fm",
        tags="classical",
        uvl_version="1.0",
        authors=fm_authors or [],
    )
    fm = SimpleNamespace(id=hubfile_id + 100, fm_meta_data=fm_meta)
    hubfile = SimpleNamespace(id=hubfile_id, name=filename, feature_model=fm)
    return hubfile, dataset


class _StubZenodoService:
    def __init__(self, *, doi="10.5072/zenodo.999", fail_on=None):
        self.doi = doi
        self.fail_on = fail_on
        self.calls = []

    def create_new_deposition(self, dataset):
        self.calls.append(("create", dataset.id))
        if self.fail_on == "create":
            raise RuntimeError("zenodo unavailable")
        return {"id": 77, "conceptrecid": "1777"}

    def upload_file(self, dataset, deposition_id, feature_model, user=None):
        self.calls.append(("upload", dataset.id, deposition_id, feature_model.fm_meta_data.uvl_filename, user.id))
        if self.fail_on == "upload":
            raise RuntimeError("upload rejected")
        return {"id": "file_1"}

    def publish_deposition(self, deposition_id):
        self.calls.append(("publish", deposition_id))
        if self.fail_on == "publish":
            raise RuntimeError("publish rejected")
        return {"id": deposition_id, "doi": self.doi}

    def get_doi(self, deposition_id):
        self.calls.append(("get_doi", deposition_id))
        return self.doi


def _make_curator(user_id=9, has_profile=True):
    profile = (
        SimpleNamespace(name="Clara", surname="Schumann", affiliation="Leipzig", orcid="0000-0002-1234-5678")
        if has_profile
        else None
    )
    return SimpleNamespace(id=user_id, email="clara@example.com", profile=profile)


def test_create_curated_dataset_persists_copies_files_records_provenance_and_publishes(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    author_src = SimpleNamespace(name="J. S. Bach", affiliation="Thomaskirche", orcid=None)
    entry1 = _make_source_model(
        tmp_path,
        hubfile_id=1,
        dataset_id=101,
        owner_id=2,
        doi="10.1234/source-one",
        filename="prelude.uvl",
        content=b"features\n\tPrelude\n",
        fm_authors=[author_src],
    )
    entry2 = _make_source_model(
        tmp_path,
        hubfile_id=2,
        dataset_id=202,
        owner_id=3,
        doi="10.1234/source-two",
        filename="fugue.uvl",
        content=b"features\n\tFugue\n",
    )
    service, fake_session = _build_unit_dataset_service([entry1, entry2])
    stub_zenodo = _StubZenodoService(doi="10.5072/zenodo.77")
    monkeypatch.setattr("app.features.zenodo.services.ZenodoService", lambda: stub_zenodo)

    curator = _make_curator(user_id=9)
    session_store = {SELECTED_MODELS_SESSION_KEY: [1, 2]}
    metadata = {
        "title": "Curated Bach Collection",
        "description": "Selected models from two published datasets",
        "publication_type": "article",
        "tags": ["baroque", "curated"],
        "authors": [{"name": "Felix Mendelssohn", "affiliation": "Berlin"}],
    }

    result = service.create_curated_dataset(curator, metadata, [1, 2], session_store=session_store)

    assert result["status"] == "ok"
    assert result["code"] == 200
    assert result["doi"] == "10.5072/zenodo.77"
    dataset = result["dataset"]
    assert dataset.user_id == curator.id
    assert dataset.ds_meta_data.dataset_doi == "10.5072/zenodo.77"
    assert dataset.ds_meta_data.deposition_id == 77
    assert dataset.ds_meta_data.publication_type is PublicationType.JOURNAL_ARTICLE
    assert dataset.ds_meta_data.tags == "baroque, curated"
    assert [a.name for a in dataset.ds_meta_data.authors] == ["Schumann, Clara", "Felix Mendelssohn"]

    # Independent physical copies on disk: modifying original files leaves curated files untouched.
    dest_dir = tmp_path / "uploads" / f"user_{curator.id}" / f"dataset_{dataset.id}"
    assert (dest_dir / "prelude.uvl").read_bytes() == b"features\n\tPrelude\n"
    assert (dest_dir / "fugue.uvl").read_bytes() == b"features\n\tFugue\n"
    (tmp_path / "uploads" / "user_2" / "dataset_101" / "prelude.uvl").write_bytes(b"mutated")
    assert (dest_dir / "prelude.uvl").read_bytes() == b"features\n\tPrelude\n"

    created_files = [fm.files[0] for fm in dataset.feature_models]
    assert [(f.name, f.source_dataset_id, f.source_doi) for f in created_files] == [
        ("prelude.uvl", 101, "10.1234/source-one"),
        ("fugue.uvl", 202, "10.1234/source-two"),
    ]
    assert [a.name for a in dataset.feature_models[0].fm_meta_data.authors] == ["J. S. Bach"]
    assert stub_zenodo.calls == [
        ("create", dataset.id),
        ("upload", dataset.id, 77, "prelude.uvl", curator.id),
        ("upload", dataset.id, 77, "fugue.uvl", curator.id),
        ("publish", 77),
        ("get_doi", 77),
    ]
    assert SELECTED_MODELS_SESSION_KEY not in session_store
    assert fake_session.commits >= 1
    assert fake_session.rollbacks == 0


def test_create_curated_dataset_disambiguates_colliding_filenames_and_accepts_form_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    entry1 = _make_source_model(
        tmp_path,
        hubfile_id=11,
        dataset_id=301,
        owner_id=4,
        doi="10.1234/ds-a",
        filename="score.uvl",
        content=b"features\n\tVersionA\n",
    )
    entry2 = _make_source_model(
        tmp_path,
        hubfile_id=12,
        dataset_id=302,
        owner_id=5,
        doi="10.1234/ds-b",
        filename="score.uvl",
        content=b"features\n\tVersionB\n",
    )
    service, _ = _build_unit_dataset_service([entry1, entry2])
    stub_zenodo = _StubZenodoService(doi="10.5072/zenodo.108")
    monkeypatch.setattr("app.features.zenodo.services.ZenodoService", lambda: stub_zenodo)

    form_like = SimpleNamespace(
        get_dsmetadata=lambda: {
            "title": "Form Curated",
            "description": "Created from form-style metadata",
            "publication_type": "DATA_MANAGEMENT_PLAN",
            "publication_doi": "",
            "dataset_doi": "10.9999/should-be-ignored",
            "tags": "tag1, tag2",
        },
        get_authors=lambda: [{"name": "Co Author", "affiliation": "", "orcid": ""}],
    )

    curator = _make_curator(user_id=12, has_profile=False)
    result = service.create_curated_dataset(curator, form_like, [11, 12, 11], session_store={})

    assert result["status"] == "ok"
    dataset = result["dataset"]
    assert dataset.ds_meta_data.publication_type is PublicationType.DATA_MANAGEMENT_PLAN
    assert dataset.ds_meta_data.authors[0].name == "clara@example.com"
    assert dataset.ds_meta_data.dataset_doi == "10.5072/zenodo.108"

    dest_dir = tmp_path / "uploads" / f"user_{curator.id}" / f"dataset_{dataset.id}"
    assert (dest_dir / "score.uvl").read_bytes() == b"features\n\tVersionA\n"
    assert (dest_dir / "score (1).uvl").read_bytes() == b"features\n\tVersionB\n"

    created_files = [fm.files[0] for fm in dataset.feature_models]
    assert [(f.name, f.source_dataset_id, f.source_doi) for f in created_files] == [
        ("score.uvl", 301, "10.1234/ds-a"),
        ("score (1).uvl", 302, "10.1234/ds-b"),
    ]


@pytest.mark.parametrize(
    "bad_ids, expected_code",
    [
        ([], 400),
        (None, 400),
        ([True], 400),
        ([0], 400),
        ([1, 2], 400),  # 2 belongs to an unpublished dataset
        ([1, 999], 404),  # 999 does not exist
        ([1, 3], 404),  # 3 has DOI in DB but missing file on disk
    ],
)
def test_create_curated_dataset_rejects_invalid_selection_without_side_effects(
    tmp_path, monkeypatch, bad_ids, expected_code
):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    published = _make_source_model(
        tmp_path,
        hubfile_id=1,
        dataset_id=101,
        owner_id=2,
        doi="10.1234/published",
        filename="valid.uvl",
        content=b"features\n\tValid\n",
    )
    unpublished = _make_source_model(
        tmp_path,
        hubfile_id=2,
        dataset_id=102,
        owner_id=2,
        doi=None,
        filename="draft.uvl",
        content=b"features\n\tDraft\n",
    )
    missing_disk = _make_source_model(
        tmp_path,
        hubfile_id=3,
        dataset_id=103,
        owner_id=2,
        doi="10.1234/missing-disk",
        filename="ghost.uvl",
        content=b"unused",
    )
    (tmp_path / "uploads" / "user_2" / "dataset_103" / "ghost.uvl").unlink()

    service, fake_session = _build_unit_dataset_service([published, unpublished, missing_disk])
    zenodo_calls = []
    monkeypatch.setattr("app.features.zenodo.services.ZenodoService", lambda: zenodo_calls.append("called"))

    curator = _make_curator(user_id=99)
    session_store = {SELECTED_MODELS_SESSION_KEY: [1]}
    metadata = {"title": "Rejected", "description": "Should not persist"}

    result = service.create_curated_dataset(curator, metadata, bad_ids, session_store=session_store)

    assert result["status"] == "error"
    assert result["code"] == expected_code
    assert service.repository.created == []
    assert service.dsmetadata_repository.created == []
    assert service.feature_model_repository.created == []
    assert service.fmmetadata_repository.created == []
    assert len(service.hubfilerepository.created) == 0
    assert fake_session.commits == 0
    assert not (tmp_path / "uploads" / f"user_{curator.id}").exists()
    assert zenodo_calls == []
    assert session_store == {SELECTED_MODELS_SESSION_KEY: [1]}


def test_create_curated_dataset_rejects_invalid_metadata_without_side_effects(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    published = _make_source_model(
        tmp_path,
        hubfile_id=1,
        dataset_id=101,
        owner_id=2,
        doi="10.1234/published",
        filename="valid.uvl",
        content=b"features\n\tValid\n",
    )
    service, fake_session = _build_unit_dataset_service([published])
    curator = _make_curator(user_id=99)
    session_store = {SELECTED_MODELS_SESSION_KEY: [1]}

    for bad_metadata in (
        None,
        {"title": "", "description": "Valid"},
        {"title": "Valid", "description": "   "},
        {"title": "Valid", "description": "Ok", "publication_type": "not-a-type"},
    ):
        result = service.create_curated_dataset(curator, bad_metadata, [1], session_store=session_store)
        assert result["status"] == "error"
        assert result["code"] == 400

    assert service.repository.created == []
    assert fake_session.commits == 0
    assert session_store == {SELECTED_MODELS_SESSION_KEY: [1]}

    anon_result = service.create_curated_dataset(None, {"title": "Anon", "description": "No user"}, [1])
    assert anon_result["status"] == "error"
    assert anon_result["code"] == 400


def test_create_curated_dataset_preserves_session_when_zenodo_publication_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    published = _make_source_model(
        tmp_path,
        hubfile_id=1,
        dataset_id=101,
        owner_id=2,
        doi="10.1234/published",
        filename="valid.uvl",
        content=b"features\n\tValid\n",
    )
    service, _ = _build_unit_dataset_service([published])
    stub_zenodo = _StubZenodoService(fail_on="publish")
    monkeypatch.setattr("app.features.zenodo.services.ZenodoService", lambda: stub_zenodo)

    curator = _make_curator(user_id=9)
    session_store = {SELECTED_MODELS_SESSION_KEY: [1]}
    metadata = {"title": "Partial Curated", "description": "Fails during publish"}

    result = service.create_curated_dataset(curator, metadata, [1], session_store=session_store)

    assert result["status"] == "partial"
    assert result["code"] == 200
    assert result["doi"] is None
    assert result["dataset"].ds_meta_data.dataset_doi is None
    assert session_store == {SELECTED_MODELS_SESSION_KEY: [1]}


def test_create_curated_dataset_rolls_back_and_cleans_disk_on_copy_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    entry1 = _make_source_model(
        tmp_path,
        hubfile_id=1,
        dataset_id=101,
        owner_id=2,
        doi="10.1234/one",
        filename="first.uvl",
        content=b"features\n\tFirst\n",
    )
    entry2 = _make_source_model(
        tmp_path,
        hubfile_id=2,
        dataset_id=102,
        owner_id=2,
        doi="10.1234/two",
        filename="second.uvl",
        content=b"features\n\tSecond\n",
    )
    service, fake_session = _build_unit_dataset_service([entry1, entry2])
    curator = _make_curator(user_id=9)
    session_store = {SELECTED_MODELS_SESSION_KEY: [1, 2]}
    real_copy2 = shutil.copy2
    copy_count = {"n": 0}

    def _failing_copy2(src, dst, *args, **kwargs):
        copy_count["n"] += 1
        if copy_count["n"] == 2:
            raise OSError("disk full")
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr("app.features.dataset.services.shutil.copy2", _failing_copy2)

    result = service.create_curated_dataset(
        curator,
        {"title": "Rollback Test", "description": "Fails mid-copy"},
        [1, 2],
        session_store=session_store,
    )

    assert result["status"] == "error"
    assert result["code"] == 500
    assert fake_session.commits == 0
    assert fake_session.rollbacks == 1
    assert not (tmp_path / "uploads" / f"user_{curator.id}" / "dataset_50").exists()
    assert session_store == {SELECTED_MODELS_SESSION_KEY: [1, 2]}
