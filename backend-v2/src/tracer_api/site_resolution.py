"""Authoritative site identity -> endpoint IP set resolution.

Every site-aware query (directory-backed corridors, topology, ASN topology,
routes, traces, corridor summary) uses this module so that one site_id always
means the same endpoint set for a given window:

    site identity -> endpoint IP set for the requested window
                  -> existing bounded trace/topology machinery

Resolution has two phases:

1. candidate scan: endpoint profiles matching a superset prefilter for every
   identity source that could yield ``site_id``;
2. identity scan: *all* profiles for the candidate IPs, including historical
   observations written before endpoint metadata existed. Profiles are merged
   by IP exactly as ``/api/v2/sites`` merges them, re-normalized, and only IPs
   whose merged identity equals ``site_id`` are kept.

Downstream queries filter on the raw ``src``/``dest`` keyword values of the
resolved IPs, so old metadata-less observations for those IPs are recovered.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .endpoints import direction_fields, scan_endpoint_profiles_detailed
from .sites import (
    IDENTITY_SOURCE_RANK,
    endpoint_public,
    load_cric_bundle,
    load_override_bundle,
    normalize_endpoint_site,
    site_candidate_filter,
)
from .ttl_cache import TTLCache


RESOLUTION_SCAN_LIMIT = 2000
MAX_RESOLVED_IPS = 500
RESOLUTION_CACHE = TTLCache(ttl_seconds=60, max_entries=512)


def _identity_scan_filters(ip_field: str, ips: List[str]) -> List[Dict[str, Any]]:
    return [{"terms": {ip_field: sorted(set(ips))}}]


def identify_endpoint_ips(
    es,
    *,
    index: str,
    start: str,
    end: str,
    direction: str,
    ips: List[str],
    ipv6: Optional[bool] = None,
    scan_limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Merged-by-IP identity for an explicit set of endpoint IPs.

    Each IP normally has one to three metadata variants, so the default
    per-batch profile cap scales with the batch size.

    Returns ``{"identities": {ip: (identity, profile)}, "diagnostics": {...}}``.
    """
    fields = direction_fields(direction)
    unique = sorted({str(ip) for ip in ips if ip})
    if not unique:
        return {"identities": {}, "diagnostics": {"profiles_scanned": 0, "scan_truncated": False, "batches": 0}}

    cric = load_cric_bundle()
    overrides = load_override_bundle()
    identities: Dict[str, Any] = {}
    scanned = 0
    truncated = False
    batches = 0
    took = 0
    batch_size = 1000
    for offset in range(0, len(unique), batch_size):
        batch = unique[offset:offset + batch_size]
        profiles, diag = scan_endpoint_profiles_detailed(
            es,
            index=index,
            start=start,
            end=end,
            direction=direction,
            ipv6=ipv6,
            extra_filters=_identity_scan_filters(fields["ip"], batch),
            scan_limit=scan_limit or max(RESOLUTION_SCAN_LIMIT, 4 * len(batch) + 100),
        )
        batches += 1
        scanned += diag["profiles_scanned"]
        truncated = truncated or diag["scan_truncated"]
        took += diag["elasticsearch_took_ms"]
        for profile in profiles:
            try:
                identity = normalize_endpoint_site(profile, cric=cric, overrides=overrides)
            except ValueError:
                continue
            identities[profile["ip"]] = (identity, profile)

    return {
        "identities": identities,
        "diagnostics": {
            "profiles_scanned": scanned,
            "scan_truncated": truncated,
            "batches": batches,
            "elasticsearch_took_ms": took,
        },
    }


