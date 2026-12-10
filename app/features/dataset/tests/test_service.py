"""Service-level tests for dataset — orchestration on top of a real database."""

import os
import shutil
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from flask import session as flask_session
from werkzeug.datastructures import FileStorage

from app.features.auth.repositories import UserRepository
from app.features.dataset.models import PublicationType
from app.features.dataset.repositories import AuthorRepository, DataSetRepository, DSMetaDataRepository
from app.features.dataset.services import (
    SELECTED_MODELS_SESSION_KEY,
    DataSetService,
    DOIMappingService,
    DSDownloadRecordService,
    DSMetaDataService,
    DSViewRecordService,
    ModelSelectionService,
)
from app.features.fakenodo.services import fakenodo_service
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.repositories import HubfileRepository
from app.features.hubfile.services import HubfileService

pytestmark = pytest.mark.service


def _make_user(email):
    return UserRepository().create(email=email, password="secret")


def _make_dataset(user, title="Sample dataset", doi=None):
    meta = DSMetaDataRepository().create(
        title=title,
        description=f"Description for {title}",
        publication_type=PublicationType.DATA_MANAGEMENT_PLAN,
        dataset_doi=doi,
        tags="tag1,tag2",
    )
    return DataSetRepository().create(
        user_id=user.id,
        ds_meta_data_id=meta.id,
        created_at=datetime.now(timezone.utc),
    )


def _uvl_upload(filename, content=b"features\n\tRoot\n"):
    return FileStorage(stream=BytesIO(content), filename=filename, content_type="text/plain")


def test_synchronized_lookups_are_delegated_and_scoped_to_the_user(test_app, clean_database):
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        other = _make_user("other@example.com")
        synced = _make_dataset(owner, title="Synced", doi="10.1234/synced")
        local = _make_dataset(owner, title="Local")
        theirs = _make_dataset(other, title="Theirs", doi="10.1234/theirs")

        service = DataSetService()
        assert [d.id for d in service.get_synchronized(owner.id)] == [synced.id]
        assert [d.id for d in service.get_unsynchronized(owner.id)] == [local.id]
        assert service.get_unsynchronized_dataset(owner.id, local.id).id == local.id
        assert service.count_synchronized_datasets() == 2
        assert {d.id for d in service.latest_synchronized()} == {synced.id, theirs.id}


def test_counts_reflect_the_rows_actually_persisted(test_app, clean_database):
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Counted")
        AuthorRepository().create(name="Ada Lovelace", ds_meta_data_id=dataset.ds_meta_data_id)
        AuthorRepository().create(name="Alan Turing", ds_meta_data_id=dataset.ds_meta_data_id)

        service = DataSetService()
        assert service.count_authors() == 2
        assert service.count_dsmetadata() == 1
        assert service.count() == 1


def test_get_uvlhub_doi_builds_a_url_from_the_configured_domain(test_app, clean_database, monkeypatch):
    monkeypatch.setenv("DOMAIN", "uvlhub.test")
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Published", doi="10.1234/published")

        assert DataSetService().get_uvlhub_doi(dataset) == "http://uvlhub.test/doi/10.1234/published"


def test_get_uvlhub_doi_uses_https_for_forwarded_https_requests(test_app, clean_database, monkeypatch):
    monkeypatch.setenv("DOMAIN", "pre-classical-hub.onrender.com")
    with test_app.test_request_context("/", headers={"X-Forwarded-Proto": "https"}):
        owner = _make_user("https-owner@example.com")
        dataset = _make_dataset(owner, title="Published HTTPS", doi="10.1234/published")

        doi_url = DataSetService().get_uvlhub_doi(dataset)
        assert doi_url == "https://pre-classical-hub.onrender.com/doi/10.1234/published"


def test_get_uvlhub_doi_preserves_explicit_scheme_and_strips_trailing_slash(test_app, clean_database, monkeypatch):
    monkeypatch.setenv("DOMAIN", "https://pre-classical-hub.onrender.com/")
    with test_app.app_context():
        owner = _make_user("scheme-owner@example.com")
        dataset = _make_dataset(owner, title="Published Scheme", doi="10.1234/published")

        doi_url = DataSetService().get_uvlhub_doi(dataset)
        assert doi_url == "https://pre-classical-hub.onrender.com/doi/10.1234/published"


