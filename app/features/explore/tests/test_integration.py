"""HTTP integration tests for explore via the Flask test client."""

from datetime import datetime

import pytest

from app import db
from app.features.auth.models import User
from app.features.dataset.models import Author, DataSet, DSMetaData, DSMetrics, PublicationType
from app.features.featuremodel.models import FeatureModel, FMMetaData

pytestmark = pytest.mark.integration


def _owner():
    user = User.query.filter_by(email="owner@example.com").first()
    if user is None:
        user = User(email="owner@example.com")
        user.set_password("ownerpass")
        db.session.add(user)
        db.session.flush()
    return user


def _make_dataset(
    title, description, author_name, tags, created_at, publication_type, affiliation="Some University", features=None
):
    ds_meta_data = DSMetaData(
        title=title,
        description=description,
        publication_type=publication_type,
        dataset_doi="10.1234/default",
        tags=tags,
        ds_metrics=DSMetrics(number_of_features=str(features)) if features is not None else None,
    )
    db.session.add(ds_meta_data)
    db.session.flush()
    db.session.add(Author(name=author_name, affiliation=affiliation, ds_meta_data_id=ds_meta_data.id))
    dataset = DataSet(user_id=_owner().id, ds_meta_data_id=ds_meta_data.id, created_at=created_at)
    fm_meta_data = FMMetaData(
        uvl_filename=f"{title.lower().replace(' ', '_')}.uvl",
        title=title,
        description=description,
        publication_type=publication_type,
        tags=tags,
    )
    db.session.add_all([dataset, fm_meta_data])
    db.session.flush()
    db.session.add(FeatureModel(data_set_id=dataset.id, fm_meta_data_id=fm_meta_data.id))
    db.session.commit()
    return dataset


def _seed_corpus(test_app):
    with test_app.app_context():
        _make_dataset(
            "Smart Home",
            "home automation product line",
            "Alice Doe",
            "iot,home",
            datetime(2024, 1, 1),
            PublicationType.JOURNAL_ARTICLE,
            affiliation="University of Seville",
            features=10,
        )
        _make_dataset(
            "Car Configurator",
            "vehicle variability",
            "Bob Roe",
            "automotive",
            datetime(2024, 2, 1),
            PublicationType.BOOK,
            features=120,
        )
        _make_dataset(
            "Home Banking",
            "finance product line",
            "Carol Poe",
            "finance",
            datetime(2024, 3, 1),
            PublicationType.JOURNAL_ARTICLE,
            affiliation="University of Seville",
        )


def test_explore_page_renders_the_search_form(test_client):
    response = test_client.get("/explore")
    assert response.status_code == 200
    assert b"<b>Explore</b>" in response.data
    assert b'name="query"' in response.data
    assert b'name="publication_type"' in response.data
    for field in (
        "author",
        "tags",
        "date_from",
        "date_to",
        "min_models",
        "max_models",
        "min_features",
        "max_features",
    ):
        assert f'name="{field}"'.encode() in response.data


def test_search_returns_only_the_matching_datasets(test_app, test_client):
    _seed_corpus(test_app)
    response = test_client.post("/explore", json={"query": "alice"})
    assert response.status_code == 200
    payload = response.get_json()
    assert [dataset["title"] for dataset in payload] == ["Smart Home"]
    assert [author["name"] for author in payload[0]["authors"]] == ["Alice Doe"]
    assert payload[0]["tags"] == ["iot", "home"]


def test_search_with_an_empty_payload_returns_every_dataset_newest_first(test_app, test_client):
    _seed_corpus(test_app)
    response = test_client.post("/explore", json={})
    assert response.status_code == 200
    assert [dataset["title"] for dataset in response.get_json()] == [
        "Home Banking",
        "Car Configurator",
        "Smart Home",
    ]


def test_search_honours_sorting_and_publication_type(test_app, test_client):
    _seed_corpus(test_app)

    oldest = test_client.post("/explore", json={"query": "home", "sorting": "oldest"})
    assert [dataset["title"] for dataset in oldest.get_json()] == ["Smart Home", "Home Banking"]

    books = test_client.post("/explore", json={"query": "", "publication_type": "book"})
    assert [dataset["title"] for dataset in books.get_json()] == ["Car Configurator"]


def test_search_returns_an_empty_list_when_nothing_matches(test_app, test_client):
    _seed_corpus(test_app)
    response = test_client.post("/explore", json={"query": "nothingmatchesthis"})
    assert response.status_code == 200
    assert response.get_json() == []


def test_search_without_a_json_body_behaves_like_an_unfiltered_search(test_app, test_client):
    _seed_corpus(test_app)
    response = test_client.post("/explore")
    assert response.status_code == 200
    assert [dataset["title"] for dataset in response.get_json()] == [
        "Home Banking",
        "Car Configurator",
        "Smart Home",
    ]


def _search(test_client, **criteria):
    response = test_client.post("/explore", json=criteria)
    assert response.status_code == 200
    return [dataset["title"] for dataset in response.get_json()]


def test_search_filters_by_author(test_app, test_client):
    _seed_corpus(test_app)
    assert _search(test_client, author="Bob") == ["Car Configurator"]
    assert _search(test_client, author="seville") == ["Home Banking", "Smart Home"]


def test_search_filters_by_date_range(test_app, test_client):
    _seed_corpus(test_app)
    assert _search(test_client, date_from="2024-01-15", date_to="2024-02-15") == ["Car Configurator"]


def test_search_filters_by_several_tags(test_app, test_client):
    _seed_corpus(test_app)
    assert _search(test_client, tags=["iot", "automotive"]) == ["Car Configurator", "Smart Home"]


def test_search_filters_by_number_of_models_and_features(test_app, test_client):
    _seed_corpus(test_app)
    assert _search(test_client, min_models="1", max_models="1", min_features="100") == ["Car Configurator"]
    assert _search(test_client, min_models="2") == []


def test_search_combines_every_filter(test_app, test_client):
    _seed_corpus(test_app)
    criteria = {
        "query": "home",
        "publication_type": "article",
        "sorting": "oldest",
        "author": "Seville",
        "tags": ["iot", "finance"],
        "date_from": "2024-01-01",
        "date_to": "2024-03-01",
        "min_models": "1",
        "max_features": "50",
    }
    assert _search(test_client, **criteria) == ["Smart Home"]
    assert _search(test_client, **{**criteria, "max_features": ""}) == ["Smart Home", "Home Banking"]


def test_search_ignores_invalid_filter_values(test_app, test_client):
    _seed_corpus(test_app)
    assert _search(
        test_client,
        query=None,
        publication_type=None,
        dataset_type=123,
        sorting=None,
        author=None,
        tags=7,
        date_from="not-a-date",
        date_to=20240101,
        min_models="-3",
        max_models="x",
        min_features=[1],
        max_features=True,
    ) == ["Home Banking", "Car Configurator", "Smart Home"]
