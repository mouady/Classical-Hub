import hashlib
import logging
import os
import shutil
import uuid
from typing import Optional

from flask import has_request_context, request, session
from splent_framework.services.BaseService import BaseService

from app.features.auth.services import AuthenticationService
from app.features.dataset.dataset_types import DEFAULT_DATASET_TYPE, get_dataset_type
from app.features.dataset.importers import (
    GitHubModelImporter,
    ImportReport,
    ModelImportError,
    ZipModelImporter,
    store_validated_model,
)
from app.features.dataset.models import DataSet, DSMetaData, DSViewRecord, PublicationType
from app.features.dataset.repositories import (
    AuthorRepository,
    DataSetRepository,
    DOIMappingRepository,
    DSDownloadRecordRepository,
    DSMetaDataRepository,
    DSViewRecordRepository,
)
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.repositories import (
    HubfileDownloadRecordRepository,
    HubfileRepository,
    HubfileViewRecordRepository,
)

logger = logging.getLogger(__name__)

SELECTED_MODELS_SESSION_KEY = "selected_hubfile_ids"


def calculate_checksum_and_size(file_path):
    file_size = os.path.getsize(file_path)
    with open(file_path, "rb") as file:
        content = file.read()
        hash_md5 = hashlib.md5(content).hexdigest()
        return hash_md5, file_size


def _normalize_optional_text(value) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _coerce_publication_type(value) -> Optional[PublicationType]:
    if isinstance(value, PublicationType):
        return value
    if value is None:
        return PublicationType.NONE
    if not isinstance(value, str):
        return None

    cleaned = value.strip()
    if not cleaned:
        return PublicationType.NONE

    upper = cleaned.upper()
    if upper in PublicationType.__members__:
        return PublicationType[upper]

    lower = cleaned.lower()
    for publication_type in PublicationType:
        if publication_type.value == lower:
            return publication_type
    return None


def _normalize_authors(raw_authors) -> tuple[Optional[list[dict]], Optional[str]]:
    if raw_authors is None:
        return [], None
    if not isinstance(raw_authors, (list, tuple)):
        return None, "Dataset authors must be a list"

    normalized: list[dict] = []
    for entry in raw_authors:
        if hasattr(entry, "get_author") and callable(entry.get_author):
            author_data = entry.get_author() or {}
        elif isinstance(entry, dict):
            author_data = entry
        else:
            return None, "Each author must be a mapping"

        name = _normalize_optional_text(author_data.get("name"))
        if not name:
            continue
        normalized.append(
            {
                "name": name,
                "affiliation": _normalize_optional_text(author_data.get("affiliation")),
                "orcid": _normalize_optional_text(author_data.get("orcid")),
            }
        )
    return normalized, None


def _extract_curated_metadata(metadata) -> tuple[Optional[dict], list[dict], Optional[str]]:
    if metadata is None:
        return None, [], "Dataset metadata is required"

    if hasattr(metadata, "get_dsmetadata") and callable(metadata.get_dsmetadata):
        raw_meta = metadata.get_dsmetadata() or {}
        raw_authors = (
            metadata.get_authors() if hasattr(metadata, "get_authors") and callable(metadata.get_authors) else []
        )
    elif isinstance(metadata, dict):
        raw_meta = metadata
        raw_authors = metadata.get("authors")
    else:
        return None, [], "Dataset metadata must be a mapping or form"

    if not isinstance(raw_meta, dict):
        return None, [], "Dataset metadata must be a mapping"

    title = _normalize_optional_text(raw_meta.get("title"))
    if not title:
        return None, [], "Dataset title is required"

    raw_description = raw_meta.get("description") if raw_meta.get("description") is not None else raw_meta.get("desc")
    description = _normalize_optional_text(raw_description)
    if not description:
        return None, [], "Dataset description is required"

    publication_type = _coerce_publication_type(raw_meta.get("publication_type"))
    if publication_type is None:
        return None, [], "Invalid publication type"

    raw_tags = raw_meta.get("tags")
    if raw_tags is None:
        tags = None
    elif isinstance(raw_tags, (list, tuple)):
        cleaned_tags = [item.strip() for item in raw_tags if isinstance(item, str) and item.strip()]
        tags = ", ".join(cleaned_tags) or None
    elif isinstance(raw_tags, str):
        tags = raw_tags.strip() or None
    else:
        return None, [], "Dataset tags must be a string or list"

    authors, author_error = _normalize_authors(raw_authors)
    if author_error:
        return None, [], author_error

    dsmetadata_kwargs = {
        "title": title,
        "description": description,
        "publication_type": publication_type,
        "publication_doi": _normalize_optional_text(raw_meta.get("publication_doi")),
        "tags": tags,
    }
    return dsmetadata_kwargs, authors or [], None