def test_get_uvlhub_doi_uses_https_in_production_without_request(test_app, clean_database, monkeypatch):
    monkeypatch.setenv("DOMAIN", "pre-classical-hub.onrender.com")
    monkeypatch.setenv("FLASK_ENV", "production")
    with test_app.app_context():
        owner = _make_user("prod-owner@example.com")
        dataset = _make_dataset(owner, title="Published Prod", doi="10.1234/published")

        doi_url = DataSetService().get_uvlhub_doi(dataset)
        assert doi_url == "https://pre-classical-hub.onrender.com/doi/10.1234/published"


def test_dsmetadata_service_updates_and_finds_by_doi(test_app, clean_database):
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Draft")

        service = DSMetaDataService()
        assert service.filter_by_doi("10.1234/minted") is None

        service.update(dataset.ds_meta_data_id, dataset_doi="10.1234/minted", deposition_id=99)

        found = service.filter_by_doi("10.1234/minted")
        assert found is not None
        assert found.id == dataset.ds_meta_data_id
        assert found.deposition_id == 99


def test_doi_mapping_service_unwraps_the_new_doi(test_app, clean_database):
    with test_app.app_context():
        service = DOIMappingService()
        service.create(dataset_doi_old="10.1234/old", dataset_doi_new="10.5678/new")

        assert service.get_new_doi("10.1234/old") == "10.5678/new"
        assert service.get_new_doi("10.1234/unknown") is None


def test_record_download_is_recorded_once_per_cookie(test_app, clean_database):
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Downloadable")

        service = DSDownloadRecordService()
        service.record_download(owner, dataset.id, "cookie-a")
        service.record_download(owner, dataset.id, "cookie-a")
        assert service.count() == 1

        service.record_download(owner, dataset.id, "cookie-b")
        assert service.count() == 2


def test_create_cookie_registers_a_single_view_per_cookie(test_app, clean_database):
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Viewable")

        service = DSViewRecordService()
        with test_app.test_request_context("/", headers={"Cookie": "view_cookie=abc-123"}):
            assert service.create_cookie(dataset) == "abc-123"
            assert service.count() == 1

            # Same visitor, same cookie: no duplicate row.
            assert service.create_cookie(dataset) == "abc-123"
            assert service.count() == 1

        with test_app.test_request_context("/", headers={"Cookie": "view_cookie=def-456"}):
            service.create_cookie(dataset)
            assert service.count() == 2


