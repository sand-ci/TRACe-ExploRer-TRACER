from __future__ import annotations

import os
from dataclasses import dataclass

from elasticsearch import Elasticsearch


@dataclass(frozen=True)
class ElasticsearchConfig:
    url: str
    index: str
    api_key: str | None = None
    username: str | None = None
    password: str | None = None
    verify_certs: bool = True
    ca_certs: str | None = None
    request_timeout: int = 60

    @classmethod
    def from_env(cls, index_override: str | None = None) -> "ElasticsearchConfig":
        url = os.getenv("TRACER_ES_URL")
        if not url:
            raise RuntimeError("TRACER_ES_URL is required")

        verify = os.getenv("TRACER_ES_VERIFY_CERTS", "true").strip().lower()
        verify_certs = verify not in {"0", "false", "no", "off"}

        return cls(
            url=url,
            index=index_override or os.getenv("TRACER_ES_INDEX", "ps_trace-*"),
            api_key=os.getenv("TRACER_ES_API_KEY") or None,
            username=os.getenv("TRACER_ES_USER") or None,
            password=os.getenv("TRACER_ES_PASSWORD") or None,
            verify_certs=verify_certs,
            ca_certs=os.getenv("TRACER_ES_CA_CERTS") or None,
            request_timeout=int(os.getenv("TRACER_ES_REQUEST_TIMEOUT", "60")),
        )


def build_client(config: ElasticsearchConfig) -> Elasticsearch:
    kwargs: dict[str, object] = {
        "verify_certs": config.verify_certs,
        "request_timeout": config.request_timeout,
    }
    if config.ca_certs:
        kwargs["ca_certs"] = config.ca_certs

    if config.api_key:
        kwargs["api_key"] = config.api_key
    elif config.username:
        if not config.password:
            raise RuntimeError("TRACER_ES_PASSWORD is required when TRACER_ES_USER is set")
        kwargs["basic_auth"] = (config.username, config.password)

    return Elasticsearch(config.url, **kwargs)
