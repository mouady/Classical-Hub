import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from splent_framework.seeders.BaseSeeder import BaseSeeder

from app.features.auth.models import User
from app.features.dataset.models import Author, DataSet, DSMetaData, DSMetrics, PublicationType
from app.features.dataset.services import calculate_checksum_and_size
from app.features.musicxml.models import MusicXMLScore
from app.features.musicxml.services import extract_musicxml_metadata

_EXAMPLES_DIR = Path(__file__).resolve().parent / "musicxml_examples"

CLASSICAL_DATASETS = (
    {
        "owner_email": "user1@example.com",
        "deposition_id": None,
        "dataset_doi": "10.5072/classical.bach.1",
        "title": "J. S. Bach — Selected Keyboard Works (BWV 846 & BWV Anh. 114)",
        "description": (
            "Public-domain classical keyboard scores in MusicXML 4.0 featuring the opening arpeggios "
            "of the Prelude in C major (BWV 846) and the Minuet in G major (BWV Anh. 114)."
        ),
        "publication_type": PublicationType.OTHER,
        "publication_doi": None,
        "tags": "classical,baroque,bach,keyboard,musicxml",
        "authors": (
            {"name": "Johann Sebastian Bach", "affiliation": "Leipzig Thomaskirche", "orcid": ""},
            {"name": "Classical-Hub Curators", "affiliation": "University of Seville", "orcid": ""},
        ),
        "files": (
            "bach_prelude_bwv846.musicxml",
            "bach_minuet_g_major.musicxml",
        ),
    },
    {
        "owner_email": "user2@example.com",
        "deposition_id": None,
        "dataset_doi": "10.5072/classical.mozart.2",
        "title": "W. A. Mozart — Classical Chamber & Theme Collection (K. 525 & K. 265)",
        "description": (
            "Public-domain scores in MusicXML 4.0 containing the string-quartet opening of "
            "Eine kleine Nachtmusik (K. 525) and the Theme from Variations K. 265."
        ),
        "publication_type": PublicationType.OTHER,
        "publication_doi": None,
        "tags": "classical,mozart,chamber,strings,musicxml",
        "authors": (
            {"name": "Wolfgang Amadeus Mozart", "affiliation": "Vienna", "orcid": ""},
            {"name": "Classical-Hub Curators", "affiliation": "University of Seville", "orcid": ""},
        ),
        "files": (
            "mozart_eine_kleine_nachtmusik_k525.musicxml",
            "mozart_twinkle_theme_k265.musicxml",
        ),
    },
    {
        "owner_email": "user1@example.com",
        "deposition_id": None,
        "dataset_doi": "10.5072/classical.beethoven.3",
        "title": "L. van Beethoven — Iconic Themes (Op. 125 & WoO 59)",
        "description": (
            "Public-domain MusicXML 4.0 scores featuring the Ode to Joy theme from Symphony No. 9 "
            "(Op. 125) and the opening motif of Bagatelle No. 25 in A minor (Fur Elise, WoO 59)."
        ),
        "publication_type": PublicationType.OTHER,
        "publication_doi": None,
        "tags": "classical,romantic,beethoven,symphony,piano,musicxml",
        "authors": (
            {"name": "Ludwig van Beethoven", "affiliation": "Vienna", "orcid": ""},
            {"name": "Classical-Hub Curators", "affiliation": "University of Seville", "orcid": ""},
        ),
        "files": (
            "beethoven_ode_to_joy_op125.musicxml",
            "beethoven_fur_elise_woo59.musicxml",
        ),
    },
)