def test_save_temp_file_rejects_files_that_are_not_uvl(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        result = DataSetService().save_temp_file(_uvl_upload("notes.txt"), owner)

        assert result["status"] == "error"
        assert result["code"] == 400
        assert result["message"] == "No valid file"
        assert not os.path.isdir(owner.temp_folder())


def test_save_temp_file_disambiguates_repeated_filenames(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        service = DataSetService()

        first = service.save_temp_file(_uvl_upload("model.uvl"), owner)
        second = service.save_temp_file(_uvl_upload("model.uvl"), owner)
        third = service.save_temp_file(_uvl_upload("model.uvl"), owner)

        assert first["filename"] == "model.uvl"
        assert second["filename"] == "model (1).uvl"
        assert third["filename"] == "model (2).uvl"
        assert sorted(os.listdir(owner.temp_folder())) == ["model (1).uvl", "model (2).uvl", "model.uvl"]


def test_delete_temp_file_removes_an_uploaded_file(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        service = DataSetService()

        saved = service.save_temp_file(_uvl_upload("model.uvl"), owner)
        assert os.path.exists(os.path.join(owner.temp_folder(), saved["filename"]))

        deleted = service.delete_temp_file(saved["filename"], owner)
        assert deleted["code"] == 200
        assert not os.path.exists(os.path.join(owner.temp_folder(), saved["filename"]))

        # Deleting the same file twice, or passing no filename at all, is an error.
        assert service.delete_temp_file(saved["filename"], owner)["code"] == 404
        assert service.delete_temp_file("", owner)["code"] == 400


def test_build_download_archive_zips_the_dataset_upload_folder(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Zippable")
        source_dir = tmp_path / "uploads" / f"user_{owner.id}" / f"dataset_{dataset.id}"
        source_dir.mkdir(parents=True)
        (source_dir / "file1.uvl").write_text("features\n\tRoot\n")

        tmp_dir, zip_name = DataSetService().build_download_archive(dataset)

        assert zip_name == f"dataset_{dataset.id}.zip"
        with ZipFile(os.path.join(tmp_dir, zip_name)) as archive:
            assert archive.namelist() == [f"dataset_{dataset.id}/file1.uvl"]
            assert archive.read(f"dataset_{dataset.id}/file1.uvl") == b"features\n\tRoot\n"
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_build_download_archive_yields_an_empty_zip_when_nothing_was_uploaded(
    test_app, clean_database, monkeypatch, tmp_path
):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        dataset = _make_dataset(owner, title="Empty")

        tmp_dir, zip_name = DataSetService().build_download_archive(dataset)
        with ZipFile(os.path.join(tmp_dir, zip_name)) as archive:
            assert archive.namelist() == []
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_save_temp_file_rejects_and_discards_invalid_uvl(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")

        result = DataSetService().save_temp_file(_uvl_upload("broken.uvl", b"this is { not uvl\n"), owner)

        assert result["code"] == 400
        assert result["message"] == "UVL not valid: broken.uvl"
        assert result["errors"]
        assert os.listdir(owner.temp_folder()) == []


def test_save_temp_file_keeps_path_like_filenames_inside_the_temp_folder(
    test_app, clean_database, monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        service = DataSetService()

        result = service.save_temp_file(_uvl_upload("../../escape.uvl"), owner)

        assert result["filename"] == "escape.uvl"
        assert os.listdir(owner.temp_folder()) == ["escape.uvl"]
        assert not (tmp_path / "escape.uvl").exists()
        assert service.delete_temp_file("../../escape.uvl", owner)["code"] == 200
        assert os.listdir(owner.temp_folder()) == []


def test_import_models_from_zip_stores_valid_models_in_the_temp_folder(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("model.uvl", "features\n\tRoot\n")
        archive.writestr("broken.uvl", "this is { not uvl\n")
    buffer.seek(0)
    with test_app.app_context():
        owner = _make_user("owner@example.com")

        result = DataSetService().import_models_from_zip(FileStorage(stream=buffer, filename="models.zip"), owner)

        assert result["code"] == 200
        assert result["imported"] == ["model.uvl"]
        assert [item["file"] for item in result["rejected"]] == ["broken.uvl"]
        assert os.listdir(owner.temp_folder()) == ["model.uvl"]


def test_import_models_rejects_unknown_dataset_types(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        service = DataSetService()

        from_zip = service.import_models_from_zip(_uvl_upload("models.zip"), owner, "unknown")
        from_github = service.import_models_from_github("https://github.com/o/r", "", "", owner, "unknown")

        assert from_zip["code"] == from_github["code"] == 400
        assert from_zip["message"] == from_github["message"] == "Unknown dataset type: unknown"


def test_save_temp_file_rejects_unknown_dataset_types(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with test_app.app_context():
        owner = _make_user("owner@example.com")

        result = DataSetService().save_temp_file(_uvl_upload("model.uvl"), owner, "unknown")

        assert result["code"] == 400
        assert result["message"] == "Unknown dataset type: unknown"


def _attach_hubfile(dataset, name="model.uvl"):
    fm_meta = FMMetaDataRepository().create(
        uvl_filename=name,
        title=f"Model {name}",
        description="Feature model description",
        publication_type=PublicationType.SOFTWARE_DOCUMENTATION,
    )
    feature_model = FeatureModelRepository().create(data_set_id=dataset.id, fm_meta_data_id=fm_meta.id)
    return HubfileRepository().create(name=name, checksum="deadbeef", size=128, feature_model_id=feature_model.id)


def test_model_selection_service_validates_against_database_and_manages_session(test_app, clean_database):
    with test_app.app_context():
        owner = _make_user("owner@example.com")
        published = _make_dataset(owner, title="Published", doi="10.1234/published")
        unpublished = _make_dataset(owner, title="Local draft", doi=None)
        pub_file = _attach_hubfile(published, name="published.uvl")
        unpub_file = _attach_hubfile(unpublished, name="draft.uvl")

        service = ModelSelectionService()
        session_store = {}

        added = service.toggle_model(pub_file.id, session_store)
        assert added["code"] == 200
        assert added["selected"] is True
        assert added["selected_ids"] == [pub_file.id]
        assert added["count"] == 1

        rejected_unpublished = service.toggle_model(unpub_file.id, session_store)
        assert rejected_unpublished["code"] == 400
        assert rejected_unpublished["status"] == "error"
        assert session_store[SELECTED_MODELS_SESSION_KEY] == [pub_file.id]

        rejected_missing = service.toggle_model(pub_file.id + 9999, session_store)
        assert rejected_missing["code"] == 404
        assert rejected_missing["status"] == "error"
        assert session_store[SELECTED_MODELS_SESSION_KEY] == [pub_file.id]

        removed = service.toggle_model(pub_file.id, session_store)
        assert removed["code"] == 200
        assert removed["selected"] is False
        assert removed["selected_ids"] == []
        assert removed["count"] == 0

        service.toggle_model(pub_file.id, session_store)
        cleared = service.clear_selection(session_store)
        assert cleared == {"status": "ok", "code": 200, "selected_ids": [], "count": 0}
        assert SELECTED_MODELS_SESSION_KEY not in session_store


class _FlaskResponseAdapter:
    def __init__(self, flask_response):
        self.status_code = flask_response.status_code
        self.content = flask_response.data
        self._flask_response = flask_response

    def json(self):
        return self._flask_response.get_json()


class _FakenodoRequestsBridge:
    def __init__(self, app):
        self.client = app.test_client()

    def get(self, url, params=None, headers=None):
        path = urlsplit(url).path
        return _FlaskResponseAdapter(self.client.get(path, query_string=params, headers=headers))

    def post(self, url, params=None, json=None, data=None, files=None, headers=None):
        path = urlsplit(url).path
        if files:
            form_data = dict(data or {})
            file_obj = files["file"]
            filename = os.path.basename(getattr(file_obj, "name", form_data.get("name", "model.uvl")))
            form_data["file"] = (BytesIO(file_obj.read()), filename)
            return _FlaskResponseAdapter(
                self.client.post(path, query_string=params, data=form_data, content_type="multipart/form-data")
            )
        if json is not None:
            return _FlaskResponseAdapter(self.client.post(path, query_string=params, json=json, headers=headers))
        return _FlaskResponseAdapter(self.client.post(path, query_string=params, data=data, headers=headers))


def _configure_fakenodo(test_app, monkeypatch, tmp_path):
    fakenodo_service.reset()
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    monkeypatch.delenv("UPLOADS_DIR", raising=False)
    monkeypatch.setenv("ZENODO_API_URL", "http://fakenodo.test/fakenodo/api/deposit/depositions")
    monkeypatch.setenv("ZENODO_ACCESS_TOKEN", "fakenodo-token")
    monkeypatch.setattr("app.features.zenodo.services.requests", _FakenodoRequestsBridge(test_app))


def _attach_physical_hubfile(dataset, tmp_path, name="model.uvl", content=b"features\n\tRoot\n"):
    file_dir = tmp_path / "uploads" / f"user_{dataset.user_id}" / f"dataset_{dataset.id}"
    file_dir.mkdir(parents=True, exist_ok=True)
    file_path = file_dir / name
    file_path.write_bytes(content)

    fm_meta = FMMetaDataRepository().create(
        uvl_filename=name,
        title=f"Model {name}",
        description="Feature model description",
        publication_type=PublicationType.SOFTWARE_DOCUMENTATION,
    )
    feature_model = FeatureModelRepository().create(data_set_id=dataset.id, fm_meta_data_id=fm_meta.id)
    return HubfileRepository().create(
        name=name,
        checksum="deadbeef",
        size=len(content),
        feature_model_id=feature_model.id,
    )


def test_create_curated_dataset_copies_files_records_provenance_and_publishes_to_fakenodo(
    test_app, clean_database, monkeypatch, tmp_path
):
    _configure_fakenodo(test_app, monkeypatch, tmp_path)
    try:
        with test_app.app_context():
            owner1 = _make_user("owner1@example.com")
            owner2 = _make_user("owner2@example.com")
            curator = _make_user("curator@example.com")

            ds1 = _make_dataset(owner1, title="Published Source 1", doi="10.1234/source-1")
            ds2 = _make_dataset(owner2, title="Published Source 2", doi="10.1234/source-2")
            src_file1 = _attach_physical_hubfile(ds1, tmp_path, name="alpha.uvl", content=b"features\n\tAlpha\n")
            src_file2 = _attach_physical_hubfile(ds2, tmp_path, name="beta.uvl", content=b"features\n\tBeta\n")

            session_store = {SELECTED_MODELS_SESSION_KEY: [src_file1.id, src_file2.id]}
            metadata = {
                "title": "Curated Masterpiece",
                "description": "Independent dataset built from two published datasets",
                "publication_type": PublicationType.JOURNAL_ARTICLE,
                "tags": "curated, classical",
                "authors": [{"name": "Guest Curator", "affiliation": "Conservatory"}],
            }

            result = DataSetService().create_curated_dataset(
                curator, metadata, [src_file1.id, src_file2.id], session_store=session_store
            )

            assert result["status"] == "ok"
            assert result["code"] == 200
            assert result["doi"] == "10.5072/zenodo.1"
            assert result["doi"] not in {"10.1234/source-1", "10.1234/source-2"}

            curated = DataSetRepository().get_by_id(result["dataset_id"])
            assert curated is not None
            assert curated.user_id == curator.id
            assert curated.ds_meta_data.dataset_doi == "10.5072/zenodo.1"
            assert curated.ds_meta_data.deposition_id == 1
            assert [a.name for a in curated.ds_meta_data.authors] == ["curator@example.com", "Guest Curator"]

            curated_files = curated.files()
            assert len(curated_files) == 2

            # Each copied file resides in the curator's dataset folder and stays independent from source files.
            hubfile_service = HubfileService()
            hubfile_repo = HubfileRepository()
            by_name = {f.name: f for f in curated_files}
            assert set(by_name) == {"alpha.uvl", "beta.uvl"}

            alpha_copy = by_name["alpha.uvl"]
            beta_copy = by_name["beta.uvl"]
            assert alpha_copy.source_dataset_id == ds1.id
            assert alpha_copy.source_doi == "10.1234/source-1"
            assert beta_copy.source_dataset_id == ds2.id
            assert beta_copy.source_doi == "10.1234/source-2"
            assert hubfile_repo.get_dataset_by_hubfile(alpha_copy).id == curated.id
            assert hubfile_repo.get_dataset_by_hubfile(beta_copy).id == curated.id

            alpha_path = Path(hubfile_service.get_path_by_hubfile(alpha_copy))
            beta_path = Path(hubfile_service.get_path_by_hubfile(beta_copy))
            assert alpha_path.read_bytes() == b"features\n\tAlpha\n"
            assert beta_path.read_bytes() == b"features\n\tBeta\n"

            src_alpha_path = tmp_path / "uploads" / f"user_{owner1.id}" / f"dataset_{ds1.id}" / "alpha.uvl"
            src_alpha_path.write_bytes(b"mutated-original")
            assert alpha_path.read_bytes() == b"features\n\tAlpha\n"

            depositions = fakenodo_service.list_depositions()
            assert len(depositions) == 1
            assert depositions[0]["submitted"] is True
            assert depositions[0]["doi"] == "10.5072/zenodo.1"
            assert [entry["filename"] for entry in depositions[0]["files"]] == ["alpha.uvl", "beta.uvl"]
            assert SELECTED_MODELS_SESSION_KEY not in session_store
    finally:
        fakenodo_service.reset()


def test_create_curated_dataset_clears_active_flask_session_when_session_store_omitted(
    test_app, clean_database, monkeypatch, tmp_path
):
    _configure_fakenodo(test_app, monkeypatch, tmp_path)
    try:
        with test_app.app_context():
            owner = _make_user("owner-ctx@example.com")
            curator = _make_user("curator-ctx@example.com")
            ds1 = _make_dataset(owner, title="DS 1", doi="10.1234/ctx-1")
            ds2 = _make_dataset(owner, title="DS 2", doi="10.1234/ctx-2")
            f1 = _attach_physical_hubfile(ds1, tmp_path, name="one.uvl", content=b"features\n\tOne\n")
            f2 = _attach_physical_hubfile(ds2, tmp_path, name="two.uvl", content=b"features\n\tTwo\n")

            with test_app.test_request_context("/"):
                flask_session[SELECTED_MODELS_SESSION_KEY] = [f1.id, f2.id]
                result = DataSetService().create_curated_dataset(
                    curator,
                    {"title": "Request Context Curated", "description": "Clears flask session"},
                    [f1.id, f2.id],
                )
                assert result["status"] == "ok"
                assert SELECTED_MODELS_SESSION_KEY not in flask_session
    finally:
        fakenodo_service.reset()


def test_create_curated_dataset_disambiguates_colliding_filenames_with_fakenodo(
    test_app, clean_database, monkeypatch, tmp_path
):
    _configure_fakenodo(test_app, monkeypatch, tmp_path)
    try:
        with test_app.app_context():
            owner1 = _make_user("col1@example.com")
            owner2 = _make_user("col2@example.com")
            curator = _make_user("col-curator@example.com")
            ds1 = _make_dataset(owner1, title="DS A", doi="10.1234/col-a")
            ds2 = _make_dataset(owner2, title="DS B", doi="10.1234/col-b")
            f1 = _attach_physical_hubfile(ds1, tmp_path, name="shared.uvl", content=b"features\n\tSharedA\n")
            f2 = _attach_physical_hubfile(ds2, tmp_path, name="shared.uvl", content=b"features\n\tSharedB\n")

            result = DataSetService().create_curated_dataset(
                curator,
                {"title": "Collision Curated", "description": "Preserves colliding filenames"},
                [f1.id, f2.id],
                session_store={SELECTED_MODELS_SESSION_KEY: [f1.id, f2.id]},
            )

            assert result["status"] == "ok"
            curated = DataSetRepository().get_by_id(result["dataset_id"])
            files_by_name = {f.name: f for f in curated.files()}
            assert set(files_by_name) == {"shared.uvl", "shared (1).uvl"}
            assert files_by_name["shared.uvl"].source_dataset_id == ds1.id
            assert files_by_name["shared.uvl"].source_doi == "10.1234/col-a"
            assert files_by_name["shared (1).uvl"].source_dataset_id == ds2.id
            assert files_by_name["shared (1).uvl"].source_doi == "10.1234/col-b"

            depositions = fakenodo_service.list_depositions()
            assert [entry["filename"] for entry in depositions[0]["files"]] == ["shared.uvl", "shared (1).uvl"]
    finally:
        fakenodo_service.reset()


def test_create_curated_dataset_rejects_empty_or_unpublished_selection_without_db_or_disk_orphans(
    test_app, clean_database, monkeypatch, tmp_path
):
    _configure_fakenodo(test_app, monkeypatch, tmp_path)
    try:
        with test_app.app_context():
            owner = _make_user("src-owner@example.com")
            curator = _make_user("rejected-curator@example.com")
            published = _make_dataset(owner, title="Published", doi="10.1234/pub")
            unpublished = _make_dataset(owner, title="Unpublished", doi=None)
            pub_file = _attach_physical_hubfile(published, tmp_path, name="pub.uvl", content=b"features\n\tPub\n")
            unpub_file = _attach_physical_hubfile(
                unpublished, tmp_path, name="unpub.uvl", content=b"features\n\tDraft\n"
            )

            service = DataSetService()
            counts_before = (
                DataSetRepository().count(),
                DSMetaDataRepository().count(),
                FeatureModelRepository().count(),
                FMMetaDataRepository().count(),
                HubfileRepository().count(),
                AuthorRepository().count(),
            )
            metadata = {"title": "Should Fail", "description": "Must leave no DB rows or orphan files"}

            for bad_ids, expected_code in (
                ([], 400),
                ([pub_file.id, unpub_file.id], 400),
                ([pub_file.id, pub_file.id + 9999], 404),
            ):
                session_store = {SELECTED_MODELS_SESSION_KEY: [pub_file.id]}
                result = service.create_curated_dataset(curator, metadata, bad_ids, session_store=session_store)
                assert result["status"] == "error"
                assert result["code"] == expected_code
                assert session_store == {SELECTED_MODELS_SESSION_KEY: [pub_file.id]}

            counts_after = (
                DataSetRepository().count(),
                DSMetaDataRepository().count(),
                FeatureModelRepository().count(),
                FMMetaDataRepository().count(),
                HubfileRepository().count(),
                AuthorRepository().count(),
            )
            assert counts_after == counts_before
            assert not (tmp_path / "uploads" / f"user_{curator.id}").exists()
            assert fakenodo_service.list_depositions() == []
    finally:
        fakenodo_service.reset()
