"""HTTP integration tests for dataset via the Flask test client.

Covers the HTML routes (list / DOI landing page / unsynchronized view / temp
file endpoints) as well as the ``/api/v1/datasets`` REST resource.
"""

import hashlib
import io
import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import pytest
from flask import template_rendered
from werkzeug.serving import make_server

from app import db
from app.features.auth.repositories import UserRepository
from app.features.dataset import importers
from app.features.dataset.models import PublicationType
from app.features.dataset.repositories import DataSetRepository, DOIMappingRepository, DSMetaDataRepository
from app.features.dataset.services import SELECTED_MODELS_SESSION_KEY, DataSetService
from app.features.fakenodo.services import fakenodo_service
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.repositories import HubfileRepository
from app.features.hubfile.services import HubfileService
from app.features.zenodo.services import ZenodoService

pytestmark = pytest.mark.integration


def _signup(test_client, email="owner@example.com", password="ownerpass"):
    """Register a user through the auth blueprint; the response leaves them logged in."""
    response = test_client.post(
        "/signup/",
        data={"email": email, "password": password, "name": "Olivia", "surname": "Owner"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    with test_client.application.app_context():
        return UserRepository().get_by_email(email).id


def _make_dataset(user_id, title="Sample dataset", doi=None, tags="tag1,tag2"):
    meta = DSMetaDataRepository().create(
        title=title,
        description=f"Description for {title}",
        publication_type=PublicationType.DATA_MANAGEMENT_PLAN,
        dataset_doi=doi,
        deposition_id=7,
        tags=tags,
    )
    return DataSetRepository().create(
        user_id=user_id,
        ds_meta_data_id=meta.id,
        created_at=datetime.now(timezone.utc),
    )


def _attach_file(dataset, name="file1.uvl", size=2048):
    fm_meta = FMMetaDataRepository().create(
        uvl_filename=name,
        title="Feature model",
        description="A feature model",
        publication_type=PublicationType.SOFTWARE_DOCUMENTATION,
    )
    feature_model = FeatureModelRepository().create(data_set_id=dataset.id, fm_meta_data_id=fm_meta.id)
    return HubfileRepository().create(name=name, checksum="deadbeef", size=size, feature_model_id=feature_model.id)


def test_upload_page_redirects_anonymous_visitors_to_login(test_client):
    response = test_client.get("/dataset/upload", follow_redirects=False)

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_list_dataset_shows_only_the_logged_in_users_datasets(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        stranger = UserRepository().create(email="stranger@example.com", password="pass")
        _make_dataset(user_id, title="My published dataset", doi="10.1234/mine")
        _make_dataset(user_id, title="My local dataset")
        _make_dataset(stranger.id, title="Somebody elses dataset", doi="10.1234/theirs")

    response = test_client.get("/dataset/list")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "My published dataset" in body
    assert "My local dataset" in body
    assert "Somebody elses dataset" not in body


def test_unsynchronized_dataset_page_renders_for_its_owner(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        dataset_id = _make_dataset(user_id, title="Work in progress").id

    response = test_client.get(f"/dataset/unsynchronized/{dataset_id}/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Work in progress" in body
    assert "Data Management Plan" in body


def test_unsynchronized_dataset_page_404s_once_the_dataset_has_a_doi(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        dataset_id = _make_dataset(user_id, title="Published", doi="10.1234/published").id

    assert test_client.get(f"/dataset/unsynchronized/{dataset_id}/").status_code == 404


def test_doi_landing_page_renders_the_dataset_and_sets_a_view_cookie(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        _make_dataset(user_id, title="Findable dataset", doi="10.1234/findable")

    response = test_client.get("/doi/10.1234/findable/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Findable dataset" in body
    assert "view_cookie" in response.headers.get("Set-Cookie", "")


def test_doi_landing_page_renders_a_dataset_without_tags(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        _make_dataset(user_id, title="Untagged dataset", doi="10.1234/untagged", tags=None)

    response = test_client.get("/doi/10.1234/untagged/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Untagged dataset" in body


def test_doi_landing_page_redirects_a_superseded_doi(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        _make_dataset(user_id, title="Findable dataset", doi="10.5678/new")
        DOIMappingRepository().create(dataset_doi_old="10.1234/old", dataset_doi_new="10.5678/new")

    response = test_client.get("/doi/10.1234/old/", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/doi/10.5678/new/")


def test_doi_landing_page_404s_for_an_unknown_doi(test_client):
    assert test_client.get("/doi/10.1234/does-not-exist/").status_code == 404


def test_doi_landing_page_renders_fakenodo_record_link_from_zenodo_api_url(test_client, monkeypatch):
    monkeypatch.setenv("ZENODO_API_URL", "http://localhost:5000/fakenodo/api/deposit/depositions")
    user_id = _signup(test_client)
    with test_client.application.app_context():
        _make_dataset(user_id, title="Fakenodo dataset", doi="10.1234/fakenodo")

    response = test_client.get("/doi/10.1234/fakenodo/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "http://localhost:5000/fakenodo/records/7" in body
    assert "zenodo.org/records/" not in body


def test_doi_landing_page_renders_sandbox_record_link_when_zenodo_api_url_unset(test_client, monkeypatch):
    monkeypatch.delenv("ZENODO_API_URL", raising=False)
    monkeypatch.setenv("FLASK_ENV", "development")
    user_id = _signup(test_client)
    with test_client.application.app_context():
        _make_dataset(user_id, title="Sandbox dataset", doi="10.1234/sandbox")

    response = test_client.get("/doi/10.1234/sandbox/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "https://sandbox.zenodo.org/records/7" in body


def test_upload_dataset_rejects_a_form_that_fails_validation(test_client):
    _signup(test_client)

    response = test_client.post("/dataset/upload", data={"title": "", "desc": ""})

    assert response.status_code == 400
    errors = response.get_json()["message"]
    assert "title" in errors
    assert "desc" in errors


def test_upload_publishes_to_fakenodo_over_http(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    monkeypatch.delenv("UPLOADS_DIR", raising=False)
    fakenodo_service.reset()
    server = make_server("127.0.0.1", 0, test_client.application)
    fakenodo_url = f"http://127.0.0.1:{server.server_port}/fakenodo"
    monkeypatch.setenv("ZENODO_API_URL", f"{fakenodo_url}/api/deposit/depositions")
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        _signup(test_client)
        upload = test_client.post(
            "/dataset/file/upload",
            data={"file": (io.BytesIO(b"features\n\tRoot\n"), "score.uvl")},
            content_type="multipart/form-data",
        )
        assert upload.status_code == 200
        filename = upload.get_json()["filename"]

        publication = test_client.post(
            "/dataset/upload",
            data={
                "title": "Published with Fakenodo",
                "desc": "An example model published by the normal upload form",
                "publication_type": "datamanagementplan",
                "feature_models-0-uvl_filename": filename,
                "feature_models-0-title": "Example model",
                "feature_models-0-desc": "Metadata for the uploaded UVL file",
                "feature_models-0-publication_type": "other",
            },
        )
        assert publication.status_code == 200, publication.get_json()
        assert publication.get_json()["message"] == "Everything works!"

        depositions = test_client.get("/fakenodo/api/deposit/depositions").get_json()
        assert len(depositions) == 1
        deposition = depositions[0]
        assert deposition["submitted"] is True
        assert deposition["metadata"]["title"] == "Published with Fakenodo"
        assert deposition["files"] == [{"filename": filename}]

        [dataset] = test_client.get("/api/v1/datasets/").get_json()["items"]
        assert urlsplit(dataset["doi"]).path.rstrip("/") == f"/doi/{deposition['doi']}"
        detail = test_client.get(f"/doi/{deposition['doi']}/")
        assert detail.status_code == 200
        html = detail.get_data(as_text=True)
        assert f'{fakenodo_url}/records/{deposition["id"]}' in html
        assert filename in html
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()
        fakenodo_service.reset()


def test_temp_file_upload_rejects_anything_that_is_not_uvl(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _signup(test_client)

    response = test_client.post(
        "/dataset/file/upload",
        data={"file": (io.BytesIO(b"not a model"), "notes.txt")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["message"] == "No valid file"


def test_temp_uvl_file_can_be_uploaded_and_then_deleted(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _signup(test_client)

    upload = test_client.post(
        "/dataset/file/upload",
        data={"file": (io.BytesIO(b"features\n\tRoot\n"), "model.uvl")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 200
    filename = upload.get_json()["filename"]
    assert filename == "model.uvl"

    deleted = test_client.post("/dataset/file/delete", json={"file": filename})
    assert deleted.status_code == 200
    assert deleted.get_json()["message"] == "File deleted successfully"

    # The file is gone, so a second delete reports it as missing.
    missing = test_client.post("/dataset/file/delete", json={"file": filename})
    assert missing.status_code == 404
    assert missing.get_json()["error"] == "Error: File not found"


def test_temp_file_upload_rejects_uvl_with_syntax_errors(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _signup(test_client)

    response = test_client.post(
        "/dataset/file/upload",
        data={"file": (io.BytesIO(b"this is { not uvl\n"), "broken.uvl"), "dataset_type": "uvl"},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    body = response.get_json()
    assert body["message"] == "UVL not valid: broken.uvl"
    assert body["errors"]


def test_upload_page_configures_dropzone_from_the_dataset_type(test_client):
    _signup(test_client)

    page = test_client.get("/dataset/upload").get_data(as_text=True)

    assert "acceptedFiles: '.uvl'" in page
    assert "params: {dataset_type: 'uvl'}" in page


def test_temp_file_delete_redirects_anonymous_visitors_to_login(test_client):
    response = test_client.post("/dataset/file/delete", json={"file": "model.uvl"}, follow_redirects=False)

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_api_lists_every_dataset_with_its_files(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        first = _make_dataset(user_id, title="First dataset", doi="10.1234/first")
        file_id = _attach_file(first, name="file1.uvl", size=2048).id
        _make_dataset(user_id, title="Second dataset")

    response = test_client.get("/api/v1/datasets/")
    payload = response.get_json()

    assert response.status_code == 200
    assert {item["name"] for item in payload["items"]} == {"First dataset", "Second dataset"}

    published = next(item for item in payload["items"] if item["name"] == "First dataset")
    assert published["doi"].endswith("/doi/10.1234/first")
    assert published["files"] == [{"file_id": file_id, "file_name": "file1.uvl", "size": "2.0 KB"}]
    assert "created" in published


def test_api_returns_a_single_dataset_or_404(test_client):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        dataset_id = _make_dataset(user_id, title="Only dataset", doi="10.1234/only").id

    found = test_client.get(f"/api/v1/datasets/{dataset_id}")
    assert found.status_code == 200
    assert found.get_json()["dataset_id"] == dataset_id
    assert found.get_json()["name"] == "Only dataset"
    assert found.get_json()["files"] == []

    missing = test_client.get(f"/api/v1/datasets/{dataset_id + 999}")
    assert missing.status_code == 404
    assert missing.get_json()["message"] == "DataSet not found"


def test_model_selection_toggle_adds_published_models_without_duplicates(test_client):
    with test_client.application.app_context():
        owner = UserRepository().create(email="selector@example.com", password="pass")
        ds1 = _make_dataset(owner.id, title="Published 1", doi="10.1234/pub-1")
        ds2 = _make_dataset(owner.id, title="Published 2", doi="10.1234/pub-2")
        file1_id = _attach_file(ds1, name="model1.uvl").id
        file2_id = _attach_file(ds2, name="model2.uvl").id

    # Seed duplicate raw entries in session to also confirm deduplication on toggle.
    with test_client.session_transaction() as sess:
        sess[SELECTED_MODELS_SESSION_KEY] = [file1_id, file1_id]

    res_second = test_client.post(f"/dataset/selection/toggle/{file2_id}")
    payload_second = res_second.get_json()
    assert res_second.status_code == 200
    assert payload_second == {
        "status": "ok",
        "hubfile_id": file2_id,
        "selected": True,
        "selected_ids": [file1_id, file2_id],
        "count": 2,
    }

    with test_client.session_transaction() as sess:
        assert sess[SELECTED_MODELS_SESSION_KEY] == [file1_id, file2_id]


def test_model_selection_toggle_removes_already_selected_model(test_client):
    with test_client.application.app_context():
        owner = UserRepository().create(email="toggler@example.com", password="pass")
        ds1 = _make_dataset(owner.id, title="Published 1", doi="10.1234/pub-1")
        ds2 = _make_dataset(owner.id, title="Published 2", doi="10.1234/pub-2")
        file1_id = _attach_file(ds1, name="model1.uvl").id
        file2_id = _attach_file(ds2, name="model2.uvl").id

    first_add = test_client.post(f"/dataset/selection/toggle/{file1_id}")
    assert first_add.status_code == 200
    assert first_add.get_json()["selected"] is True
    assert first_add.get_json()["count"] == 1

    second_add = test_client.post(f"/dataset/selection/toggle/{file2_id}")
    assert second_add.status_code == 200
    assert second_add.get_json()["count"] == 2

    remove_first = test_client.post(f"/dataset/selection/toggle/{file1_id}")
    assert remove_first.status_code == 200
    assert remove_first.get_json() == {
        "status": "ok",
        "hubfile_id": file1_id,
        "selected": False,
        "selected_ids": [file2_id],
        "count": 1,
    }

    with test_client.session_transaction() as sess:
        assert sess[SELECTED_MODELS_SESSION_KEY] == [file2_id]


def test_model_selection_toggle_rejects_missing_and_unpublished_models(test_client):
    with test_client.application.app_context():
        owner = UserRepository().create(email="validator@example.com", password="pass")
        published = _make_dataset(owner.id, title="Published", doi="10.1234/pub")
        unpublished = _make_dataset(owner.id, title="Draft", doi=None)
        pub_file_id = _attach_file(published, name="pub.uvl").id
        unpub_file_id = _attach_file(unpublished, name="draft.uvl").id

    missing_empty = test_client.post(f"/dataset/selection/toggle/{unpub_file_id + 9999}")
    assert missing_empty.status_code == 404
    assert missing_empty.get_json()["status"] == "error"
    assert missing_empty.get_json()["count"] == 0

    unpub_empty = test_client.post(f"/dataset/selection/toggle/{unpub_file_id}")
    assert unpub_empty.status_code == 400
    assert unpub_empty.get_json()["status"] == "error"
    assert unpub_empty.get_json()["count"] == 0

    with test_client.session_transaction() as sess:
        assert SELECTED_MODELS_SESSION_KEY not in sess

    assert test_client.post(f"/dataset/selection/toggle/{pub_file_id}").status_code == 200

    missing_with_existing = test_client.post(f"/dataset/selection/toggle/{unpub_file_id + 9999}")
    assert missing_with_existing.status_code == 404
    assert missing_with_existing.get_json()["selected_ids"] == [pub_file_id]
    assert missing_with_existing.get_json()["count"] == 1

    unpub_with_existing = test_client.post(f"/dataset/selection/toggle/{unpub_file_id}")
    assert unpub_with_existing.status_code == 400
    assert unpub_with_existing.get_json()["selected_ids"] == [pub_file_id]
    assert unpub_with_existing.get_json()["count"] == 1

    with test_client.session_transaction() as sess:
        assert sess[SELECTED_MODELS_SESSION_KEY] == [pub_file_id]


def test_model_selection_clear_empties_session(test_client):
    with test_client.application.app_context():
        owner = UserRepository().create(email="clearer@example.com", password="pass")
        published = _make_dataset(owner.id, title="Published", doi="10.1234/pub-clear")
        file_id = _attach_file(published, name="pub.uvl").id

    assert test_client.post(f"/dataset/selection/toggle/{file_id}").status_code == 200

    cleared = test_client.post("/dataset/selection/clear")
    assert cleared.status_code == 200
    assert cleared.get_json() == {"status": "ok", "selected_ids": [], "count": 0}

    with test_client.session_transaction() as sess:
        assert SELECTED_MODELS_SESSION_KEY not in sess


def test_model_selection_context_processor_exposes_globals_across_routes(test_client):
    with test_client.application.app_context():
        owner = UserRepository().create(email="jinja@example.com", password="pass")
        published = _make_dataset(owner.id, title="Published", doi="10.1234/pub-jinja")
        file_id = _attach_file(published, name="pub.uvl").id

    recorded = []

    def _capture(sender, template, context, **extra):
        recorded.append((template.name, context))

    with template_rendered.connected_to(_capture, test_client.application):
        assert test_client.get("/").status_code == 200
        assert recorded[-1][1]["selected_model_ids"] == []
        assert recorded[-1][1]["selected_models_count"] == 0

        assert test_client.post(f"/dataset/selection/toggle/{file_id}").status_code == 200
        assert test_client.get("/").status_code == 200
        assert recorded[-1][1]["selected_model_ids"] == [file_id]
        assert recorded[-1][1]["selected_models_count"] == 1

        assert test_client.post("/dataset/selection/clear").status_code == 200
        assert test_client.get("/").status_code == 200
        assert recorded[-1][1]["selected_model_ids"] == []
        assert recorded[-1][1]["selected_models_count"] == 0


def _zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _temp_folder_of(test_client, user_id):
    with test_client.application.app_context():
        return UserRepository().get_by_id(user_id).temp_folder()


def test_zip_import_adds_valid_models_and_explains_every_rejection(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    user_id = _signup(test_client)
    archive = _zip_bytes(
        {
            "models/good.uvl": b"features\n\tRoot\n",
            "models/broken.uvl": b"this is { not uvl\n",
            "../escape.uvl": b"features\n\tRoot\n",
            "notes.txt": b"notes",
        }
    )

    response = test_client.post(
        "/dataset/file/import/zip",
        data={"file": (io.BytesIO(archive), "models.zip"), "dataset_type": "uvl"},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["imported"] == ["good.uvl"]
    rejected = {item["file"]: item["reason"] for item in body["rejected"]}
    assert set(rejected) == {"models/broken.uvl", "../escape.uvl"}
    assert rejected["../escape.uvl"] == "Unsafe path inside the archive"
    assert body["ignored"] == ["notes.txt"]
    assert body["message"] == "1 UVL model(s) imported, 2 rejected, 1 other file(s) ignored"
    assert os.listdir(_temp_folder_of(test_client, user_id)) == ["good.uvl"]
    assert not (tmp_path / "escape.uvl").exists()

    deleted = test_client.post("/dataset/file/delete", json={"file": "good.uvl"})
    assert deleted.status_code == 200


def test_zip_import_without_any_valid_model_is_a_client_error(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _signup(test_client)

    response = test_client.post(
        "/dataset/file/import/zip",
        data={"file": (io.BytesIO(_zip_bytes({"broken.uvl": b"nope {"})), "models.zip")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    body = response.get_json()
    assert body["imported"] == []
    assert body["rejected"][0]["file"] == "broken.uvl"


@pytest.mark.parametrize(
    "upload, message",
    [
        ((b"features\n\tRoot\n", "model.uvl"), "Select a .zip file to import"),
        ((b"not really a zip", "fake.zip"), "The file is not a valid ZIP archive"),
    ],
)
def test_zip_import_rejects_files_that_are_not_zip_archives(test_client, monkeypatch, tmp_path, upload, message):
    monkeypatch.chdir(tmp_path)
    _signup(test_client)
    content, filename = upload

    response = test_client.post(
        "/dataset/file/import/zip",
        data={"file": (io.BytesIO(content), filename)},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["message"] == message


class _FakeGitHubResponse:
    def __init__(self, status_code, content=b""):
        self.status_code = status_code
        self._content = content

    def iter_content(self, chunk_size):
        yield self._content

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_github_import_uses_the_mocked_repository_zipball(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    user_id = _signup(test_client)
    zipball = _zip_bytes(
        {
            "owner-repo-123/models/a.uvl": b"features\n\tRoot\n",
            "owner-repo-123/models/README.md": b"readme",
            "owner-repo-123/other/b.uvl": b"features\n\tRoot\n",
        }
    )
    requested = []

    def fake_get(url, **kwargs):
        requested.append(url)
        return _FakeGitHubResponse(200, zipball)

    monkeypatch.setattr(importers.requests, "get", fake_get)

    response = test_client.post(
        "/dataset/file/import/github",
        data={"url": "https://github.com/owner/repo", "branch": "main", "folder": "models"},
    )

    assert response.status_code == 200
    assert requested == ["https://api.github.com/repos/owner/repo/zipball/main"]
    body = response.get_json()
    assert body["imported"] == ["a.uvl"]
    assert body["ignored"] == ["README.md"]
    assert os.listdir(_temp_folder_of(test_client, user_id)) == ["a.uvl"]


def test_github_import_reports_unreachable_or_invalid_repositories(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _signup(test_client)
    monkeypatch.setattr(importers.requests, "get", lambda url, **kwargs: _FakeGitHubResponse(404))

    missing = test_client.post("/dataset/file/import/github", data={"url": "https://github.com/owner/private"})
    foreign = test_client.post("/dataset/file/import/github", data={"url": "https://example.com/owner/repo"})

    assert missing.status_code == 400
    assert "not found" in missing.get_json()["message"]
    assert foreign.status_code == 400
    assert "github.com" in foreign.get_json()["message"]


@pytest.mark.parametrize("endpoint", ["/dataset/file/import/zip", "/dataset/file/import/github"])
def test_model_import_endpoints_redirect_anonymous_visitors_to_login(test_client, endpoint):
    response = test_client.post(endpoint, follow_redirects=False)

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_upload_page_offers_zip_and_github_import(test_client):
    _signup(test_client)

    page = test_client.get("/dataset/upload").get_data(as_text=True)

    assert 'id="import_zip_file"' in page
    assert 'id="import_github_url"' in page
    assert "/dataset/file/import/github" in page


def test_zip_import_validates_musicxml_and_returns_metadata(test_client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    user_id = _signup(test_client)
    valid_score = (
        Path(__file__).resolve().parent.parent.parent
        / "musicxml"
        / "musicxml_examples"
        / "bach_prelude_bwv846.musicxml"
    ).read_bytes()
    archive = _zip_bytes(
        {
            "scores/bach.musicxml": valid_score,
            "scores/broken.musicxml": b"<not-valid-musicxml/>",
            "scores/model.uvl": b"features\n\tRoot\n",
        }
    )

    response = test_client.post(
        "/dataset/file/import/zip",
        data={"file": (io.BytesIO(archive), "scores.zip"), "dataset_type": "musicxml"},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["imported"] == ["bach.musicxml"]
    assert [item["file"] for item in body["rejected"]] == ["scores/broken.musicxml"]
    assert body["ignored"] == ["scores/model.uvl"]
    assert "bach.musicxml" in body["metadata"]
    assert body["metadata"]["bach.musicxml"]["work_title"]
    assert os.listdir(_temp_folder_of(test_client, user_id)) == ["bach.musicxml"]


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
            form_data["file"] = (io.BytesIO(file_obj.read()), filename)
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


def test_published_dataset_view_shows_selection_controls_only_for_authenticated_users_and_persists_across_datasets(
    test_client,
):
    with test_client.application.app_context():
        owner = UserRepository().create(email="view-owner@example.com", password="pass")
        ds1 = _make_dataset(owner.id, title="Published DS 1", doi="10.1234/view-1")
        ds2 = _make_dataset(owner.id, title="Published DS 2", doi="10.1234/view-2")
        file1_id = _attach_file(ds1, name="m1.uvl").id
        file2_id = _attach_file(ds2, name="m2.uvl").id

    anon_page = test_client.get("/doi/10.1234/view-1/").get_data(as_text=True)
    assert "model-selection-checkbox" not in anon_page
    assert "create-curated-dataset-btn" not in anon_page

    user_id = _signup(test_client, email="selector-ui@example.com")
    with test_client.application.app_context():
        draft = _make_dataset(user_id, title="Draft DS", doi=None)
        _attach_file(draft, name="draft.uvl")
        draft_id = draft.id

    draft_page = test_client.get(f"/dataset/unsynchronized/{draft_id}/").get_data(as_text=True)
    assert "model-selection-checkbox" not in draft_page
    assert "create-curated-dataset-btn" not in draft_page

    initial_page = test_client.get("/doi/10.1234/view-1/").get_data(as_text=True)
    assert f'id="select_model_{file1_id}"' in initial_page
    assert "Crear dataset con seleccionados" in initial_page
    assert 'id="create-curated-dataset-btn"' in initial_page
    assert "disabled" in initial_page.split('id="create-curated-dataset-btn"')[1].split(">")[0]

    assert test_client.post(f"/dataset/selection/toggle/{file1_id}").status_code == 200
    assert test_client.post(f"/dataset/selection/toggle/{file2_id}").status_code == 200

    revisited_ds1 = test_client.get("/doi/10.1234/view-1/").get_data(as_text=True)
    checkbox1_tag = revisited_ds1.split(f'id="select_model_{file1_id}"')[1].split(">")[0]
    assert "checked" in checkbox1_tag
    assert ">2<" in revisited_ds1

    revisited_ds2 = test_client.get("/doi/10.1234/view-2/").get_data(as_text=True)
    checkbox2_tag = revisited_ds2.split(f'id="select_model_{file2_id}"')[1].split(">")[0]
    assert "checked" in checkbox2_tag
    assert ">2<" in revisited_ds2


def test_create_from_selection_requires_authentication_and_blocks_empty_selection(test_client):
    anon_get = test_client.get("/dataset/create-from-selection", follow_redirects=False)
    assert anon_get.status_code == 302
    assert "/login" in anon_get.headers["Location"]

    _signup(test_client, email="empty-curator@example.com")

    empty_get = test_client.get("/dataset/create-from-selection")
    empty_html = empty_get.get_data(as_text=True)
    assert empty_get.status_code == 200
    assert "No hay modelos seleccionados" in empty_html
    submit_tag = empty_html.split('id="create-curated-submit"')[1].split(">")[0]
    assert "disabled" in submit_tag

    with test_client.application.app_context():
        before_count = DataSetRepository().count()

    empty_post = test_client.post(
        "/dataset/create-from-selection",
        data={
            "title": "Should not be created",
            "desc": "No models selected",
            "publication_type": "none",
        },
        follow_redirects=False,
    )
    assert empty_post.status_code == 400
    assert "Debes seleccionar al menos un modelo publicado" in empty_post.get_data(as_text=True)

    with test_client.application.app_context():
        assert DataSetRepository().count() == before_count


def test_create_from_selection_allows_removing_model_submits_and_redirects_to_curated_dataset_with_origin_links(
    test_client, monkeypatch, tmp_path
):
    _configure_fakenodo(test_client.application, monkeypatch, tmp_path)
    try:
        with test_client.application.app_context():
            owner1 = UserRepository().create(email="src1@example.com", password="pass")
            owner2 = UserRepository().create(email="src2@example.com", password="pass")
            ds1 = _make_dataset(owner1.id, title="Source Alpha", doi="10.1234/src-alpha")
            ds2 = _make_dataset(owner2.id, title="Source Beta", doi="10.1234/src-beta")
            file1_id = _attach_physical_hubfile(ds1, tmp_path, name="alpha.uvl", content=b"features\n\tAlpha\n").id
            file2_id = _attach_physical_hubfile(ds2, tmp_path, name="beta.uvl", content=b"features\n\tBeta\n").id

        _signup(test_client, email="curator-e2e@example.com")

        assert test_client.post(f"/dataset/selection/toggle/{file1_id}").status_code == 200
        assert test_client.post(f"/dataset/selection/toggle/{file2_id}").status_code == 200

        creation_page = test_client.get("/dataset/create-from-selection")
        creation_html = creation_page.get_data(as_text=True)
        assert creation_page.status_code == 200
        assert "alpha.uvl" in creation_html
        assert "beta.uvl" in creation_html
        assert "Source Alpha" in creation_html
        assert "Source Beta" in creation_html
        assert f'data-hubfile-id="{file1_id}"' in creation_html
        assert f'data-hubfile-id="{file2_id}"' in creation_html

        # Simulate clicking "Retirar" for the first model via the session toggle endpoint.
        removed = test_client.post(f"/dataset/selection/toggle/{file1_id}")
        assert removed.status_code == 200
        assert removed.get_json()["selected"] is False
        assert removed.get_json()["selected_ids"] == [file2_id]

        # Invalid metadata should return 400 and keep the remaining selection intact.
        invalid_post = test_client.post(
            "/dataset/create-from-selection",
            data={"title": "", "desc": "", "publication_type": "none"},
            follow_redirects=False,
        )
        assert invalid_post.status_code == 400
        with test_client.session_transaction() as sess:
            assert sess[SELECTED_MODELS_SESSION_KEY] == [file2_id]

        submit_res = test_client.post(
            "/dataset/create-from-selection",
            data={
                "title": "Curated Selection",
                "desc": "Built from selected models",
                "publication_type": "article",
                "tags": "curated, selection",
                "authors-0-name": "Co Curator",
                "authors-0-affiliation": "US",
            },
            follow_redirects=False,
        )
        assert submit_res.status_code == 302
        location = submit_res.headers["Location"]
        assert "/doi/10.5072/zenodo.1/" in location

        with test_client.session_transaction() as sess:
            assert SELECTED_MODELS_SESSION_KEY not in sess

        # Log out so an anonymous visitor verifies CA3 (origin dataset link & original DOI link).
        test_client.get("/logout", follow_redirects=False)

        curated_view = test_client.get("/doi/10.5072/zenodo.1/")
        curated_html = curated_view.get_data(as_text=True)
        assert curated_view.status_code == 200
        assert "Curated Selection" in curated_html
        assert "beta.uvl" in curated_html
        assert "alpha.uvl" not in curated_html
        assert 'href="/doi/10.1234/src-beta/"' in curated_html
        assert "Source Beta" in curated_html
        assert 'href="https://doi.org/10.1234/src-beta"' in curated_html

        # Origin link on curated page resolves to the original dataset page.
        origin_view = test_client.get("/doi/10.1234/src-beta/")
        assert origin_view.status_code == 200
        origin_html = origin_view.get_data(as_text=True)
        assert "Source Beta" in origin_html
        assert "model-provenance" not in origin_html
    finally:
        fakenodo_service.reset()


def test_create_from_selection_redirects_to_unsynchronized_view_on_partial_publish(test_client, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    with test_client.application.app_context():
        owner = UserRepository().create(email="partial-src@example.com", password="pass")
        ds = _make_dataset(owner.id, title="Source Partial", doi="10.1234/partial-src")
        file_id = _attach_physical_hubfile(ds, tmp_path, name="partial.uvl", content=b"features\n\tP\n").id

    _signup(test_client, email="partial-curator@example.com")
    assert test_client.post(f"/dataset/selection/toggle/{file_id}").status_code == 200

    monkeypatch.setattr(
        DataSetService,
        "_publish_dataset_to_zenodo",
        lambda self, dataset, user: {
            "status": "partial",
            "code": 200,
            "message": "Zenodo unavailable",
            "doi": None,
        },
    )

    response = test_client.post(
        "/dataset/create-from-selection",
        data={"title": "Partial Curated", "desc": "Saved locally", "publication_type": "none"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert "/dataset/unsynchronized/" in response.headers["Location"]


def _spy_zenodo_service(monkeypatch):
    """Wrap ZenodoService publication methods to record calls while delegating to Fakenodo."""
    calls = []
    orig_create = ZenodoService.create_new_deposition
    orig_upload = ZenodoService.upload_file
    orig_publish = ZenodoService.publish_deposition
    orig_get_doi = ZenodoService.get_doi

    def wrapped_create(self, dataset):
        calls.append("create_new_deposition")
        return orig_create(self, dataset)

    def wrapped_upload(self, dataset, deposition_id, feature_model, user=None):
        calls.append(f"upload_file:{feature_model.fm_meta_data.uvl_filename}")
        return orig_upload(self, dataset, deposition_id, feature_model, user=user)

    def wrapped_publish(self, deposition_id):
        calls.append("publish_deposition")
        return orig_publish(self, deposition_id)

    def wrapped_get_doi(self, deposition_id):
        calls.append("get_doi")
        return orig_get_doi(self, deposition_id)

    monkeypatch.setattr(ZenodoService, "create_new_deposition", wrapped_create)
    monkeypatch.setattr(ZenodoService, "upload_file", wrapped_upload)
    monkeypatch.setattr(ZenodoService, "publish_deposition", wrapped_publish)
    monkeypatch.setattr(ZenodoService, "get_doi", wrapped_get_doi)
    return calls


def test_model_selection_full_session_lifecycle_across_published_datasets(test_client):
    with test_client.application.app_context():
        owner = UserRepository().create(email="lifecycle@example.com", password="pass")
        ds1 = _make_dataset(owner.id, title="Published 1", doi="10.1234/life-1")
        ds2 = _make_dataset(owner.id, title="Published 2", doi="10.1234/life-2")
        ds3 = _make_dataset(owner.id, title="Published 3", doi="10.1234/life-3")
        draft_none = _make_dataset(owner.id, title="Draft None", doi=None)
        draft_blank = _make_dataset(owner.id, title="Draft Blank", doi="   ")

        f1 = _attach_file(ds1, name="m1.uvl").id
        f2 = _attach_file(ds2, name="m2.uvl").id
        f3 = _attach_file(ds3, name="m3.uvl").id
        u1 = _attach_file(draft_none, name="u1.uvl").id
        u2 = _attach_file(draft_blank, name="u2.uvl").id

    res = test_client.post(f"/dataset/selection/toggle/{f1}")
    assert res.status_code == 200
    assert res.get_json() == {
        "status": "ok",
        "hubfile_id": f1,
        "selected": True,
        "selected_ids": [f1],
        "count": 1,
    }

    res = test_client.post(f"/dataset/selection/toggle/{f2}")
    assert res.status_code == 200
    assert res.get_json() == {
        "status": "ok",
        "hubfile_id": f2,
        "selected": True,
        "selected_ids": [f1, f2],
        "count": 2,
    }

    res = test_client.post(f"/dataset/selection/toggle/{f1}")
    assert res.status_code == 200
    assert res.get_json() == {
        "status": "ok",
        "hubfile_id": f1,
        "selected": False,
        "selected_ids": [f2],
        "count": 1,
    }

    res = test_client.post(f"/dataset/selection/toggle/{f1}")
    assert res.status_code == 200
    assert res.get_json() == {
        "status": "ok",
        "hubfile_id": f1,
        "selected": True,
        "selected_ids": [f2, f1],
        "count": 2,
    }

    with test_client.session_transaction() as sess:
        sess[SELECTED_MODELS_SESSION_KEY] = [f2, f1, f2, str(f1)]

    res = test_client.post(f"/dataset/selection/toggle/{f3}")
    assert res.status_code == 200
    assert res.get_json() == {
        "status": "ok",
        "hubfile_id": f3,
        "selected": True,
        "selected_ids": [f2, f1, f3],
        "count": 3,
    }

    for unpub_id in (u1, u2):
        rejected = test_client.post(f"/dataset/selection/toggle/{unpub_id}")
        assert rejected.status_code == 400
        payload = rejected.get_json()
        assert payload["status"] == "error"
        assert payload["selected"] is False
        assert payload["selected_ids"] == [f2, f1, f3]
        assert payload["count"] == 3

    with test_client.session_transaction() as sess:
        assert sess[SELECTED_MODELS_SESSION_KEY] == [f2, f1, f3]

    cleared = test_client.post("/dataset/selection/clear")
    assert cleared.status_code == 200
    assert cleared.get_json() == {"status": "ok", "selected_ids": [], "count": 0}
    with test_client.session_transaction() as sess:
        assert SELECTED_MODELS_SESSION_KEY not in sess


def test_create_curated_dataset_from_two_published_datasets_copies_files_calls_fakenodo_and_renders_provenance(
    test_client, monkeypatch, tmp_path
):
    _configure_fakenodo(test_client.application, monkeypatch, tmp_path)
    zenodo_calls = _spy_zenodo_service(monkeypatch)
    alpha_bytes = b"features\n\tAlpha\n"
    beta_bytes = b"features\n\tBeta\n"

    try:
        with test_client.application.app_context():
            owner1 = UserRepository().create(email="origin1@example.com", password="pass")
            owner2 = UserRepository().create(email="origin2@example.com", password="pass")
            ds1 = _make_dataset(owner1.id, title="Source Dataset One", doi="10.1234/origin-one")
            ds2 = _make_dataset(owner2.id, title="Source Dataset Two", doi="10.1234/origin-two")
            ds1_id = ds1.id
            ds2_id = ds2.id
            owner1_id = owner1.id
            file1_id = _attach_physical_hubfile(ds1, tmp_path, name="alpha.uvl", content=alpha_bytes).id
            file2_id = _attach_physical_hubfile(ds2, tmp_path, name="beta.uvl", content=beta_bytes).id

        curator_id = _signup(test_client, email="curator-multi@example.com")

        assert test_client.post(f"/dataset/selection/toggle/{file1_id}").status_code == 200
        assert test_client.post(f"/dataset/selection/toggle/{file2_id}").status_code == 200

        submit_res = test_client.post(
            "/dataset/create-from-selection",
            data={
                "title": "Curated Two Sources",
                "desc": "Combined from two published datasets",
                "publication_type": "article",
                "tags": "curated, provenance",
                "authors-0-name": "Co Curator",
                "authors-0-affiliation": "US",
            },
            follow_redirects=False,
        )
        assert submit_res.status_code == 302
        assert "/doi/10.5072/zenodo.1/" in submit_res.headers["Location"]

        with test_client.session_transaction() as sess:
            assert SELECTED_MODELS_SESSION_KEY not in sess

        with test_client.application.app_context():
            curated_meta = DSMetaDataRepository().filter_by_doi("10.5072/zenodo.1")
            assert curated_meta is not None
            curated = curated_meta.data_set
            assert curated is not None
            assert curated.user_id == curator_id
            assert curated.ds_meta_data.title == "Curated Two Sources"
            assert curated.ds_meta_data.deposition_id == 1

            curated_files = curated.files()
            assert len(curated_files) == 2
            by_name = {f.name: f for f in curated_files}
            assert set(by_name) == {"alpha.uvl", "beta.uvl"}

            alpha_copy = by_name["alpha.uvl"]
            beta_copy = by_name["beta.uvl"]
            alpha_copy_id = alpha_copy.id
            beta_copy_id = beta_copy.id

            expected_dir = tmp_path / "uploads" / f"user_{curator_id}" / f"dataset_{curated.id}"
            hubfile_service = HubfileService()
            alpha_path = Path(hubfile_service.get_path_by_hubfile(alpha_copy))
            beta_path = Path(hubfile_service.get_path_by_hubfile(beta_copy))
            assert alpha_path == expected_dir / "alpha.uvl"
            assert beta_path == expected_dir / "beta.uvl"
            assert alpha_path.read_bytes() == alpha_bytes
            assert beta_path.read_bytes() == beta_bytes
            assert alpha_copy.size == len(alpha_bytes)
            assert beta_copy.size == len(beta_bytes)
            assert alpha_copy.checksum == hashlib.md5(alpha_bytes).hexdigest()
            assert beta_copy.checksum == hashlib.md5(beta_bytes).hexdigest()

            # Mutating an original file must not affect the curated copy on disk.
            src_alpha_path = tmp_path / "uploads" / f"user_{owner1_id}" / f"dataset_{ds1_id}" / "alpha.uvl"
            src_alpha_path.write_bytes(b"mutated")
            assert alpha_path.read_bytes() == alpha_bytes

            assert alpha_copy.source_dataset_id == ds1_id
            assert alpha_copy.source_doi == "10.1234/origin-one"
            assert alpha_copy.source_dataset.id == ds1_id
            assert alpha_copy.get_source_dataset_doi() == "10.1234/origin-one"
            assert alpha_copy.get_source_doi_url() == "https://doi.org/10.1234/origin-one"

            assert beta_copy.source_dataset_id == ds2_id
            assert beta_copy.source_doi == "10.1234/origin-two"
            assert beta_copy.source_dataset.id == ds2_id
            assert beta_copy.get_source_dataset_doi() == "10.1234/origin-two"
            assert beta_copy.get_source_doi_url() == "https://doi.org/10.1234/origin-two"

        assert zenodo_calls == [
            "create_new_deposition",
            "upload_file:alpha.uvl",
            "upload_file:beta.uvl",
            "publish_deposition",
            "get_doi",
        ]
        depositions = fakenodo_service.list_depositions()
        assert len(depositions) == 1
        assert depositions[0]["submitted"] is True
        assert depositions[0]["doi"] == "10.5072/zenodo.1"
        assert [entry["filename"] for entry in depositions[0]["files"]] == ["alpha.uvl", "beta.uvl"]

        curated_page = test_client.get("/doi/10.5072/zenodo.1/")
        curated_html = curated_page.get_data(as_text=True)
        assert curated_page.status_code == 200
        assert "Curated Two Sources" in curated_html
        assert "alpha.uvl" in curated_html
        assert "beta.uvl" in curated_html
        assert f'data-file-id="{alpha_copy_id}"' in curated_html
        assert f'data-file-id="{beta_copy_id}"' in curated_html
        assert 'href="/doi/10.1234/origin-one/"' in curated_html
        assert "Source Dataset One" in curated_html
        assert 'href="https://doi.org/10.1234/origin-one"' in curated_html
        assert "10.1234/origin-one" in curated_html
        assert 'href="/doi/10.1234/origin-two/"' in curated_html
        assert "Source Dataset Two" in curated_html
        assert 'href="https://doi.org/10.1234/origin-two"' in curated_html
        assert "10.1234/origin-two" in curated_html

        origin1_page = test_client.get("/doi/10.1234/origin-one/")
        assert origin1_page.status_code == 200
        origin1_html = origin1_page.get_data(as_text=True)
        assert "Source Dataset One" in origin1_html
        assert "model-provenance" not in origin1_html

        origin2_page = test_client.get("/doi/10.1234/origin-two/")
        assert origin2_page.status_code == 200
        origin2_html = origin2_page.get_data(as_text=True)
        assert "Source Dataset Two" in origin2_html
        assert "model-provenance" not in origin2_html
    finally:
        fakenodo_service.reset()


def test_create_curated_dataset_with_colliding_filenames_preserves_both_files_and_provenance_in_html(
    test_client, monkeypatch, tmp_path
):
    _configure_fakenodo(test_client.application, monkeypatch, tmp_path)
    content_a = b"features\n\tVersionA\n"
    content_b = b"features\n\tVersionB\n"

    try:
        with test_client.application.app_context():
            owner1 = UserRepository().create(email="dup1@example.com", password="pass")
            owner2 = UserRepository().create(email="dup2@example.com", password="pass")
            ds1 = _make_dataset(owner1.id, title="Dup Source One", doi="10.1234/dup-one")
            ds2 = _make_dataset(owner2.id, title="Dup Source Two", doi="10.1234/dup-two")
            ds1_id = ds1.id
            ds2_id = ds2.id
            file1_id = _attach_physical_hubfile(ds1, tmp_path, name="shared.uvl", content=content_a).id
            file2_id = _attach_physical_hubfile(ds2, tmp_path, name="shared.uvl", content=content_b).id

        _signup(test_client, email="dup-curator@example.com")
        assert test_client.post(f"/dataset/selection/toggle/{file1_id}").status_code == 200
        assert test_client.post(f"/dataset/selection/toggle/{file2_id}").status_code == 200

        submit_res = test_client.post(
            "/dataset/create-from-selection",
            data={"title": "Curated Collision", "desc": "Handles colliding names", "publication_type": "none"},
            follow_redirects=False,
        )
        assert submit_res.status_code == 302
        assert "/doi/10.5072/zenodo.1/" in submit_res.headers["Location"]

        with test_client.application.app_context():
            curated = DSMetaDataRepository().filter_by_doi("10.5072/zenodo.1").data_set
            by_name = {f.name: f for f in curated.files()}
            assert set(by_name) == {"shared.uvl", "shared (1).uvl"}

            hubfile_service = HubfileService()
            assert Path(hubfile_service.get_path_by_hubfile(by_name["shared.uvl"])).read_bytes() == content_a
            assert Path(hubfile_service.get_path_by_hubfile(by_name["shared (1).uvl"])).read_bytes() == content_b
            assert by_name["shared.uvl"].source_dataset_id == ds1_id
            assert by_name["shared.uvl"].source_doi == "10.1234/dup-one"
            assert by_name["shared (1).uvl"].source_dataset_id == ds2_id
            assert by_name["shared (1).uvl"].source_doi == "10.1234/dup-two"

        depositions = fakenodo_service.list_depositions()
        assert [entry["filename"] for entry in depositions[0]["files"]] == ["shared.uvl", "shared (1).uvl"]

        html = test_client.get("/doi/10.5072/zenodo.1/").get_data(as_text=True)
        assert "shared.uvl" in html
        assert "shared (1).uvl" in html
        assert 'href="/doi/10.1234/dup-one/"' in html
        assert "Dup Source One" in html
        assert 'href="https://doi.org/10.1234/dup-one"' in html
        assert 'href="/doi/10.1234/dup-two/"' in html
        assert "Dup Source Two" in html
        assert 'href="https://doi.org/10.1234/dup-two"' in html
    finally:
        fakenodo_service.reset()


def test_curated_dataset_detail_page_renders_provenance_even_if_source_dataset_is_deleted(
    test_client, monkeypatch, tmp_path
):
    _configure_fakenodo(test_client.application, monkeypatch, tmp_path)

    try:
        with test_client.application.app_context():
            owner = UserRepository().create(email="ephemeral-owner@example.com", password="pass")
            ds = _make_dataset(owner.id, title="Ephemeral Source", doi="10.1234/ephemeral-src")
            ds_id = ds.id
            file_id = _attach_physical_hubfile(ds, tmp_path, name="ephemeral.uvl", content=b"features\n\tE\n").id

        _signup(test_client, email="ephemeral-curator@example.com")
        assert test_client.post(f"/dataset/selection/toggle/{file_id}").status_code == 200

        submit_res = test_client.post(
            "/dataset/create-from-selection",
            data={"title": "Curated Surviving DOI", "desc": "Survives source deletion", "publication_type": "none"},
            follow_redirects=False,
        )
        assert submit_res.status_code == 302
        assert "/doi/10.5072/zenodo.1/" in submit_res.headers["Location"]

        with test_client.application.app_context():
            source_dataset = DataSetRepository().get_by_id(ds_id)
            db.session.delete(source_dataset)
            db.session.commit()

            curated = DSMetaDataRepository().filter_by_doi("10.5072/zenodo.1").data_set
            curated_file = curated.files()[0]
            assert curated_file.source_dataset_id is None
            assert curated_file.source_doi == "10.1234/ephemeral-src"
            assert curated_file.get_source_dataset_doi() == "10.1234/ephemeral-src"
            assert curated_file.get_source_doi_url() == "https://doi.org/10.1234/ephemeral-src"

        page = test_client.get("/doi/10.5072/zenodo.1/")
        html = page.get_data(as_text=True)
        assert page.status_code == 200
        assert "model-provenance" in html
        assert 'href="/doi/10.1234/ephemeral-src/"' in html
        assert 'href="https://doi.org/10.1234/ephemeral-src"' in html
        assert "10.1234/ephemeral-src" in html
    finally:
        fakenodo_service.reset()


def test_negative_cases_reject_empty_selection_and_unpublished_models_without_side_effects(
    test_client, monkeypatch, tmp_path
):
    _configure_fakenodo(test_client.application, monkeypatch, tmp_path)
    zenodo_calls = _spy_zenodo_service(monkeypatch)

    try:
        with test_client.application.app_context():
            owner = UserRepository().create(email="neg-owner@example.com", password="pass")
            published = _make_dataset(owner.id, title="Published", doi="10.1234/neg-pub")
            draft_none = _make_dataset(owner.id, title="Draft None", doi=None)
            draft_blank = _make_dataset(owner.id, title="Draft Blank", doi="   ")
            pub_file_id = _attach_physical_hubfile(published, tmp_path, name="pub.uvl", content=b"features\n\tPub\n").id
            draft_none_file_id = _attach_physical_hubfile(
                draft_none, tmp_path, name="draft1.uvl", content=b"features\n\tD1\n"
            ).id
            draft_blank_file_id = _attach_physical_hubfile(
                draft_blank, tmp_path, name="draft2.uvl", content=b"features\n\tD2\n"
            ).id
            datasets_before = DataSetRepository().count()

        curator_id = _signup(test_client, email="neg-curator@example.com")

        # 1. Adding unpublished models via session toggle is rejected.
        for unpub_id in (draft_none_file_id, draft_blank_file_id):
            res = test_client.post(f"/dataset/selection/toggle/{unpub_id}")
            assert res.status_code == 400
            payload = res.get_json()
            assert payload["status"] == "error"
            assert payload["selected"] is False
            assert payload["count"] == 0

        with test_client.session_transaction() as sess:
            assert SELECTED_MODELS_SESSION_KEY not in sess

        # 2. Submitting creation form with empty selection is rejected.
        empty_res = test_client.post(
            "/dataset/create-from-selection",
            data={"title": "Empty Curated", "desc": "Should fail", "publication_type": "none"},
            follow_redirects=False,
        )
        assert empty_res.status_code == 400
        assert "Debes seleccionar al menos un modelo publicado" in empty_res.get_data(as_text=True)

        # 3. Submitting with only an unpublished model in session is rejected.
        with test_client.session_transaction() as sess:
            sess[SELECTED_MODELS_SESSION_KEY] = [draft_none_file_id]

        only_unpub_res = test_client.post(
            "/dataset/create-from-selection",
            data={"title": "Draft Only Curated", "desc": "Should fail", "publication_type": "none"},
            follow_redirects=False,
        )
        assert only_unpub_res.status_code == 400
        assert "Debes seleccionar al menos un modelo publicado" in only_unpub_res.get_data(as_text=True)

        # 4. Submitting with a mixed [published, unpublished] tampered session is rejected cleanly.
        with test_client.session_transaction() as sess:
            sess[SELECTED_MODELS_SESSION_KEY] = [pub_file_id, draft_none_file_id]

        mixed_res = test_client.post(
            "/dataset/create-from-selection",
            data={"title": "Mixed Curated", "desc": "Should fail", "publication_type": "none"},
            follow_redirects=False,
        )
        assert mixed_res.status_code == 400
        assert "All selected models must belong to published datasets" in mixed_res.get_data(as_text=True)
        with test_client.session_transaction() as sess:
            assert sess[SELECTED_MODELS_SESSION_KEY] == [pub_file_id, draft_none_file_id]

        with test_client.application.app_context():
            assert DataSetRepository().count() == datasets_before

        assert not (tmp_path / "uploads" / f"user_{curator_id}").exists()
        assert zenodo_calls == []
        assert fakenodo_service.list_depositions() == []
    finally:
        fakenodo_service.reset()