def _normalize_selected_model_ids(selected_model_ids) -> tuple[Optional[list[int]], Optional[str]]:
    if selected_model_ids is None or isinstance(selected_model_ids, (str, bytes, dict)):
        return None, "Selected model IDs must be an iterable of positive integers"

    try:
        iterator = iter(selected_model_ids)
    except TypeError:
        return None, "Selected model IDs must be an iterable of positive integers"

    normalized_ids: list[int] = []
    seen: set[int] = set()
    for item in iterator:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            return None, "Each selected model ID must be a positive integer"
        if item not in seen:
            seen.add(item)
            normalized_ids.append(item)

    if not normalized_ids:
        return None, "At least one published model must be selected"
    return normalized_ids, None


def _build_main_author(current_user) -> dict:
    profile = getattr(current_user, "profile", None)
    if profile is not None:
        surname = _normalize_optional_text(getattr(profile, "surname", None))
        name = _normalize_optional_text(getattr(profile, "name", None))
        full_name = ", ".join(part for part in (surname, name) if part)
        if full_name:
            return {
                "name": full_name,
                "affiliation": _normalize_optional_text(getattr(profile, "affiliation", None)),
                "orcid": _normalize_optional_text(getattr(profile, "orcid", None)),
            }

    return {
        "name": _normalize_optional_text(getattr(current_user, "email", None)) or "Unknown Author",
        "affiliation": None,
        "orcid": None,
    }


def _disambiguate_filename(filename: str, used_names: set[str]) -> str:
    if filename not in used_names:
        return filename
    base, ext = os.path.splitext(filename)
    index = 1
    while f"{base} ({index}){ext}" in used_names:
        index += 1
    return f"{base} ({index}){ext}"


def _append_if_missing(collection, item) -> None:
    if collection is not None and item not in collection:
        collection.append(item)


