from datetime import date, datetime

from splent_framework.services.BaseService import BaseService

from app.features.explore.repositories import ExploreRepository


def parse_tags(value):
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        return []
    return [tag.strip() for tag in value if isinstance(tag, str) and tag.strip()]


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def parse_count(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value.isdigit():
            return None
    if not isinstance(value, (int, str)):
        return None
    count = int(value)
    return count if count >= 0 else None


def parse_text(value):
    return value.strip() if isinstance(value, str) else ""


class ExploreService(BaseService):
    def __init__(self):
        super().__init__(ExploreRepository())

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
        return self.repository.filter(
            parse_text(query),
            parse_text(sorting).lower() or "newest",
            parse_text(publication_type).lower() or "any",
            parse_tags(tags),
            dataset_type=parse_text(dataset_type).lower() or "any",
            author=parse_text(author),
            date_from=parse_date(date_from),
            date_to=parse_date(date_to),
            min_models=parse_count(min_models),
            max_models=parse_count(max_models),
            min_features=parse_count(min_features),
            max_features=parse_count(max_features),
            **kwargs,
        )