class MusicXMLSeeder(BaseSeeder):
    """Idempotent seeder for the classical MusicXML catalog.

    Safe to run repeatedly (including on every Render boot): existing database
    rows are never duplicated, and missing ``.musicxml`` files on ephemeral
    filesystems are automatically restored from ``musicxml_examples/``.
    """

    priority = 2

    def run(self):
        load_dotenv()
        working_dir = os.getenv("WORKING_DIR", "")

        for spec in CLASSICAL_DATASETS:
            owner = User.query.filter_by(email=spec["owner_email"]).first()
            if owner is None:
                raise Exception(f"User {spec['owner_email']} not found. Please seed users first.")

            existing_meta = DSMetaData.query.filter_by(dataset_doi=spec["dataset_doi"]).first()
            if existing_meta is not None and existing_meta.data_set is not None:
                dataset = existing_meta.data_set
            else:
                metrics = self.seed([DSMetrics(number_of_models=str(len(spec["files"])), number_of_features="0")])[0]
                ds_meta = self.seed(
                    [
                        DSMetaData(
                            deposition_id=spec["deposition_id"],
                            title=spec["title"],
                            description=spec["description"],
                            publication_type=spec["publication_type"],
                            publication_doi=spec["publication_doi"],
                            dataset_doi=spec["dataset_doi"],
                            tags=spec["tags"],
                            ds_metrics_id=metrics.id,
                        )
                    ]
                )[0]
                authors = [
                    Author(
                        name=author["name"],
                        affiliation=author["affiliation"],
                        orcid=author["orcid"],
                        ds_meta_data_id=ds_meta.id,
                    )
                    for author in spec["authors"]
                ]
                self.seed(authors)
                dataset = self.seed(
                    [
                        DataSet(
                            user_id=owner.id,
                            ds_meta_data_id=ds_meta.id,
                            dataset_type="musicxml",
                            created_at=datetime.now(timezone.utc),
                        )
                    ]
                )[0]

            dest_folder = os.path.join(working_dir, "uploads", f"user_{dataset.user_id}", f"dataset_{dataset.id}")
            os.makedirs(dest_folder, exist_ok=True)

            existing_by_name = {score.filename: score for score in dataset.musicxml_scores}
            for filename in spec["files"]:
                src_path = _EXAMPLES_DIR / filename
                dest_path = os.path.join(dest_folder, filename)
                if not os.path.isfile(dest_path):
                    shutil.copy2(src_path, dest_path)

                if filename not in existing_by_name:
                    checksum, size = calculate_checksum_and_size(dest_path)
                    extracted = extract_musicxml_metadata(dest_path)
                    score = MusicXMLScore(
                        data_set_id=dataset.id,
                        filename=filename,
                        checksum=checksum,
                        size=size,
                        work_title=extracted.get("work_title"),
                        composer=extracted.get("composer"),
                        key_signature=extracted.get("key_signature"),
                        time_signature=extracted.get("time_signature"),
                        part_count=extracted.get("part_count"),
                        measure_count=extracted.get("measure_count"),
                    )
                    self.seed([score])


QA_PRE_TITLE_PREFIX = "QA PRE - "


