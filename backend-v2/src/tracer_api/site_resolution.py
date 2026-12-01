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

A side can instead be selected by **netsite**: the producer's raw network-site
label (for example ``AGLT2_UM``), which is how ps-triage names corridors. A
netsite is narrower than, and contained in, one normalized site; it resolves
to exactly the endpoints whose merged identity carries that netsite
(case-insensitive), and the parent site is reported for provenance.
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


def netsite_candidate_filter(direction: str, netsite: str) -> Dict[str, Any]:
    """Prefilter for endpoints whose raw netsite equals ``netsite`` (any case)."""
    field = direction_fields(direction)["netsite"]
    return {"term": {field: {"value": netsite, "case_insensitive": True}}}


def _resolve_uncached(
    es,
    *,
    index: str,
    start: str,
    end: str,
    direction: str,
    ipv6: Optional[bool],
    site_id: Optional[str] = None,
    netsite: Optional[str] = None,
) -> Dict[str, Any]:
    if netsite is not None:
        candidate_filter = netsite_candidate_filter(direction, netsite)
        wanted = netsite.lower()

        def keep(identity: Dict[str, Any]) -> bool:
            return str(identity.get("netsite") or "").lower() == wanted
    else:
        candidate_filter = site_candidate_filter(direction, site_id)

        def keep(identity: Dict[str, Any]) -> bool:
            return identity["site_id"] == site_id

    candidates, candidate_diag = scan_endpoint_profiles_detailed(
        es,
        index=index,
        start=start,
        end=end,
        direction=direction,
        ipv6=ipv6,
        extra_filters=[candidate_filter],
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
    parent_sites = set()
    netsites_matched = set()
    for ip in candidate_ips:
        pair = identified["identities"].get(ip)
        if pair is None:
            continue
        identity, profile = pair
        if not keep(identity):
            row = {"ip": ip, "site_id": identity["site_id"], "identity_source": identity["identity_source"]}
            if netsite is not None:
                row["netsite"] = identity.get("netsite")
            excluded.append(row)
            continue
        endpoints.append(endpoint_public(identity, profile))
        sources_seen.add(identity["identity_source"])
        parent_sites.add(identity["site_id"])
        if identity.get("netsite"):
            netsites_matched.add(identity["netsite"])
        if best is None or identity["identity_rank"] > best["identity_rank"]:
            best = identity

    endpoints.sort(key=lambda row: (-row["trace_count"], str(row["host"] or ""), str(row["ip"])))
    ips_truncated = len(endpoints) > MAX_RESOLVED_IPS
    if ips_truncated:
        endpoints = endpoints[:MAX_RESOLVED_IPS]

    named = best
    if netsite is not None:
        # A netsite usually lies inside one normalized site, but producers can
        # reuse one label across sites (e.g. RO-NIPNE-LHCONE_1). Name a parent
        # only when it is unique; parent_site_ids always lists every parent and
        # each endpoint keeps its own site_id.
        resolved_site_id = next(iter(parent_sites)) if len(parent_sites) == 1 else None
        if resolved_site_id is None:
            named = None
    else:
        resolved_site_id = site_id

    return {
        "site_id": resolved_site_id,
        "selector": "netsite" if netsite is not None else "site",
        "netsite": netsite,
        "netsites_matched": sorted(netsites_matched),
        "parent_site_ids": sorted(parent_sites),
        "direction": direction,
        "resolved": bool(endpoints),
        "site_name": named["site_name"] if named else None,
        "identity_source": named["identity_source"] if named else None,
        "identity_sources_seen": sorted(sources_seen, key=lambda s: -IDENTITY_SOURCE_RANK.get(s, 0)),
        "cric": named["cric"] if named else None,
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


def _clean_selector(value: Optional[str], label: str) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError(f"{label} must be non-empty")
    if len(value) > 253:
        raise ValueError(f"{label} is too long")
    return value


def resolve_site(
    es,
    *,
    index: str,
    start: str,
    end: str,
    direction: str,
    site_id: Optional[str] = None,
    netsite: Optional[str] = None,
    ipv6: Optional[bool] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Resolve a site selector to its endpoint IP set for the requested window.

    Exactly one of ``site_id`` (normalized site) or ``netsite`` (raw producer
    network-site label, matched case-insensitively) must be given. A site does
    not need to appear in the recent directory: resolution always runs against
    the caller's actual investigation window.
    """
    site_id = _clean_selector(site_id, "site identifier")
    netsite = _clean_selector(netsite, "netsite")
    if (site_id is None) == (netsite is None):
        raise ValueError("exactly one of site identifier or netsite is required")
    direction_fields(direction)

    def compute() -> Dict[str, Any]:
        return _resolve_uncached(
            es, index=index, start=start, end=end, direction=direction, ipv6=ipv6,
            site_id=site_id, netsite=netsite,
        )

    if not use_cache:
        result = compute()
        return {**result, "cache": {"hit": False, "age_seconds": 0.0, "ttl_seconds": None}}
    selector = ("netsite", netsite.lower()) if netsite is not None else ("site", site_id)
    result, cache_info = RESOLUTION_CACHE.get_or_compute(
        (index, start, end, selector, direction, ipv6), compute
    )
    return {**result, "cache": cache_info}


def resolution_summary(resolution: Dict[str, Any]) -> Dict[str, Any]:
    """Public echo of a resolution for API responses."""
    return {
        "site_id": resolution["site_id"],
        "selector": resolution.get("selector", "site"),
        "netsite": resolution.get("netsite"),
        "netsites_matched": resolution.get("netsites_matched", []),
        "parent_site_ids": resolution.get("parent_site_ids", []),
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
