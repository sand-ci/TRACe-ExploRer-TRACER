from __future__ import annotations

from typing import Any, Dict

from elasticsearch import Elasticsearch

from .config import Settings


def build_client(settings: Settings) -> Elasticsearch:
    kwargs: Dict[str, Any] = {
        "verify_certs": settings.es_verify_certs,
        "request_timeout": 60,
    }
    if settings.es_ca_certs:
        kwargs["ca_certs"] = settings.es_ca_certs
    if settings.es_api_key:
        kwargs["api_key"] = settings.es_api_key
    elif settings.es_user:
        if not settings.es_password:
            raise RuntimeError("TRACER_ES_PASSWORD is required when TRACER_ES_USER is set")
        kwargs["basic_auth"] = (settings.es_user, settings.es_password)
    return Elasticsearch(settings.es_url, **kwargs)
