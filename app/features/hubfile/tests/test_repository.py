"""Repository-level tests for hubfile — hubfile repositories against the DB."""

import pytest
from sqlalchemy import delete

from app import db
from app.features.auth.models import User
from app.features.dataset.models import DataSet, DSMetaData, PublicationType
from app.features.featuremodel.models import FeatureModel
from app.features.hubfile.models import Hubfile
from app.features.hubfile.repositories import (
    HubfileDownloadRecordRepository,
    HubfileRepository,
    HubfileViewRecordRepository,
)

pytestmark = pytest.mark.repository


def _make_hubfile(email="owner@example.com", name="model.uvl", size=1024):
    """Build the User -> DataSet -> FeatureModel -> Hubfile chain the repositories join over."""
    user = User(email=email, password="ownerpass")
    db.session.add(user)
    db.session.flush()

    meta = DSMetaData(
        title="Sample dataset",
        description="A dataset used by the hubfile tests",
        publication_type=PublicationType.OTHER,
    )
    db.session.add(meta)
    db.session.flush()

    dataset = DataSet(user_id=user.id, ds_meta_data_id=meta.id)
    db.session.add(dataset)
    db.session.flush()

    feature_model = FeatureModel(data_set_id=dataset.id)
    db.session.add(feature_model)
    db.session.flush()

    hubfile = Hubfile(name=name, checksum="checksum-1", size=size, feature_model_id=feature_model.id)
    db.session.add(hubfile)
    db.session.commit()

    return user, dataset, hubfile


def test_get_owner_user_by_hubfile_walks_the_join_chain(test_app, clean_database):
    with test_app.app_context():
        user, _, hubfile = _make_hubfile(email="alice@example.com")

        owner = HubfileRepository().get_owner_user_by_hubfile(hubfile)

        assert owner is not None
        assert owner.id == user.id
        assert owner.email == "alice@example.com"


def test_get_dataset_by_hubfile_returns_the_owning_dataset(test_app, clean_database):
    with test_app.app_context():
        _, dataset, hubfile = _make_hubfile(email="bob@example.com")

        found = HubfileRepository().get_dataset_by_hubfile(hubfile)

        assert found is not None
        assert found.id == dataset.id


def test_source_doi_survives_deletion_of_the_origin_dataset(test_app, clean_database):
    with test_app.app_context():
        owner = User(email="origin@example.com", password="ownerpass")
        origin_meta = DSMetaData(
            title="Origin",
            description="Origin dataset",
            publication_type=PublicationType.OTHER,
            dataset_doi="10.1234/origin",
        )
        db.session.add_all([owner, origin_meta])
        db.session.flush()
        origin = DataSet(user_id=owner.id, ds_meta_data_id=origin_meta.id)
        db.session.add(origin)
        db.session.flush()

        _, curated, copied_file = _make_hubfile(email="curator@example.com")
        copied_file.source_dataset_id = origin.id
        copied_file.source_doi = origin_meta.dataset_doi
        db.session.commit()

        db.session.execute(delete(DataSet).where(DataSet.id == origin.id))
        db.session.commit()
        db.session.refresh(copied_file)

        assert copied_file.source_dataset_id is None
        assert copied_file.source_doi == "10.1234/origin"
        assert HubfileRepository().get_dataset_by_hubfile(copied_file).id == curated.id


def test_get_owner_user_picks_the_right_owner_among_several(test_app, clean_database):
    with test_app.app_context():
        _, _, first = _make_hubfile(email="first@example.com", name="first.uvl")
        second_user, _, second = _make_hubfile(email="second@example.com", name="second.uvl")

        owner = HubfileRepository().get_owner_user_by_hubfile(second)

        assert owner.id == second_user.id
        assert owner.id != HubfileRepository().get_owner_user_by_hubfile(first).id


def test_total_hubfile_views_is_zero_on_an_empty_database(test_app, clean_database):
    with test_app.app_context():
        assert HubfileViewRecordRepository().total_hubfile_views() == 0


def test_total_hubfile_views_counts_stored_records(test_app, clean_database):
    with test_app.app_context():
        user, _, hubfile = _make_hubfile()
        repo = HubfileViewRecordRepository()
        records = [
            repo.create(user_id=user.id, file_id=hubfile.id, view_cookie=cookie) for cookie in ("c1", "c2", "c3")
        ]

        assert repo.total_hubfile_views() == 3

        # Deleting a record with a non-maximal id lowers the total: it is a real row count, not MAX(id).
        assert repo.delete(records[0].id) is True
        assert repo.total_hubfile_views() == 2