class DataSetService(BaseService):
    def __init__(self):
        super().__init__(DataSetRepository())
        self.feature_model_repository = FeatureModelRepository()
        self.author_repository = AuthorRepository()
        self.dsmetadata_repository = DSMetaDataRepository()
        self.fmmetadata_repository = FMMetaDataRepository()
        self.dsdownloadrecord_repository = DSDownloadRecordRepository()
        self.hubfiledownloadrecord_repository = HubfileDownloadRecordRepository()
        self.hubfilerepository = HubfileRepository()
        self.dsviewrecord_repostory = DSViewRecordRepository()
        self.hubfileviewrecord_repository = HubfileViewRecordRepository()

    def move_feature_models(self, dataset: DataSet):
        current_user = AuthenticationService().get_authenticated_user()
        source_dir = current_user.temp_folder()

        working_dir = os.getenv("WORKING_DIR", "")
        dest_dir = os.path.join(working_dir, "uploads", f"user_{current_user.id}", f"dataset_{dataset.id}")

        os.makedirs(dest_dir, exist_ok=True)

        for feature_model in dataset.feature_models:
            uvl_filename = feature_model.fm_meta_data.uvl_filename
            shutil.move(os.path.join(source_dir, uvl_filename), dest_dir)

        for score in getattr(dataset, "musicxml_scores", None) or []:
            shutil.move(os.path.join(source_dir, score.filename), dest_dir)

    def get_synchronized(self, current_user_id: int) -> DataSet:
        return self.repository.get_synchronized(current_user_id)

    def get_unsynchronized(self, current_user_id: int) -> DataSet:
        return self.repository.get_unsynchronized(current_user_id)

    def get_unsynchronized_dataset(self, current_user_id: int, dataset_id: int) -> DataSet:
        return self.repository.get_unsynchronized_dataset(current_user_id, dataset_id)

    def latest_synchronized(self):
        return self.repository.latest_synchronized()

    def count_synchronized_datasets(self):
        return self.repository.count_synchronized_datasets()

    def count_authors(self) -> int:
        return self.author_repository.count()

    def count_dsmetadata(self) -> int:
        return self.dsmetadata_repository.count()

    def total_dataset_downloads(self) -> int:
        return self.dsdownloadrecord_repository.total_dataset_downloads()

    def total_dataset_views(self) -> int:
        return self.dsviewrecord_repostory.total_dataset_views()

    def create_from_form(self, form, current_user) -> DataSet:
        main_author = {
            "name": f"{current_user.profile.surname}, {current_user.profile.name}",
            "affiliation": current_user.profile.affiliation,
            "orcid": current_user.profile.orcid,
        }
        try:
            logger.info(f"Creating dsmetadata...: {form.get_dsmetadata()}")
            dsmetadata = self.dsmetadata_repository.create(**form.get_dsmetadata())
            for author_data in [main_author] + form.get_authors():
                author = self.author_repository.create(commit=False, ds_meta_data_id=dsmetadata.id, **author_data)
                dsmetadata.authors.append(author)

            raw_type = getattr(getattr(form, "dataset_type", None), "data", None) or DEFAULT_DATASET_TYPE
            dataset_type_name = raw_type.strip().lower()
            dataset = self.create(
                commit=False,
                user_id=current_user.id,
                ds_meta_data_id=dsmetadata.id,
                dataset_type=dataset_type_name,
            )

            if dataset_type_name == "musicxml":
                from app.features.musicxml.repositories import MusicXMLScoreRepository
                from app.features.musicxml.services import extract_musicxml_metadata

                score_repo = MusicXMLScoreRepository()
                for score_entry in form.musicxml_files:
                    filename = score_entry.filename.data
                    file_path = os.path.join(current_user.temp_folder(), filename)
                    checksum, size = calculate_checksum_and_size(file_path)
                    extracted = extract_musicxml_metadata(file_path)
                    override_title = _normalize_optional_text(getattr(score_entry.work_title, "data", None))
                    override_composer = _normalize_optional_text(getattr(score_entry.composer, "data", None))
                    score = score_repo.create(
                        commit=False,
                        data_set_id=dataset.id,
                        filename=filename,
                        checksum=checksum,
                        size=size,
                        work_title=override_title or extracted.get("work_title"),
                        composer=override_composer or extracted.get("composer"),
                        key_signature=extracted.get("key_signature"),
                        time_signature=extracted.get("time_signature"),
                        part_count=extracted.get("part_count"),
                        measure_count=extracted.get("measure_count"),
                    )
                    dataset.musicxml_scores.append(score)
            else:
                for feature_model in form.feature_models:
                    uvl_filename = feature_model.uvl_filename.data
                    fmmetadata = self.fmmetadata_repository.create(commit=False, **feature_model.get_fmmetadata())
                    for author_data in feature_model.get_authors():
                        author = self.author_repository.create(
                            commit=False, fm_meta_data_id=fmmetadata.id, **author_data
                        )
                        fmmetadata.authors.append(author)

                    fm = self.feature_model_repository.create(
                        commit=False, data_set_id=dataset.id, fm_meta_data_id=fmmetadata.id
                    )

                    # associated files in feature model
                    file_path = os.path.join(current_user.temp_folder(), uvl_filename)
                    checksum, size = calculate_checksum_and_size(file_path)

                    file = self.hubfilerepository.create(
                        commit=False, name=uvl_filename, checksum=checksum, size=size, feature_model_id=fm.id
                    )
                    fm.files.append(file)
            self.repository.session.commit()
        except Exception as exc:
            logger.info(f"Exception creating dataset from form...: {exc}")
            self.repository.session.rollback()
            raise exc
        return dataset

    def update_dsmetadata(self, id, **kwargs):
        return self.dsmetadata_repository.update(id, **kwargs)

    def save_temp_file(self, file, current_user, dataset_type_name: str = DEFAULT_DATASET_TYPE) -> dict:
        """Persist an uploaded file under the current user's temp folder.

        Disambiguates collisions by appending ``" (n)"`` until the name is
        free. Returns a result dict the route turns into JSON.
        """
        dataset_type = get_dataset_type(dataset_type_name)
        if dataset_type is None:
            return {"status": "error", "code": 400, "message": f"Unknown dataset type: {dataset_type_name}"}

        if not file or not dataset_type.accepts(file.filename):
            return {"status": "error", "code": 400, "message": "No valid file"}

        stored_name, errors = store_validated_model(
            current_user.temp_folder(), os.path.basename(file.filename), dataset_type, file.save
        )
        if errors:
            return {
                "status": "error",
                "code": 400,
                "message": f"{dataset_type.label} not valid: {file.filename}",
                "errors": errors,
            }

        result = {
            "status": "ok",
            "code": 200,
            "message": f"{dataset_type.label} uploaded and validated successfully",
            "filename": stored_name,
        }
        if dataset_type.name == "musicxml":
            from app.features.musicxml.services import extract_musicxml_metadata

            target = os.path.join(current_user.temp_folder(), stored_name)
            result["metadata"] = extract_musicxml_metadata(target)
        return result

    def import_models_from_zip(self, file, current_user, dataset_type_name: str = DEFAULT_DATASET_TYPE) -> dict:
        dataset_type = get_dataset_type(dataset_type_name)
        if dataset_type is None:
            return {"status": "error", "code": 400, "message": f"Unknown dataset type: {dataset_type_name}"}
        if not file or not file.filename or not file.filename.lower().endswith(".zip"):
            return {"status": "error", "code": 400, "message": "Select a .zip file to import"}

        temp_folder = current_user.temp_folder()
        importer = ZipModelImporter(dataset_type, temp_folder)
        return self._import_result(dataset_type, lambda: importer.import_archive(file.stream), temp_folder)

    def import_models_from_github(
        self, url, branch, folder, current_user, dataset_type_name: str = DEFAULT_DATASET_TYPE
    ) -> dict:
        dataset_type = get_dataset_type(dataset_type_name)
        if dataset_type is None:
            return {"status": "error", "code": 400, "message": f"Unknown dataset type: {dataset_type_name}"}

        temp_folder = current_user.temp_folder()
        importer = GitHubModelImporter(ZipModelImporter(dataset_type, temp_folder))
        return self._import_result(dataset_type, lambda: importer.import_repository(url, branch, folder), temp_folder)

    @staticmethod
    def _import_result(dataset_type, run_import, temp_folder: str) -> dict:
        try:
            report = run_import()
        except ModelImportError as exc:
            return {"status": "error", "code": 400, "message": str(exc), **ImportReport().as_dict()}

        imported = len(report.imported)
        message = f"{imported} {dataset_type.label} model(s) imported, {len(report.rejected)} rejected"
        if report.ignored:
            message += f", {len(report.ignored)} other file(s) ignored"
        if not imported:
            return {"status": "error", "code": 400, "message": message, **report.as_dict()}

        payload = {"status": "ok", "code": 200, "message": message, **report.as_dict()}
        if dataset_type.name == "musicxml":
            from app.features.musicxml.services import extract_musicxml_metadata

            payload["metadata"] = {
                name: extract_musicxml_metadata(os.path.join(temp_folder, name)) for name in report.imported
            }
        return payload

    def delete_temp_file(self, filename: str, current_user) -> dict:
        """Remove a previously-uploaded file from the user's temp folder."""
        if not filename:
            return {"status": "error", "code": 400, "error": "Error: filename missing"}
        target = os.path.join(current_user.temp_folder(), os.path.basename(filename))
        if not os.path.isfile(target):
            return {"status": "error", "code": 404, "error": "Error: File not found"}
        os.remove(target)
        return {"status": "ok", "code": 200, "message": "File deleted successfully"}

    def _dataset_uploads_dir(self, user_id: int, dataset_id: int) -> str:
        working_dir = os.getenv("WORKING_DIR", "")
        return os.path.join(working_dir, "uploads", f"user_{user_id}", f"dataset_{dataset_id}")

    def _publish_dataset_to_zenodo(self, dataset: DataSet, current_user) -> dict:
        """Create, populate, publish a Zenodo/Fakenodo deposition and persist its DOI."""
        # Imported inside the method to avoid a circular import at module load.
        from app.features.zenodo.services import ZenodoService

        zenodo = ZenodoService()
        try:
            zenodo_data = zenodo.create_new_deposition(dataset) or {}
        except Exception as exc:
            logger.exception("Exception while creating deposition in Zenodo: %s", exc)
            return {
                "status": "partial",
                "code": 200,
                "message": f"could not create deposition in Zenodo: {exc}",
                "doi": None,
            }

        deposition_id = zenodo_data.get("id")
        if not zenodo_data.get("conceptrecid") or deposition_id is None:
            return {
                "status": "partial",
                "code": 200,
                "message": "Zenodo deposition response did not include a deposition ID and concept record ID",
                "doi": None,
            }

        self.update_dsmetadata(dataset.ds_meta_data_id, deposition_id=deposition_id)
        try:
            for feature_model in dataset.feature_models:
                zenodo.upload_file(dataset, deposition_id, feature_model, user=current_user)
            for score in getattr(dataset, "musicxml_scores", None) or []:
                zenodo.upload_filename(dataset, deposition_id, score.filename, user=current_user)
            zenodo.publish_deposition(deposition_id)
            deposition_doi = zenodo.get_doi(deposition_id)
            if not (isinstance(deposition_doi, str) and deposition_doi.strip()):
                raise ValueError("Zenodo did not return a valid DOI after publishing deposition")
            cleaned_doi = deposition_doi.strip()
            self.update_dsmetadata(dataset.ds_meta_data_id, dataset_doi=cleaned_doi)
        except Exception as exc:
            msg = f"could not upload feature models to Zenodo and update DOI: {exc}"
            logger.exception("Exception while publishing dataset %s to Zenodo: %s", dataset.id, exc)
            return {"status": "partial", "code": 200, "message": msg, "doi": None}

        return {
            "status": "ok",
            "code": 200,
            "message": "Everything works!",
            "doi": cleaned_doi,
        }

    def _validate_curated_selection(self, normalized_ids: list[int]) -> tuple[Optional[list[dict]], Optional[dict]]:
        resolved_entries: list[dict] = []
        for hubfile_id in normalized_ids:
            hubfile = self.hubfilerepository.get_by_id(hubfile_id)
            if hubfile is None:
                return None, {"status": "error", "code": 404, "message": f"Model {hubfile_id} not found"}

            source_dataset = self.hubfilerepository.get_dataset_by_hubfile(hubfile)
            source_meta = getattr(source_dataset, "ds_meta_data", None) if source_dataset else None
            source_doi = (getattr(source_meta, "dataset_doi", None) or "").strip()
            if not source_dataset or not source_doi:
                return None, {
                    "status": "error",
                    "code": 400,
                    "message": "All selected models must belong to published datasets",
                }

            source_path = os.path.join(
                self._dataset_uploads_dir(source_dataset.user_id, source_dataset.id),
                hubfile.name,
            )
            if not os.path.isfile(source_path):
                return None, {
                    "status": "error",
                    "code": 404,
                    "message": f"Source file not found on disk for model {hubfile.id}",
                }

            resolved_entries.append(
                {
                    "hubfile": hubfile,
                    "source_dataset": source_dataset,
                    "source_doi": source_doi,
                    "source_path": source_path,
                }
            )
        return resolved_entries, None

    def _clone_feature_model_metadata(self, source_hubfile, target_filename: str):
        source_fm = getattr(source_hubfile, "feature_model", None)
        source_meta = getattr(source_fm, "fm_meta_data", None)

        if source_meta is not None:
            publication_type = _coerce_publication_type(getattr(source_meta, "publication_type", None))
            fmmetadata = self.fmmetadata_repository.create(
                commit=False,
                uvl_filename=target_filename,
                title=getattr(source_meta, "title", None) or target_filename,
                description=getattr(source_meta, "description", None) or "",
                publication_type=publication_type or PublicationType.NONE,
                publication_doi=getattr(source_meta, "publication_doi", None),
                tags=getattr(source_meta, "tags", None),
                uvl_version=getattr(source_meta, "uvl_version", None),
            )
            for src_author in getattr(source_meta, "authors", None) or []:
                author = self.author_repository.create(
                    commit=False,
                    fm_meta_data_id=fmmetadata.id,
                    name=src_author.name,
                    affiliation=getattr(src_author, "affiliation", None),
                    orcid=getattr(src_author, "orcid", None),
                )
                _append_if_missing(getattr(fmmetadata, "authors", None), author)
            return fmmetadata

        return self.fmmetadata_repository.create(
            commit=False,
            uvl_filename=target_filename,
            title=target_filename,
            description="",
            publication_type=PublicationType.NONE,
        )

    def create_curated_dataset(self, current_user, metadata, selected_model_ids, session_store=None) -> dict:
        """Create an independent curated dataset from selected published models and publish it."""
        if current_user is None or getattr(current_user, "id", None) is None:
            return {"status": "error", "code": 400, "message": "Authenticated user is required"}

        dsmetadata_kwargs, extra_authors, metadata_error = _extract_curated_metadata(metadata)
        if metadata_error:
            return {"status": "error", "code": 400, "message": metadata_error}

        normalized_ids, selection_error = _normalize_selected_model_ids(selected_model_ids)
        if selection_error:
            return {"status": "error", "code": 400, "message": selection_error}

        resolved_entries, validation_error = self._validate_curated_selection(normalized_ids)
        if validation_error:
            return validation_error

        dest_dir = None
        try:
            dsmetadata = self.dsmetadata_repository.create(commit=False, **dsmetadata_kwargs)
            main_author = _build_main_author(current_user)
            for author_data in [main_author] + extra_authors:
                author = self.author_repository.create(commit=False, ds_meta_data_id=dsmetadata.id, **author_data)
                _append_if_missing(getattr(dsmetadata, "authors", None), author)

            dataset = self.create(commit=False, user_id=current_user.id, ds_meta_data_id=dsmetadata.id)
            if getattr(dataset, "ds_meta_data", None) is None:
                dataset.ds_meta_data = dsmetadata

            dest_dir = self._dataset_uploads_dir(current_user.id, dataset.id)
            os.makedirs(dest_dir, exist_ok=True)

            used_names: set[str] = set()
            for entry in resolved_entries:
                source_hubfile = entry["hubfile"]
                source_dataset = entry["source_dataset"]
                source_doi = entry["source_doi"]
                source_path = entry["source_path"]

                target_filename = _disambiguate_filename(source_hubfile.name, used_names)
                used_names.add(target_filename)
                dest_path = os.path.join(dest_dir, target_filename)
                shutil.copy2(source_path, dest_path)

                checksum, size = calculate_checksum_and_size(dest_path)
                fmmetadata = self._clone_feature_model_metadata(source_hubfile, target_filename)
                fm = self.feature_model_repository.create(
                    commit=False, data_set_id=dataset.id, fm_meta_data_id=fmmetadata.id
                )
                if getattr(fm, "fm_meta_data", None) is None:
                    fm.fm_meta_data = fmmetadata
                _append_if_missing(getattr(dataset, "feature_models", None), fm)

                curated_file = self.hubfilerepository.create(
                    commit=False,
                    name=target_filename,
                    checksum=checksum,
                    size=size,
                    feature_model_id=fm.id,
                    source_dataset_id=source_dataset.id,
                    source_doi=source_doi,
                )
                _append_if_missing(getattr(fm, "files", None), curated_file)

            self.repository.session.commit()
        except Exception as exc:
            logger.exception("Exception while creating curated dataset locally: %s", exc)
            self.repository.session.rollback()
            if dest_dir and os.path.isdir(dest_dir):
                shutil.rmtree(dest_dir, ignore_errors=True)
            return {"status": "error", "code": 500, "message": str(exc)}

        publish_result = self._publish_dataset_to_zenodo(dataset, current_user)
        if publish_result["status"] != "ok":
            return {
                "status": "partial",
                "code": 200,
                "message": publish_result["message"],
                "dataset": dataset,
                "dataset_id": dataset.id,
                "doi": None,
            }

        target_session = session_store if session_store is not None else (session if has_request_context() else None)
        if target_session is not None:
            ModelSelectionService(self.hubfilerepository).clear_selection(target_session)

        return {
            "status": "ok",
            "code": 200,
            "message": "Curated dataset created and published successfully",
            "dataset": dataset,
            "dataset_id": dataset.id,
            "doi": publish_result["doi"],
        }

    def upload_dataset(self, form, current_user) -> dict:
        """End-to-end dataset upload: persist locally, push to Zenodo, clean up.

        Returns a result dict with ``status`` ("ok" | "partial" | "error") and a
        ``message`` summarising what happened. The route layer only needs to
        translate that into a JSON response — none of this orchestration
        belongs in a request handler.
        """
        # ── Persist locally ─────────────────────────────────────────────
        try:
            dataset = self.create_from_form(form=form, current_user=current_user)
            logger.info("Created dataset: %s", dataset)
            self.move_feature_models(dataset)
        except Exception as exc:
            logger.exception("Exception while creating dataset locally: %s", exc)
            return {"status": "error", "code": 400, "message": str(exc)}

        # ── Push to Zenodo (best-effort: failure here is "partial") ─────
        publish_result = self._publish_dataset_to_zenodo(dataset, current_user)
        if publish_result["status"] != "ok":
            return {"status": "partial", "code": 200, "message": publish_result["message"]}

        # ── Clean up the user's temp folder ─────────────────────────────
        temp_path = current_user.temp_folder()
        if os.path.isdir(temp_path):
            shutil.rmtree(temp_path)

        return {"status": "ok", "code": 200, "message": "Everything works!"}

    def build_download_archive(self, dataset: DataSet) -> tuple[str, str]:
        """Zip the dataset's uploaded files and return ``(zip_path, filename)``.

        ``zip_path`` lives under a fresh tempdir; the caller is responsible for
        sending it (usually via ``send_from_directory``) — Linux keeps the
        inode alive until the response stream drains, so the tempdir can be
        left to OS cleanup.
        """
        import tempfile
        from zipfile import ZipFile

        working_dir = os.getenv("WORKING_DIR", "")
        source_dir = os.path.join(working_dir, "uploads", f"user_{dataset.user_id}", f"dataset_{dataset.id}")
        tmp_dir = tempfile.mkdtemp()
        zip_name = f"dataset_{dataset.id}.zip"
        zip_path = os.path.join(tmp_dir, zip_name)

        with ZipFile(zip_path, "w") as zipf:
            for subdir, _dirs, files in os.walk(source_dir):
                for filename in files:
                    full_path = os.path.join(subdir, filename)
                    relative_path = os.path.relpath(full_path, source_dir)
                    zipf.write(full_path, arcname=os.path.join(zip_name[:-4], relative_path))

        return tmp_dir, zip_name

    def get_uvlhub_doi(self, dataset: DataSet) -> str:
        domain = os.getenv("DOMAIN", "localhost").strip().rstrip("/")
        if not domain:
            domain = "localhost"
        if domain.startswith(("http://", "https://")):
            return f"{domain}/doi/{dataset.ds_meta_data.dataset_doi}"

        scheme = "http"
        if has_request_context():
            forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
            if request.is_secure or forwarded_proto == "https":
                scheme = "https"
        elif os.getenv("FLASK_ENV") == "production" and not domain.startswith(("localhost", "127.0.0.1")):
            scheme = "https"

        return f"{scheme}://{domain}/doi/{dataset.ds_meta_data.dataset_doi}"


