import os
from secrets import randbelow, token_urlsafe

from flask import Flask
from splent_framework.blueprints.base_blueprint import BaseBlueprint

fakenodo_bp = BaseBlueprint("fakenodo", __name__, url_prefix="/fakenodo", template_folder="templates")

DEFAULT_PRE_PORT = "10000"
PRE_API_AUTHORIZATION = f"Bearer {token_urlsafe(32)}"


def get_pre_api_url() -> str:
    port = os.getenv("PORT", DEFAULT_PRE_PORT).strip() or DEFAULT_PRE_PORT
    return f"http://127.0.0.1:{port}/fakenodo/api/deposit/depositions"


PRE_API_URL = get_pre_api_url()


def init_feature(app: Flask) -> None:
    if app.config.get("FAKENODO_PRE_ENABLED"):
        from app.features.fakenodo.services import fakenodo_service

        # PRE keeps published dataset metadata in MariaDB after a process restart.
        first_id = 10_000_000 + randbelow(1_500_000_000)
        fakenodo_service.next_id = first_id
        fakenodo_service.next_concept_id = first_id
        fakenodo_service.next_doi_id = first_id
