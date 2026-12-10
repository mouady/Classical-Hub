import re
from datetime import date, datetime, time, timedelta

import unidecode
from splent_framework.repositories.BaseRepository import BaseRepository
from sqlalchemy import Integer, and_, cast, func, or_, select
from sqlalchemy.orm import aliased

from app.features.dataset.models import Author, DataSet, DSMetaData, DSMetrics, PublicationType
from app.features.featuremodel.models import FeatureModel, FMMetaData
from app.features.musicxml.models import MusicXMLScore


class ExploreRepository(BaseRepository):
    def __init__(self):
        super().__init__(DataSet)

    def filter(
        self,
        query="",
        sorting="newest",
        publication_type="any",
        tags=None,
        dataset_type="any",
        author="",
        date_from=None,
        date_to=None,
        min_models=None,
        max_models=None,
        min_features=None,
        max_features=None,
        **kwargs,
    ):
        tags = tags or []
        # Normalize and remove unwanted characters
        normalized_query = unidecode.unidecode(query or "").lower()
        cleaned_query = re.sub(r'[,.":\'()\[\]^;!¡¿?]', "", normalized_query)

        filters = []
        for word in cleaned_query.split():
            filters.append(DSMetaData.title.ilike(f"%{word}%"))
            filters.append(DSMetaData.description.ilike(f"%{word}%"))
            filters.append(Author.name.ilike(f"%{word}%"))
            filters.append(Author.affiliation.ilike(f"%{word}%"))
            filters.append(Author.orcid.ilike(f"%{word}%"))
            filters.append(FMMetaData.uvl_filename.ilike(f"%{word}%"))
            filters.append(FMMetaData.title.ilike(f"%{word}%"))
            filters.append(FMMetaData.description.ilike(f"%{word}%"))
            filters.append(FMMetaData.publication_doi.ilike(f"%{word}%"))
            filters.append(FMMetaData.tags.ilike(f"%{word}%"))
            filters.append(MusicXMLScore.filename.ilike(f"%{word}%"))
            filters.append(MusicXMLScore.work_title.ilike(f"%{word}%"))
            filters.append(MusicXMLScore.composer.ilike(f"%{word}%"))
            filters.append(MusicXMLScore.key_signature.ilike(f"%{word}%"))
            filters.append(DSMetaData.tags.ilike(f"%{word}%"))

        datasets = (
            self.model.query.join(DataSet.ds_meta_data)
            .outerjoin(DSMetaData.authors)
            .outerjoin(DataSet.feature_models)
            .outerjoin(FeatureModel.fm_meta_data)
            .outerjoin(DataSet.musicxml_scores)
            .filter(DSMetaData.dataset_doi.isnot(None))  # Exclude datasets with empty dataset_doi
            .filter(or_(FeatureModel.id.isnot(None), MusicXMLScore.id.isnot(None)))
        )

        if filters:
            datasets = datasets.filter(or_(*filters))

        if dataset_type and dataset_type != "any":
            datasets = datasets.filter(DataSet.dataset_type == dataset_type.strip().lower())

        if publication_type != "any":
            matching_type = None
            for member in PublicationType:
                if member.value.lower() == publication_type:
                    matching_type = member
                    break

            if matching_type is not None:
                datasets = datasets.filter(DSMetaData.publication_type == matching_type.name)

        if tags:
            datasets = datasets.filter(or_(*(DSMetaData.tags.ilike(f"%{tag}%") for tag in tags)))

        if author:
            pattern = f"%{author}%"
            datasets = datasets.filter(
                DSMetaData.authors.any(
                    or_(Author.name.ilike(pattern), Author.affiliation.ilike(pattern), Author.orcid.ilike(pattern))
                )
            )

        if date_from is not None:
            datasets = datasets.filter(DataSet.created_at >= datetime.combine(date_from, time.min))

        if date_to is not None:
            if date_to < date.max:
                datasets = datasets.filter(DataSet.created_at < datetime.combine(date_to + timedelta(days=1), time.min))
            else:
                datasets = datasets.filter(DataSet.created_at <= datetime.combine(date_to, time.max))

        if min_models is not None or max_models is not None:
            counted_model = aliased(FeatureModel)
            counted_score = aliased(MusicXMLScore)
            model_count = (
                select(func.count(counted_model.id))
                .where(counted_model.data_set_id == DataSet.id)
                .correlate(DataSet)
                .scalar_subquery()
                + select(func.count(counted_score.id))
                .where(counted_score.data_set_id == DataSet.id)
                .correlate(DataSet)
                .scalar_subquery()
            )
            if min_models is not None:
                datasets = datasets.filter(model_count >= min_models)
            if max_models is not None:
                datasets = datasets.filter(model_count <= max_models)

        if min_features is not None or max_features is not None:
            number_of_features = cast(DSMetrics.number_of_features, Integer)
            feature_conditions = [
                DSMetrics.number_of_features.isnot(None),
                DSMetrics.number_of_features != "",
            ]
            if min_features is not None:
                feature_conditions.append(number_of_features >= min_features)
            if max_features is not None:
                feature_conditions.append(number_of_features <= max_features)
            datasets = datasets.filter(DSMetaData.ds_metrics.has(and_(*feature_conditions)))

        datasets = datasets.distinct()

        # Order by created_at
        if sorting == "oldest":
            datasets = datasets.order_by(self.model.created_at.asc())
        else:
            datasets = datasets.order_by(self.model.created_at.desc())

        return datasets.all()
