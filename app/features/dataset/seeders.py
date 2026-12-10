import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from splent_framework.seeders.BaseSeeder import BaseSeeder

from app.features.auth.models import User
from app.features.dataset.models import Author, DataSet, DSMetaData, DSMetrics, PublicationType
from app.features.featuremodel.models import FeatureModel, FMMetaData
from app.features.hubfile.models import Hubfile


class DataSetSeeder(BaseSeeder):

    priority = 3  # Lower priority

    def run(self):
        # Retrieve users
        user1 = User.query.filter_by(email="user1@example.com").first()
        user2 = User.query.filter_by(email="user2@example.com").first()

        if not user1 or not user2:
            raise Exception("Users not found. Please seed users first.")

        load_dotenv()
        working_dir = os.getenv("WORKING_DIR", "")
        src_folder = str(Path(__file__).resolve().parent / "uvl_examples")

        for i in range(4):
            doi = f"10.1234/dataset{i + 1}"
            existing_meta = DSMetaData.query.filter_by(dataset_doi=doi).first()

            if existing_meta is not None and existing_meta.data_set is not None:
                dataset = existing_meta.data_set
                dest_folder = os.path.join(working_dir, "uploads", f"user_{dataset.user_id}", f"dataset_{dataset.id}")
                os.makedirs(dest_folder, exist_ok=True)
                for fm in dataset.feature_models:
                    for hubfile in fm.files:
                        src_path = os.path.join(src_folder, hubfile.name)
                        dest_path = os.path.join(dest_folder, hubfile.name)
                        if os.path.isfile(src_path) and not os.path.isfile(dest_path):
                            shutil.copy(src_path, dest_path)
                continue

            ds_metrics = self.seed([DSMetrics(number_of_models="3", number_of_features="50")])[0]
            ds_meta = self.seed(
                [
                    DSMetaData(
                        deposition_id=1 + i,
                        title=f"Sample dataset {i + 1}",
                        description=f"Description for dataset {i + 1}",
                        publication_type=PublicationType.DATA_MANAGEMENT_PLAN,
                        publication_doi=doi,
                        dataset_doi=doi,
                        tags="tag1, tag2",
                        ds_metrics_id=ds_metrics.id,
                    )
                ]
            )[0]

            self.seed(
                [
                    Author(
                        name=f"Author {i + 1}",
                        affiliation=f"Affiliation {i + 1}",
                        orcid=f"0000-0000-0000-000{i}",
                        ds_meta_data_id=ds_meta.id,
                    )
                ]
            )

            dataset = self.seed(
                [
                    DataSet(
                        user_id=user1.id if i % 2 == 0 else user2.id,
                        ds_meta_data_id=ds_meta.id,
                        dataset_type="uvl",
                        created_at=datetime.now(timezone.utc),
                    )
                ]
            )[0]

            dest_folder = os.path.join(working_dir, "uploads", f"user_{dataset.user_id}", f"dataset_{dataset.id}")
            os.makedirs(dest_folder, exist_ok=True)

            for offset in range(3):
                file_idx = i * 3 + offset
                file_name = f"file{file_idx + 1}.uvl"
                fm_meta = self.seed(
                    [
                        FMMetaData(
                            uvl_filename=file_name,
                            title=f"Feature Model {file_idx + 1}",
                            description=f"Description for feature model {file_idx + 1}",
                            publication_type=PublicationType.SOFTWARE_DOCUMENTATION,
                            publication_doi=f"10.1234/fm{file_idx + 1}",
                            tags="tag1, tag2",
                            uvl_version="1.0",
                        )
                    ]
                )[0]
                self.seed(
                    [
                        Author(
                            name=f"Author {file_idx + 5}",
                            affiliation=f"Affiliation {file_idx + 5}",
                            orcid=f"0000-0000-0000-000{file_idx + 5}",
                            fm_meta_data_id=fm_meta.id,
                        )
                    ]
                )
                fm = self.seed([FeatureModel(data_set_id=dataset.id, fm_meta_data_id=fm_meta.id)])[0]
                shutil.copy(os.path.join(src_folder, file_name), dest_folder)
                file_path = os.path.join(dest_folder, file_name)
                self.seed(
                    [
                        Hubfile(
                            name=file_name,
                            checksum=f"checksum{file_idx + 1}",
                            size=os.path.getsize(file_path),
                            feature_model_id=fm.id,
                        )
                    ]
                )
