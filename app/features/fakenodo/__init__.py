from secrets import randbelow, token_urlsafe

from flask import Flask
from splent_framework.blueprints.base_blueprint import BaseBlueprint

fakenodo_bp = BaseBlueprint("fakenodo", __name__, url_prefix="/fakenodo", template_folder="templates")

PRE_API_URL = "http://127.0.0.1:80/fakenodo/api/deposit/depositions"
PRE_API_AUTHORIZATION = f"Bearer {token_urlsafe(32)}"


def init_feature(app: Flask) -> None:
    if app.config.get("FAKENODO_PRE_ENABLED"):
        from app.features.fakenodo.services import fakenodo_service

        # PRE keeps published dataset metadata in MariaDB after a process restart.
        first_id = 10_000_000 + randbelow(1_500_000_000)
        fakenodo_service.next_id = first_id
        fakenodo_service.next_concept_id = first_id
        fakenodo_service.next_doi_id = first_id
