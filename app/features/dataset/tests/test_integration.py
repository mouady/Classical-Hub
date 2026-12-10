"""HTTP integration tests for dataset via the Flask test client.

Covers the HTML routes (list / DOI landing page / unsynchronized view / temp
file endpoints) as well as the ``/api/v1/datasets`` REST resource.
"""

import io
import os
from datetime import datetime, timezone
from urllib.parse import urlsplit

import pytest
from flask import template_rendered

from app.features.auth.repositories import UserRepository
from app.features.dataset.models import PublicationType
from app.features.dataset.repositories import DataSetRepository, DOIMappingRepository, DSMetaDataRepository
from app.features.dataset.services import SELECTED_MODELS_SESSION_KEY, DataSetService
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