def _resolve_uncached(
    es,
    *,
    index: str,
    start: str,
    end: str,
    site_id: str,
    direction: str,
    ipv6: Optional[bool],
) -> Dict[str, Any]:
    candidates, candidate_diag = scan_endpoint_profiles_detailed(
        es,
        index=index,
        start=start,
        end=end,
        direction=direction,
        ipv6=ipv6,
        extra_filters=[site_candidate_filter(direction, site_id)],
        scan_limit=RESOLUTION_SCAN_LIMIT,
    )
    candidate_ips = sorted({row["ip"] for row in candidates})

    identified = identify_endpoint_ips(
        es,
        index=index,
        start=start,
        end=end,
        direction=direction,
        ips=candidate_ips,
        ipv6=ipv6,
    )

    endpoints: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    best: Optional[Dict[str, Any]] = None
    sources_seen = set()
    for ip in candidate_ips:
        pair = identified["identities"].get(ip)
        if pair is None:
            continue
        identity, profile = pair
        if identity["site_id"] != site_id:
            excluded.append({"ip": ip, "site_id": identity["site_id"], "identity_source": identity["identity_source"]})
            continue
        endpoints.append(endpoint_public(identity, profile))
        sources_seen.add(identity["identity_source"])
        if best is None or identity["identity_rank"] > best["identity_rank"]:
            best = identity

    endpoints.sort(key=lambda row: (-row["trace_count"], str(row["host"] or ""), str(row["ip"])))
    ips_truncated = len(endpoints) > MAX_RESOLVED_IPS
    if ips_truncated:
        endpoints = endpoints[:MAX_RESOLVED_IPS]

    return {
        "site_id": site_id,
        "direction": direction,
        "resolved": bool(endpoints),
        "site_name": best["site_name"] if best else None,
        "identity_source": best["identity_source"] if best else None,
        "identity_sources_seen": sorted(sources_seen, key=lambda s: -IDENTITY_SOURCE_RANK.get(s, 0)),
        "cric": best["cric"] if best else None,
        "ips": [row["ip"] for row in endpoints],
        "hosts": sorted({row["host"] for row in endpoints if row["host"]}),
        "address_families": sorted({row["address_family"] for row in endpoints if row["address_family"]}),
        "endpoints": endpoints,
        "diagnostics": {
            "candidate_ips": len(candidate_ips),
            "candidate_scan_truncated": candidate_diag["scan_truncated"],
            "identity_scan_truncated": identified["diagnostics"]["scan_truncated"],
            "excluded_candidates": excluded[:20],
            "excluded_candidate_count": len(excluded),
            "max_resolved_ips": MAX_RESOLVED_IPS,
            "resolved_ips_truncated": ips_truncated,
            "scan_truncated": bool(
                candidate_diag["scan_truncated"]
                or identified["diagnostics"]["scan_truncated"]
                or ips_truncated
            ),
            "elasticsearch_took_ms": candidate_diag["elasticsearch_took_ms"]
            + identified["diagnostics"].get("elasticsearch_took_ms", 0),
        },
    }


def resolve_site(
    es,
    *,
    index: str,
    start: str,
    end: str,
    site_id: str,
    direction: str,
    ipv6: Optional[bool] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Resolve ``site_id`` to its endpoint IP set for the requested window.

    A site does not need to appear in the recent directory: resolution always
    runs against the caller's actual investigation window.
    """
    site_id = (site_id or "").strip()
    if not site_id:
        raise ValueError("site identifier must be non-empty")
    if len(site_id) > 253:
        raise ValueError("site identifier is too long")
    direction_fields(direction)

    def compute() -> Dict[str, Any]:
        return _resolve_uncached(
            es, index=index, start=start, end=end, site_id=site_id, direction=direction, ipv6=ipv6
        )

    if not use_cache:
        result = compute()
        return {**result, "cache": {"hit": False, "age_seconds": 0.0, "ttl_seconds": None}}
    result, cache_info = RESOLUTION_CACHE.get_or_compute(
        (index, start, end, site_id, direction, ipv6), compute
    )
    return {**result, "cache": cache_info}


def resolution_summary(resolution: Dict[str, Any]) -> Dict[str, Any]:
    """Public echo of a resolution for API responses."""
    return {
        "site_id": resolution["site_id"],
        "direction": resolution["direction"],
        "resolved": resolution["resolved"],
        "site_name": resolution["site_name"],
        "identity_source": resolution["identity_source"],
        "identity_sources_seen": resolution["identity_sources_seen"],
        "cric": resolution["cric"],
        "hosts": resolution["hosts"],
        "ips": resolution["ips"],
        "ips_canonical": sorted({row["ip_canonical"] for row in resolution["endpoints"] if row.get("ip_canonical")}),
        "address_families": resolution["address_families"],
        "endpoints": resolution["endpoints"],
        "diagnostics": resolution["diagnostics"],
        "cache": resolution.get("cache"),
    }
