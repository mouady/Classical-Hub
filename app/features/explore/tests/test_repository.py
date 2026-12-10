"""Repository-level tests for explore — the dataset search query against the DB."""

from datetime import date, datetime

import pytest

from app import db
from app.features.auth.models import User
from app.features.dataset.models import Author, DataSet, DSMetaData, DSMetrics, PublicationType
from app.features.explore.repositories import ExploreRepository
from app.features.featuremodel.models import FeatureModel, FMMetaData
from app.features.musicxml.models import MusicXMLScore

pytestmark = pytest.mark.repository


def _owner():
    user = User.query.filter_by(email="owner@example.com").first()
    if user is None:
        user = User(email="owner@example.com")
        user.set_password("ownerpass")
        db.session.add(user)
        db.session.flush()
    return user


def _make_dataset(
    title,
    description="a description",
    author_name="Anonymous Author",
    tags="",
    created_at=None,
    publication_type=PublicationType.JOURNAL_ARTICLE,
    dataset_doi="10.1234/default",
    with_feature_model=True,
    affiliation="Some University",
    orcid=None,
    feature_model_count=1,
    number_of_features=None,
):
    ds_metrics = None
    if number_of_features is not None:
        ds_metrics = DSMetrics(number_of_models=str(feature_model_count), number_of_features=str(number_of_features))
    ds_meta_data = DSMetaData(
        title=title,
        description=description,
        publication_type=publication_type,
        dataset_doi=dataset_doi,
        tags=tags,
        ds_metrics=ds_metrics,
    )
    db.session.add(ds_meta_data)
    db.session.flush()
    db.session.add(Author(name=author_name, affiliation=affiliation, orcid=orcid, ds_meta_data_id=ds_meta_data.id))
    dataset = DataSet(
        user_id=_owner().id,
        ds_meta_data_id=ds_meta_data.id,
        created_at=created_at or datetime(2024, 1, 1),
    )
    db.session.add(dataset)
    db.session.flush()
    for index in range(feature_model_count if with_feature_model else 0):
        fm_meta_data = FMMetaData(
            uvl_filename=f"{title.lower().replace(' ', '_')}_{index}.uvl",
            title=title,
            description=description,
            publication_type=publication_type,
            tags=tags,
        )
        db.session.add(fm_meta_data)
        db.session.flush()
        db.session.add(FeatureModel(data_set_id=dataset.id, fm_meta_data_id=fm_meta_data.id))
    db.session.commit()
    return dataset


def _seed_corpus():
    """Three searchable datasets plus two the query is expected to drop."""
    _make_dataset(
        title="Smart Home",
        description="home automation product line",
        author_name="Alice Doe",
        tags="iot,home",
        created_at=datetime(2024, 1, 1),
        publication_type=PublicationType.JOURNAL_ARTICLE,
    )
    _make_dataset(
        title="Car Configurator",
        description="vehicle variability",
        author_name="Bob Roe",
        tags="automotive",
        created_at=datetime(2024, 2, 1),
        publication_type=PublicationType.BOOK,
    )
    _make_dataset(
        title="Home Banking",
        description="finance product line",
        author_name="Carol Poe",
        tags="finance",
        created_at=datetime(2024, 3, 1),
        publication_type=PublicationType.JOURNAL_ARTICLE,
    )
    # Never returned: the query requires a non-null dataset_doi.
    _make_dataset(title="Draft Home", dataset_doi=None, created_at=datetime(2024, 4, 1))
    # Never returned: the query inner-joins feature models.
    _make_dataset(title="Modelless Home", with_feature_model=False, created_at=datetime(2024, 5, 1))


def _titles(datasets):
    return [dataset.ds_meta_data.title for dataset in datasets]