class AuthorService(BaseService):
    def __init__(self):
        super().__init__(AuthorRepository())


class DSDownloadRecordService(BaseService):
    def __init__(self):
        super().__init__(DSDownloadRecordRepository())

    def record_download(self, user, dataset_id: int, cookie: str) -> None:
        """Record a download once per (user/anonymous, dataset, cookie) tuple."""
        from datetime import datetime, timezone

        user_id = user.id if user.is_authenticated else None
        if self.repository.find_by_user_dataset_cookie(user_id, dataset_id, cookie):
            return
        self.create(
            user_id=user_id,
            dataset_id=dataset_id,
            download_date=datetime.now(timezone.utc),
            download_cookie=cookie,
        )


class DSMetaDataService(BaseService):
    def __init__(self):
        super().__init__(DSMetaDataRepository())

    def update(self, id, **kwargs):
        return self.repository.update(id, **kwargs)

    def filter_by_doi(self, doi: str) -> Optional[DSMetaData]:
        return self.repository.filter_by_doi(doi)


class DSViewRecordService(BaseService):
    def __init__(self):
        super().__init__(DSViewRecordRepository())

    def the_record_exists(self, dataset: DataSet, user_cookie: str):
        return self.repository.the_record_exists(dataset, user_cookie)

    def create_new_record(self, dataset: DataSet, user_cookie: str) -> DSViewRecord:
        return self.repository.create_new_record(dataset, user_cookie)

    def create_cookie(self, dataset: DataSet) -> str:

        user_cookie = request.cookies.get("view_cookie")
        if not user_cookie:
            user_cookie = str(uuid.uuid4())

        existing_record = self.the_record_exists(dataset=dataset, user_cookie=user_cookie)

        if not existing_record:
            self.create_new_record(dataset=dataset, user_cookie=user_cookie)

        return user_cookie


