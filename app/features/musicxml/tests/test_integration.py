"""Integration tests for MusicXML upload, preview, explore, and idempotent seeders."""

import io
import os
from pathlib import Path

import pytest

from app.features.auth.models import User
from app.features.auth.seeders import AuthSeeder
from app.features.dataset.dataset_types import dataset_types
from app.features.dataset.models import DataSet
from app.features.dataset.seeders import DataSetSeeder
from app.features.musicxml.models import MusicXMLScore
from app.features.musicxml.seeders import MusicXMLSeeder

pytestmark = pytest.mark.integration

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "musicxml_examples"


def _login_user(test_client, email="musician@example.com", password="secret"):
    test_client.post(
        "/signup/",
        data={"name": "Clara", "surname": "Schumann", "email": email, "password": password},
        follow_redirects=True,
    )


def test_musicxml_dataset_type_is_registered_with_uvl(test_app):
    names = {dtype.name for dtype in dataset_types()}
    assert {"uvl", "musicxml"}.issubset(names)


def test_upload_page_supports_musicxml_type_selector(test_client):
    _login_user(test_client)
    redirect_res = test_client.get("/musicxml/upload", follow_redirects=False)
    assert redirect_res.status_code == 302
    assert "/dataset/upload?type=musicxml" in redirect_res.headers["Location"]

    page = test_client.get("/dataset/upload?type=musicxml")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "MusicXML scores" in html
    assert ".musicxml" in html


def test_temp_file_upload_validates_musicxml_and_returns_metadata(test_client, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    _login_user(test_client)

    valid_bytes = (EXAMPLES_DIR / "bach_prelude_bwv846.musicxml").read_bytes()
    res = test_client.post(
        "/dataset/file/upload",
        data={
            "dataset_type": "musicxml",
            "file": (io.BytesIO(valid_bytes), "bach_prelude_bwv846.musicxml"),
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["filename"] == "bach_prelude_bwv846.musicxml"
    assert body["metadata"]["composer"] == "Johann Sebastian Bach"
    assert body["metadata"]["key_signature"] == "C major"
    assert body["metadata"]["time_signature"] == "4/4"

    bad_res = test_client.post(
        "/dataset/file/upload",
        data={
            "dataset_type": "musicxml",
            "file": (io.BytesIO(b"<score-partwise><invalid/></score-partwise>"), "bad.musicxml"),
        },
        content_type="multipart/form-data",
    )
    assert bad_res.status_code == 400
    assert bad_res.get_json()["errors"]


def test_end_to_end_musicxml_dataset_upload_view_download_and_explore(test_app, test_client, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    _login_user(test_client)

    class _FakeZenodo:
        def create_new_deposition(self, dataset):  # noqa: ARG002
            return {"id": 701, "conceptrecid": "701"}

        def upload_filename(self, dataset, deposition_id, filename, user=None):  # noqa: ARG002
            return {"filename": filename}

        def publish_deposition(self, deposition_id):  # noqa: ARG002
            return {"id": deposition_id}

        def get_doi(self, deposition_id):
            return f"10.5072/zenodo.{deposition_id}"

    monkeypatch.setattr("app.features.zenodo.services.ZenodoService", _FakeZenodo)

    valid_bytes = (EXAMPLES_DIR / "beethoven_ode_to_joy_op125.musicxml").read_bytes()
    up = test_client.post(
        "/dataset/file/upload",
        data={
            "dataset_type": "musicxml",
            "file": (io.BytesIO(valid_bytes), "beethoven_ode_to_joy_op125.musicxml"),
        },
        content_type="multipart/form-data",
    )
    assert up.status_code == 200

    create = test_client.post(
        "/dataset/upload",
        data={
            "dataset_type": "musicxml",
            "title": "Beethoven Symphony 9 Theme",
            "desc": "MusicXML score for Ode to Joy",
            "publication_type": "other",
            "tags": "classical,beethoven",
            "musicxml_files-0-filename": "beethoven_ode_to_joy_op125.musicxml",
        },
    )
    assert create.status_code == 200

    with test_app.app_context():
        dataset = DataSet.query.filter_by(dataset_type="musicxml").first()
        assert dataset is not None
        assert len(dataset.musicxml_scores) == 1
        score = dataset.musicxml_scores[0]
        score_id = score.id
        dataset_id = dataset.id
        doi = dataset.ds_meta_data.dataset_doi

    view_page = test_client.get(f"/doi/{doi}/")
    assert view_page.status_code == 200
    html = view_page.get_data(as_text=True)
    assert "MusicXML scores" in html
    assert "osmd-container" in html
    assert "Ludwig van Beethoven" in html
    assert "D major" in html

    raw_res = test_client.get(f"/musicxml/score/{score_id}/raw")
    assert raw_res.status_code == 200
    assert b"<score-partwise" in raw_res.data

    view_json = test_client.get(f"/musicxml/score/{score_id}/view")
    assert view_json.status_code == 200
    assert view_json.get_json()["success"] is True

    check_res = test_client.get(f"/musicxml/score/{score_id}/check")
    assert check_res.status_code == 200

    dl_score = test_client.get(f"/musicxml/score/{score_id}/download")
    assert dl_score.status_code == 200
    assert b"<score-partwise" in dl_score.data

    dl_zip = test_client.get(f"/dataset/download/{dataset_id}")
    assert dl_zip.status_code == 200

    explore_music = test_client.post("/explore", json={"query": "beethoven", "dataset_type": "musicxml"})
    assert explore_music.status_code == 200
    assert [d["title"] for d in explore_music.get_json()] == ["Beethoven Symphony 9 Theme"]

    explore_uvl = test_client.post("/explore", json={"query": "beethoven", "dataset_type": "uvl"})
    assert explore_uvl.status_code == 200
    assert explore_uvl.get_json() == []


def test_seeders_are_idempotent_and_restore_missing_files_on_disk(test_app, clean_database, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))

    with test_app.app_context():
        AuthSeeder().run()
        MusicXMLSeeder().run()
        DataSetSeeder().run()

        user_count = User.query.count()
        dataset_count = DataSet.query.count()
        score_count = MusicXMLScore.query.count()
        assert user_count == 3
        assert score_count == 6
        assert dataset_count == 7

        first_score = MusicXMLScore.query.first()
        score_path = first_score.get_path()
        assert os.path.isfile(score_path)
        os.remove(score_path)
        assert not os.path.isfile(score_path)

        # Re-running all seeders must not duplicate DB rows and must restore the missing file.
        AuthSeeder().run()
        MusicXMLSeeder().run()
        DataSetSeeder().run()

        assert User.query.count() == user_count
        assert DataSet.query.count() == dataset_count
        assert MusicXMLScore.query.count() == score_count
        assert os.path.isfile(score_path)