def test_blank_query_returns_every_eligible_dataset_newest_first(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        results = ExploreRepository().filter("")
        assert _titles(results) == ["Home Banking", "Car Configurator", "Smart Home"]


def test_whitespace_only_query_behaves_like_a_blank_query(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        assert _titles(ExploreRepository().filter("   ")) == ["Home Banking", "Car Configurator", "Smart Home"]


def test_query_narrows_results_to_matching_datasets(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("banking")) == ["Home Banking"]
        assert _titles(repository.filter("home")) == ["Home Banking", "Smart Home"]
        assert _titles(repository.filter("nothingmatchesthis")) == []


def test_query_matches_author_name_case_insensitively(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("alice")) == ["Smart Home"]
        assert _titles(repository.filter("ALICE")) == ["Smart Home"]


def test_query_matches_tags(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        assert _titles(ExploreRepository().filter("automotive")) == ["Car Configurator"]


def test_query_is_normalized_for_accents_and_punctuation(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("hóme")) == ["Home Banking", "Smart Home"]
        assert _titles(repository.filter("¿home?!")) == ["Home Banking", "Smart Home"]


def test_multiple_words_are_combined_with_or(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        results = ExploreRepository().filter("banking automotive")
        assert _titles(results) == ["Home Banking", "Car Configurator"]


def test_oldest_sorting_reverses_the_result_order(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("home", sorting="oldest")) == ["Smart Home", "Home Banking"]
        assert _titles(repository.filter("home", sorting="newest")) == ["Home Banking", "Smart Home"]


def test_datasets_without_a_doi_or_a_feature_model_are_never_returned(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("draft")) == []
        assert _titles(repository.filter("modelless")) == []


def test_publication_type_narrows_the_results(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("", publication_type="book")) == ["Car Configurator"]
        assert _titles(repository.filter("", publication_type="article")) == ["Home Banking", "Smart Home"]


def test_unknown_publication_type_is_ignored(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("", publication_type="any")) == _titles(
            repository.filter("", publication_type="not-a-publication-type")
        )


def test_tags_narrow_the_results(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("", tags=["iot"])) == ["Smart Home"]
        assert _titles(repository.filter("", tags=["automotive", "finance"])) == ["Home Banking", "Car Configurator"]
        assert _titles(repository.filter("", tags=["nonexistent"])) == []


def test_tags_combine_with_the_query(test_app, clean_database):
    with test_app.app_context():
        _seed_corpus()
        repository = ExploreRepository()
        # "home" alone matches two datasets; the tag narrows them to one.
        assert _titles(repository.filter("home")) == ["Home Banking", "Smart Home"]
        assert _titles(repository.filter("home", tags=["iot"])) == ["Smart Home"]


def _seed_advanced_corpus():
    _make_dataset(
        title="Smart Home",
        author_name="Alice Doe",
        affiliation="University of Seville",
        orcid="0000-0001-1111-1111",
        tags="iot,home",
        created_at=datetime(2024, 1, 1, 9, 0),
        publication_type=PublicationType.JOURNAL_ARTICLE,
        feature_model_count=1,
        number_of_features=10,
    )
    _make_dataset(
        title="Car Configurator",
        author_name="Bob Roe",
        affiliation="Technical University of Munich",
        orcid="0000-0002-2222-2222",
        tags="automotive",
        created_at=datetime(2024, 2, 1, 23, 30),
        publication_type=PublicationType.BOOK,
        feature_model_count=3,
        number_of_features=120,
    )
    _make_dataset(
        title="Home Banking",
        author_name="Carol Poe",
        affiliation="University of Seville",
        tags="finance,home",
        created_at=datetime(2024, 3, 1, 12, 0),
        publication_type=PublicationType.JOURNAL_ARTICLE,
        feature_model_count=2,
    )


def test_author_filter_matches_the_author_name(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(author="Alice")) == ["Smart Home"]
        assert _titles(repository.filter(author="bob roe")) == ["Car Configurator"]


def test_author_filter_matches_the_author_affiliation(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(author="Seville")) == ["Home Banking", "Smart Home"]
        assert _titles(repository.filter(author="munich")) == ["Car Configurator"]


def test_author_filter_matches_the_author_orcid(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        assert _titles(ExploreRepository().filter(author="0000-0002-2222-2222")) == ["Car Configurator"]


def test_author_filter_without_matches_returns_nothing(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        assert _titles(ExploreRepository().filter(author="Nobody")) == []


def test_author_filter_ignores_feature_model_authors(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        fm_meta_data = FMMetaData.query.filter_by(title="Smart Home").first()
        db.session.add(Author(name="Dave Model", fm_meta_data_id=fm_meta_data.id))
        db.session.commit()
        assert _titles(ExploreRepository().filter(author="Dave")) == []


def test_date_from_keeps_datasets_published_on_or_after_the_day(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(date_from=date(2024, 2, 1))) == ["Home Banking", "Car Configurator"]
        assert _titles(repository.filter(date_from=date(2024, 3, 2))) == []


def test_date_to_keeps_datasets_published_on_or_before_the_whole_day(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(date_to=date(2024, 2, 1))) == ["Car Configurator", "Smart Home"]
        assert _titles(repository.filter(date_to=date(2023, 12, 31))) == []


def test_date_range_keeps_only_datasets_inside_it(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(date_from=date(2024, 1, 2), date_to=date(2024, 2, 1))) == ["Car Configurator"]
        assert _titles(repository.filter(date_from=date(2024, 3, 1), date_to=date(2024, 1, 1))) == []


def test_tags_from_the_form_match_any_of_the_given_tags(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(tags=["home"])) == ["Home Banking", "Smart Home"]
        assert _titles(repository.filter(tags=["iot", "automotive"])) == ["Car Configurator", "Smart Home"]


def test_number_of_models_bounds_narrow_the_results(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(min_models=2)) == ["Home Banking", "Car Configurator"]
        assert _titles(repository.filter(max_models=2)) == ["Home Banking", "Smart Home"]
        assert _titles(repository.filter(min_models=2, max_models=2)) == ["Home Banking"]
        assert _titles(repository.filter(min_models=4)) == []


def test_number_of_models_filter_returns_each_dataset_once(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        assert _titles(ExploreRepository().filter(min_models=3)) == ["Car Configurator"]


def test_number_of_features_bounds_use_the_dataset_metrics(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(min_features=50)) == ["Car Configurator"]
        assert _titles(repository.filter(max_features=50)) == ["Smart Home"]
        assert _titles(repository.filter(min_features=10, max_features=120)) == ["Car Configurator", "Smart Home"]
        assert _titles(repository.filter(min_features=121)) == []


def test_number_of_features_filter_drops_datasets_without_metrics(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        assert "Home Banking" not in _titles(ExploreRepository().filter(min_features=0))


def test_author_and_date_range_combine(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter(author="Seville", date_from=date(2024, 2, 1))) == ["Home Banking"]
        assert _titles(repository.filter(author="Seville", date_to=date(2024, 2, 1))) == ["Smart Home"]


def test_tags_and_number_of_models_combine(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        assert _titles(ExploreRepository().filter(tags=["home"], min_models=2)) == ["Home Banking"]


def test_query_publication_type_and_features_combine(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(repository.filter("home", publication_type="article", max_features=50)) == ["Smart Home"]
        assert _titles(repository.filter("home", publication_type="book", max_features=50)) == []


def test_every_filter_combined_keeps_only_the_dataset_matching_all_of_them(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        filters = dict(
            publication_type="book",
            tags=["automotive"],
            author="Munich",
            date_from=date(2024, 2, 1),
            date_to=date(2024, 2, 1),
            min_models=3,
            max_models=3,
            min_features=100,
            max_features=150,
        )
        assert _titles(repository.filter("configurator", **filters)) == ["Car Configurator"]
        assert _titles(repository.filter("configurator", **{**filters, "author": "Seville"})) == []
        assert _titles(repository.filter("configurator", **{**filters, "max_models": 2})) == []


def test_filters_left_empty_do_not_narrow_the_results(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        repository = ExploreRepository()
        assert _titles(
            repository.filter(
                "",
                tags=[],
                author="",
                date_from=None,
                date_to=None,
                min_models=None,
                max_models=None,
                min_features=None,
                max_features=None,
            )
        ) == ["Home Banking", "Car Configurator", "Smart Home"]


def test_advanced_filters_work_with_musicxml_datasets(test_app, clean_database):
    with test_app.app_context():
        _seed_advanced_corpus()
        ds_meta_data = DSMetaData(
            title="Bach Chorales",
            description="Baroque vocal music corpus",
            publication_type=PublicationType.BOOK,
            dataset_doi="10.1234/bach",
            tags="baroque,chorale",
            ds_metrics=DSMetrics(number_of_models="2", number_of_features="0"),
        )
        db.session.add(ds_meta_data)
        db.session.flush()
        db.session.add(
            Author(
                name="Johann Sebastian Bach",
                affiliation="Thomasschule Leipzig",
                ds_meta_data_id=ds_meta_data.id,
            )
        )
        dataset = DataSet(
            user_id=_owner().id,
            ds_meta_data_id=ds_meta_data.id,
            dataset_type="musicxml",
            created_at=datetime(2024, 2, 15, 10, 0),
        )
        db.session.add(dataset)
        db.session.flush()
        for idx in range(2):
            db.session.add(
                MusicXMLScore(
                    data_set_id=dataset.id,
                    filename=f"chorale_{idx}.musicxml",
                    checksum=f"abc{idx}",
                    size=1024,
                    work_title=f"Chorale {idx}",
                    composer="Bach",
                )
            )
        db.session.commit()

        repository = ExploreRepository()
        assert _titles(repository.filter(dataset_type="musicxml")) == ["Bach Chorales"]
        assert _titles(repository.filter(dataset_type="musicxml", min_models=2, max_models=2)) == ["Bach Chorales"]
        assert _titles(repository.filter(dataset_type="musicxml", min_models=3)) == []
        assert _titles(
            repository.filter(
                dataset_type="musicxml",
                author="Leipzig",
                tags=["baroque"],
                date_from=date(2024, 2, 1),
                date_to=date.max,
            )
        ) == ["Bach Chorales"]
