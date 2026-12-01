"""Shared synthetic observation world for site/corridor tests."""

from __future__ import annotations

import contextlib
from typing import Any, Dict, Iterator, List, Optional
from unittest.mock import patch

try:
    from fake_es import FakeObservationES, trace_docs
except ImportError:  # pragma: no cover - when run as tests.<module>
    from tests.fake_es import FakeObservationES, trace_docs

from tracer_api import site_resolution, sites


CRIC = {
    "hosts": {
        "ps-a1.site-a.example": "SITE-A",
        "ps-a2.site-a.example": "SITE-A",
        "ps-b1.site-b.example": "SITE-B",
        "ps-x.site-x.example": "SITE-X",
    },
    "sites": {
        "SITE-A": {"institute": "Site A University", "description": "", "country": "United States"},
        "SITE-B": {"institute": "", "description": "Site B Lab", "country": "Switzerland"},
        "SITE-X": {"institute": "Site X", "description": "", "country": "Germany"},
    },
    "source": {"name": "test-cric"},
}
NO_OVERRIDES = {"hosts": {}, "ips": {}, "status": "loaded", "error": None}

A1 = "192.0.2.10"
A2_V6 = "2001:db8:0:0:0:0:0:a2"  # producer spelling: uncompressed, unpadded
B1 = "198.51.100.20"
B1_V6 = "2001:db8:0:0:0:0:0:b1"
FALLBACK_HOST_IP = "203.0.113.5"
FALLBACK_IP = "203.0.113.99"
RAW_RC_IP = "203.0.113.40"
X_IP = "203.0.113.77"

META_A1 = {"src_host": "ps-a1.site-a.example", "src_site": "SITE-A", "src_netsite": "SITE-A_NET", "src_rcsite": "SITE-A"}
META_A2 = {"src_host": "PS-A2.site-a.example", "src_netsite": "SITE-A_NET6"}  # mixed-case host, no rcsite
META_B1 = {"dest_host": "ps-b1.site-b.example", "dest_rcsite": "SITE-B"}
META_B1_V6 = {"dest_host": "ps-b1.site-b.example", "dest_rcsite": "SITE-B"}

ROUTE_MAJOR = "zzz-major"   # most traces, last in route-ID order
ROUTE_MINOR = "mmm-minor"   # same AS path as major, different router
ROUTE_GAP = "aaa-gap"       # first in route-ID order, fewest traces, incomplete

HOPS_MAJOR = [(1, "10.0.0.1", 64500, 1.0), (2, "10.0.1.1", 64501, 5.0), (3, B1, 64502, 9.5)]
HOPS_MINOR = [(1, "10.0.0.1", 64500, 1.1), (2, "10.0.1.2", 64501, 5.5), (3, B1, 64502, 9.9)]
HOPS_GAP = [(1, "10.0.0.1", 64500, 1.2), (4, "10.9.9.9", None, 30.0), (5, "10.9.9.10", 64999, 31.0)]


def _ts(minute: int) -> str:
    return f"2026-12-01T10:{minute:02d}:00.000Z"


def world_docs() -> List[Dict[str, Any]]:
    docs: List[Dict[str, Any]] = []
    meta = {**META_A1, **META_B1}
    minute = 0
    for i in range(5):
        docs += trace_docs(f"t-major-{i}", _ts(50 - i), A1, B1, HOPS_MAJOR, meta=meta, route_id=ROUTE_MAJOR)
    for i in range(3):
        docs += trace_docs(f"t-minor-{i}", _ts(30 - i), A1, B1, HOPS_MINOR, meta=meta, route_id=ROUTE_MINOR)
    for i in range(2):
        docs += trace_docs(
            f"t-gap-{i}", _ts(10 - i), A1, B1, HOPS_GAP, meta=meta, route_id=ROUTE_GAP, destination_reached=False
        )
    # Historical observation written before endpoint metadata existed.
    # Nanosecond precision, as Elasticsearch returns producer timestamps.
    docs += trace_docs("t-historical", "2026-12-01T10:01:00.123456789Z", A1, B1, HOPS_MAJOR, route_id=ROUTE_MAJOR)
    # IPv6 pair between the same sites.
    docs += trace_docs(
        "t-v6", _ts(40), A2_V6, B1_V6, [(1, "2001:db8::1", 64500, 2.0), (2, B1_V6, 64502, 8.0)],
        meta={**META_A2, **META_B1_V6},
    )
    # Host-fallback site (no CRIC, no raw site fields).
    docs += trace_docs("t-host-fallback", _ts(20), FALLBACK_HOST_IP, B1, HOPS_MAJOR,
                       meta={"src_host": "psonar9.lab.example", **META_B1})
    # IP-fallback site (no metadata at all).
    docs += trace_docs("t-ip-fallback", _ts(21), FALLBACK_IP, B1, HOPS_MAJOR)
    # Raw rcsite-only site.
    docs += trace_docs("t-raw-rc", _ts(22), RAW_RC_IP, B1, HOPS_MAJOR,
                       meta={"src_host": "other.raw.example", "src_rcsite": "RAW-RC", **META_B1})
    # Claims SITE-A in raw rcsite, but CRIC maps its host to SITE-X.
    docs += trace_docs("t-x", _ts(23), X_IP, B1, HOPS_MAJOR,
                       meta={"src_host": "ps-x.site-x.example", "src_rcsite": "SITE-A", **META_B1})
    return docs


@contextlib.contextmanager
def site_world(
    docs: Optional[List[Dict[str, Any]]] = None,
    overrides: Optional[Dict[str, Any]] = None,
) -> Iterator[FakeObservationES]:
    es = FakeObservationES(world_docs() if docs is None else docs)
    override_bundle = overrides or NO_OVERRIDES
    sites.DIRECTORY_CACHE.clear()
    site_resolution.RESOLUTION_CACHE.clear()
    with patch("tracer_api.sites.load_cric_bundle", return_value=CRIC), patch(
        "tracer_api.sites.load_override_bundle", return_value=override_bundle
    ), patch("tracer_api.site_resolution.load_cric_bundle", return_value=CRIC), patch(
        "tracer_api.site_resolution.load_override_bundle", return_value=override_bundle
    ):
        try:
            yield es
        finally:
            sites.DIRECTORY_CACHE.clear()
            site_resolution.RESOLUTION_CACHE.clear()


def override(site_id: str, **extra: Any) -> Dict[str, Any]:
    entry = {
        "site_id": site_id,
        "site_name": extra.get("site_name"),
        "reason": "verified with site admins",
        "reviewed_by": "test reviewer",
        "reviewed_at": "2026-12-01",
        "reference": None,
    }
    return entry
