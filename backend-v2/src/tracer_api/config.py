from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Settings:
    es_url: str
    es_index_raw: str = "ps_trace-*"
    es_index_edges: str = "tracer-edge-observations"
    es_index_rollup: str = "tracer-edges-1m"
    es_index_asn: str = "ps_asns"
    es_api_key: Optional[str] = None
    es_user: Optional[str] = None
    es_password: Optional[str] = None
    es_verify_certs: bool = True
    es_ca_certs: Optional[str] = None
    topology_composite_page_size: int = 10000
    asn_composite_page_size: int = 1000
    health_snapshot_path: str = "/var/lib/tracer/tracer-health.json"
    health_snapshot_max_age_seconds: float = 660.0

    @classmethod
    def from_env(cls) -> "Settings":
        url = os.getenv("TRACER_ES_URL")
        if not url:
            raise RuntimeError("TRACER_ES_URL is required")
        verify = os.getenv("TRACER_ES_VERIFY_CERTS", "true").strip().lower()

        # PR #122 introduced a single composite page-size knob for measurement.
        # Keep it as a compatibility fallback, but production defaults are now
        # query-shape specific based on the fixed-window 24h benchmark.
        legacy_page_size = os.getenv("TRACER_COMPOSITE_PAGE_SIZE")
        topology_page_size = int(
            os.getenv(
                "TRACER_TOPOLOGY_COMPOSITE_PAGE_SIZE",
                legacy_page_size or "10000",
            )
        )
        asn_page_size = int(
            os.getenv(
                "TRACER_ASN_COMPOSITE_PAGE_SIZE",
                legacy_page_size or "1000",
            )
        )
        for name, value in (
            ("TRACER_TOPOLOGY_COMPOSITE_PAGE_SIZE", topology_page_size),
            ("TRACER_ASN_COMPOSITE_PAGE_SIZE", asn_page_size),
        ):
            if not 100 <= value <= 10000:
                raise RuntimeError(f"{name} must be between 100 and 10000")

        return cls(
            es_url=url,
            es_index_raw=os.getenv("TRACER_ES_INDEX", "ps_trace-*"),
            es_index_edges=os.getenv("TRACER_ES_EDGE_INDEX", "tracer-edge-observations"),
            es_index_rollup=os.getenv("TRACER_ES_ROLLUP_INDEX", "tracer-edges-1m"),
            es_index_asn=os.getenv("TRACER_ES_ASN_INDEX", "ps_asns"),
            es_api_key=os.getenv("TRACER_ES_API_KEY") or None,
            es_user=os.getenv("TRACER_ES_USER") or None,
            es_password=os.getenv("TRACER_ES_PASSWORD") or None,
            es_verify_certs=verify not in {"0", "false", "no", "off"},
            es_ca_certs=os.getenv("TRACER_ES_CA_CERTS") or None,
            topology_composite_page_size=topology_page_size,
            asn_composite_page_size=asn_page_size,
            health_snapshot_path=os.getenv(
                "TRACER_HEALTH_SNAPSHOT",
                "/var/lib/tracer/tracer-health.json",
            ),
            health_snapshot_max_age_seconds=float(
                os.getenv("TRACER_HEALTH_MAX_AGE_SECONDS", "660")
            ),
        )