def purge_qa_pre_datasets() -> int:
    """Idempotently remove legacy QA PRE test datasets and all dependent rows."""
    from app import db
    from app.features.dataset.models import DOIMapping, DSDownloadRecord, DSViewRecord
    from app.features.featuremodel.models import FeatureModel, FMMetaData, FMMetrics
    from app.features.hubfile.models import Hubfile, HubfileDownloadRecord, HubfileViewRecord

    qa_datasets = (
        DataSet.query.join(DSMetaData, DataSet.ds_meta_data_id == DSMetaData.id)
        .filter(DSMetaData.title.like(f"{QA_PRE_TITLE_PREFIX}%"))
        .all()
    )
    if not qa_datasets:
        return 0

    dataset_ids = [ds.id for ds in qa_datasets]
    ds_meta_ids = [ds.ds_meta_data_id for ds in qa_datasets if ds.ds_meta_data_id is not None]
    ds_metrics_ids = [
        ds.ds_meta_data.ds_metrics_id
        for ds in qa_datasets
        if ds.ds_meta_data is not None and ds.ds_meta_data.ds_metrics_id is not None
    ]
    dois = [
        ds.ds_meta_data.dataset_doi for ds in qa_datasets if ds.ds_meta_data is not None and ds.ds_meta_data.dataset_doi
    ]
    upload_dirs = [
        os.path.join(os.getenv("WORKING_DIR", ""), "uploads", f"user_{ds.user_id}", f"dataset_{ds.id}")
        for ds in qa_datasets
    ]

    feature_models = FeatureModel.query.filter(FeatureModel.data_set_id.in_(dataset_ids)).all()
    fm_ids = [fm.id for fm in feature_models]
    fm_meta_ids = [fm.fm_meta_data_id for fm in feature_models if fm.fm_meta_data_id is not None]
    fm_metrics_ids = [
        fm.fm_meta_data.fm_metrics_id
        for fm in feature_models
        if fm.fm_meta_data is not None and fm.fm_meta_data.fm_metrics_id is not None
    ]

    file_ids = [f.id for f in Hubfile.query.filter(Hubfile.feature_model_id.in_(fm_ids)).all()] if fm_ids else []

    if file_ids:
        HubfileViewRecord.query.filter(HubfileViewRecord.file_id.in_(file_ids)).delete(synchronize_session=False)
        HubfileDownloadRecord.query.filter(HubfileDownloadRecord.file_id.in_(file_ids)).delete(
            synchronize_session=False
        )

    Hubfile.query.filter(Hubfile.source_dataset_id.in_(dataset_ids)).update(
        {Hubfile.source_dataset_id: None}, synchronize_session=False
    )

    if file_ids:
        Hubfile.query.filter(Hubfile.id.in_(file_ids)).delete(synchronize_session=False)

    if fm_ids:
        FeatureModel.query.filter(FeatureModel.id.in_(fm_ids)).delete(synchronize_session=False)

    if fm_meta_ids:
        Author.query.filter(Author.fm_meta_data_id.in_(fm_meta_ids)).delete(synchronize_session=False)
        FMMetaData.query.filter(FMMetaData.id.in_(fm_meta_ids)).delete(synchronize_session=False)

    if fm_metrics_ids:
        FMMetrics.query.filter(FMMetrics.id.in_(fm_metrics_ids)).delete(synchronize_session=False)

    MusicXMLScore.query.filter(MusicXMLScore.data_set_id.in_(dataset_ids)).delete(synchronize_session=False)
    DSViewRecord.query.filter(DSViewRecord.dataset_id.in_(dataset_ids)).delete(synchronize_session=False)
    DSDownloadRecord.query.filter(DSDownloadRecord.dataset_id.in_(dataset_ids)).delete(synchronize_session=False)

    DataSet.query.filter(DataSet.id.in_(dataset_ids)).delete(synchronize_session=False)

    if ds_meta_ids:
        Author.query.filter(Author.ds_meta_data_id.in_(ds_meta_ids)).delete(synchronize_session=False)
        DSMetaData.query.filter(DSMetaData.id.in_(ds_meta_ids)).delete(synchronize_session=False)

    if ds_metrics_ids:
        DSMetrics.query.filter(DSMetrics.id.in_(ds_metrics_ids)).delete(synchronize_session=False)

    if dois:
        DOIMapping.query.filter((DOIMapping.dataset_doi_old.in_(dois)) | (DOIMapping.dataset_doi_new.in_(dois))).delete(
            synchronize_session=False
        )

    db.session.commit()

    for directory in upload_dirs:
        if os.path.isdir(directory):
            shutil.rmtree(directory, ignore_errors=True)

    return len(dataset_ids)


def ensure_classical_catalog() -> None:
    """Idempotently ensure seeded users and classical MusicXML datasets exist on disk and DB."""
    from app import create_app
    from app.features.auth.seeders import AuthSeeder

    env = os.getenv("FLASK_ENV", "production")
    app = create_app(env)
    with app.app_context():
        purge_qa_pre_datasets()
        AuthSeeder().run()
        MusicXMLSeeder().run()