class DOIMappingService(BaseService):
    def __init__(self):
        super().__init__(DOIMappingRepository())

    def get_new_doi(self, old_doi: str) -> str:
        doi_mapping = self.repository.get_new_doi(old_doi)
        if doi_mapping:
            return doi_mapping.dataset_doi_new
        else:
            return None


class SizeService:

    def __init__(self):
        pass

    def get_human_readable_size(self, size: int) -> str:
        if size < 1024:
            return f"{size} bytes"
        elif size < 1024**2:
            return f"{round(size / 1024, 2)} KB"
        elif size < 1024**3:
            return f"{round(size / (1024 ** 2), 2)} MB"
        else:
            return f"{round(size / (1024 ** 3), 2)} GB"


class ModelSelectionService:
    """Manage lightweight per-session selection of published hubfile models."""

    def __init__(self, hubfile_repository: Optional[HubfileRepository] = None):
        self.hubfile_repository = hubfile_repository or HubfileRepository()

    def get_selected_ids(self, session_store) -> list[int]:
        """Return deduplicated integer model IDs stored in session without mutating it."""
        raw = session_store.get(SELECTED_MODELS_SESSION_KEY, [])
        if not isinstance(raw, (list, tuple, set)):
            return []

        selected_ids: list[int] = []
        seen: set[int] = set()
        for item in raw:
            if isinstance(item, bool):
                continue
            if isinstance(item, int):
                hubfile_id = item
            elif isinstance(item, str):
                try:
                    hubfile_id = int(item)
                except ValueError:
                    continue
            else:
                continue

            if hubfile_id not in seen:
                seen.add(hubfile_id)
                selected_ids.append(hubfile_id)

        return selected_ids

    def get_selection_summary(self, session_store) -> dict:
        """Build template context variables for the current model selection."""
        selected_ids = self.get_selected_ids(session_store)
        return {
            "selected_model_ids": selected_ids,
            "selected_models_count": len(selected_ids),
        }

    def is_published_hubfile(self, hubfile) -> bool:
        """Check whether a hubfile belongs to a published dataset (non-empty DOI)."""
        dataset = self.hubfile_repository.get_dataset_by_hubfile(hubfile)
        return bool(dataset and dataset.ds_meta_data and (dataset.ds_meta_data.dataset_doi or "").strip())

    def toggle_model(self, hubfile_id: int, session_store) -> dict:
        """Toggle a published hubfile ID in session; reject missing or unpublished models."""
        hubfile = self.hubfile_repository.get_by_id(hubfile_id)
        if hubfile is None:
            current_ids = self.get_selected_ids(session_store)
            return {
                "status": "error",
                "code": 404,
                "message": "Model not found",
                "hubfile_id": hubfile_id,
                "selected": False,
                "selected_ids": current_ids,
                "count": len(current_ids),
            }

        if not self.is_published_hubfile(hubfile):
            current_ids = self.get_selected_ids(session_store)
            return {
                "status": "error",
                "code": 400,
                "message": "Only models from published datasets can be selected",
                "hubfile_id": hubfile_id,
                "selected": False,
                "selected_ids": current_ids,
                "count": len(current_ids),
            }

        selected_ids = self.get_selected_ids(session_store)
        if hubfile_id in selected_ids:
            selected_ids = [item for item in selected_ids if item != hubfile_id]
            selected = False
        else:
            selected_ids.append(hubfile_id)
            selected = True

        session_store[SELECTED_MODELS_SESSION_KEY] = selected_ids
        if hasattr(session_store, "modified"):
            session_store.modified = True

        return {
            "status": "ok",
            "code": 200,
            "hubfile_id": hubfile_id,
            "selected": selected,
            "selected_ids": selected_ids,
            "count": len(selected_ids),
        }

    def clear_selection(self, session_store) -> dict:
        """Clear all selected model IDs from the session."""
        session_store.pop(SELECTED_MODELS_SESSION_KEY, None)
        if hasattr(session_store, "modified"):
            session_store.modified = True
        return {"status": "ok", "code": 200, "selected_ids": [], "count": 0}

    def get_selected_models(self, session_store) -> list[dict]:
        """Return display details for published models currently selected in session."""
        selected_models: list[dict] = []
        size_service = SizeService()

        for hubfile_id in self.get_selected_ids(session_store):
            hubfile = self.hubfile_repository.get_by_id(hubfile_id)
            if hubfile is None:
                continue

            source_dataset = self.hubfile_repository.get_dataset_by_hubfile(hubfile)
            source_meta = getattr(source_dataset, "ds_meta_data", None) if source_dataset else None
            source_doi = (getattr(source_meta, "dataset_doi", None) or "").strip()
            if not source_dataset or not source_doi:
                continue

            formatted_size = (
                hubfile.get_formatted_size()
                if callable(getattr(hubfile, "get_formatted_size", None))
                else size_service.get_human_readable_size(getattr(hubfile, "size", 0) or 0)
            )
            selected_models.append(
                {
                    "hubfile_id": hubfile.id,
                    "name": hubfile.name,
                    "formatted_size": formatted_size,
                    "source_dataset_id": getattr(source_dataset, "id", None),
                    "source_dataset_title": getattr(source_meta, "title", None) or source_doi,
                    "source_doi": source_doi,
                }
            )

        return selected_models
