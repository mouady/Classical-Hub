"""HTTP integration tests for dataset via the Flask test client.

Covers the HTML routes (list / DOI landing page / unsynchronized view / temp
file endpoints) as well as the ``/api/v1/datasets`` REST resource.
"""

import io
from datetime import datetime, timezone
from threading import Thread
from urllib.parse import urlsplit

import pytest
from flask import template_rendered
from werkzeug.serving import make_server

from app.features.auth.repositories import UserRepository
from app.features.dataset.models import PublicationType
from app.features.dataset.repositories import DataSetRepository, DOIMappingRepository, DSMetaDataRepository
from app.features.dataset.services import SELECTED_MODELS_SESSION_KEY
from app.features.fakenodo.services import fakenodo_service
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.repositories import HubfileRepository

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