def test_view_record_lookup_matches_on_user_file_and_cookie(test_app, clean_database):
    with test_app.app_context():
        user, _, hubfile = _make_hubfile()
        repo = HubfileViewRecordRepository()
        created = repo.create(user_id=user.id, file_id=hubfile.id, view_cookie="cookie-a")

        assert repo.find_by_user_file_cookie(user.id, hubfile.id, "cookie-a").id == created.id
        assert repo.find_by_user_file_cookie(user.id, hubfile.id, "other-cookie") is None
        assert repo.find_by_user_file_cookie(None, hubfile.id, "cookie-a") is None


def test_download_record_lookup_distinguishes_anonymous_records(test_app, clean_database):
    with test_app.app_context():
        user, _, hubfile = _make_hubfile()
        repo = HubfileDownloadRecordRepository()
        owned = repo.create(user_id=user.id, file_id=hubfile.id, download_cookie="shared-cookie")
        anonymous = repo.create(user_id=None, file_id=hubfile.id, download_cookie="shared-cookie")

        found = repo.find_by_user_file_cookie(None, hubfile.id, "shared-cookie")

        assert found is not None
        assert found.id == anonymous.id
        assert found.user_id is None
        assert repo.total_hubfile_downloads() == 2

        # Deleting a record with a non-maximal id lowers the total: it is a real row count, not MAX(id).
        assert repo.delete(owned.id) is True
        assert repo.total_hubfile_downloads() == 1


def test_hubfile_persists_without_provenance_by_default(test_app, clean_database):
    with test_app.app_context():
        _, _, hubfile = _make_hubfile(email="plain@example.com")

        stored = HubfileRepository().get_by_id(hubfile.id)
        assert stored is not None
        assert stored.source_dataset_id is None
        assert stored.source_doi is None
        assert stored.source_dataset is None


def test_hubfile_persists_source_provenance_and_keeps_owning_dataset_distinct(test_app, clean_database):
    with test_app.app_context():
        source_owner, source_dataset, _ = _make_hubfile(email="source@example.com", name="original.uvl")

        curator = User(email="curator@example.com", password="curatorpass")
        db.session.add(curator)
        db.session.flush()

        curated_meta = DSMetaData(
            title="Curated dataset",
            description="Contains a file derived from another dataset",
            publication_type=PublicationType.OTHER,
        )
        db.session.add(curated_meta)
        db.session.flush()

        curated_dataset = DataSet(user_id=curator.id, ds_meta_data_id=curated_meta.id)
        db.session.add(curated_dataset)
        db.session.flush()

        curated_fm = FeatureModel(data_set_id=curated_dataset.id)
        db.session.add(curated_fm)
        db.session.flush()

        curated_file = Hubfile(
            name="original.uvl",
            checksum="checksum-curated",
            size=512,
            feature_model_id=curated_fm.id,
            source_dataset_id=source_dataset.id,
            source_doi="10.1234/source-doi",
        )
        db.session.add(curated_file)
        db.session.commit()

        repo = HubfileRepository()
        stored = repo.get_by_id(curated_file.id)
        assert stored.source_dataset_id == source_dataset.id
        assert stored.source_doi == "10.1234/source-doi"
        assert stored.source_dataset.id == source_dataset.id
        assert [f.id for f in source_dataset.derived_files] == [curated_file.id]

        # Ownership lookups must still resolve the curated dataset and curator, not the source dataset.
        assert repo.get_dataset_by_hubfile(stored).id == curated_dataset.id
        assert repo.get_owner_user_by_hubfile(stored).id == curator.id
        assert repo.get_owner_user_by_hubfile(stored).id != source_owner.id


def test_deleting_source_dataset_nulls_source_dataset_id_and_preserves_source_doi(test_app, clean_database):
    with test_app.app_context():
        _, source_dataset, _ = _make_hubfile(email="source@example.com", name="original.uvl")

        curator = User(email="curator@example.com", password="curatorpass")
        db.session.add(curator)
        db.session.flush()

        curated_meta = DSMetaData(
            title="Curated dataset",
            description="Persists provenance DOI after source removal",
            publication_type=PublicationType.OTHER,
        )
        db.session.add(curated_meta)
        db.session.flush()

        curated_dataset = DataSet(user_id=curator.id, ds_meta_data_id=curated_meta.id)
        db.session.add(curated_dataset)
        db.session.flush()

        curated_fm = FeatureModel(data_set_id=curated_dataset.id)
        db.session.add(curated_fm)
        db.session.flush()

        curated_file = Hubfile(
            name="original.uvl",
            checksum="checksum-curated",
            size=512,
            feature_model_id=curated_fm.id,
            source_dataset_id=source_dataset.id,
            source_doi="10.1234/source-doi",
        )
        db.session.add(curated_file)
        db.session.commit()

        curated_file_id = curated_file.id
        db.session.delete(source_dataset)
        db.session.commit()
        db.session.expire_all()

        stored = HubfileRepository().get_by_id(curated_file_id)
        assert stored is not None
        assert stored.source_dataset_id is None
        assert stored.source_dataset is None
        assert stored.source_doi == "10.1234/source-doi"
