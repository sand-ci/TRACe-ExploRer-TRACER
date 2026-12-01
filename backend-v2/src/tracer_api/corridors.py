from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .endpoints import FIRST_HOP_FILTER, TRACE_COUNT_METHOD
from .sites import IDENTITY_SOURCE_RANK
from .site_resolution import identify_endpoint_ips, resolution_summary, resolve_site


CORRIDOR_SCAN_LIMIT = 5000
CORRIDOR_PAGE_SIZE = 1000
SAMPLE_HOST_PAIRS = 10


def _earlier(current: Optional[str], candidate: Optional[str]) -> Optional[str]:
    if candidate is None:
        return current
    if current is None or candidate < current:
        return candidate
    return current


def _later(current: Optional[str], candidate: Optional[str]) -> Optional[str]:
    if candidate is None:
        return current
    if current is None or candidate > current:
        return candidate
    return current


def _family(ipv6: Any) -> str:
    if ipv6 is True:
        return "ipv6"
    if ipv6 is False:
        return "ipv4"
    return "unknown"


def scan_host_pairs(
    es,
    *,
    index: str,
    filters: List[Dict[str, Any]],
    scan_limit: int = CORRIDOR_SCAN_LIMIT,
    page_size: int = CORRIDOR_PAGE_SIZE,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Scan (src IP, dest IP, ipv6) host pairs over first-relationship docs.

    Each first-relationship document is one traceroute, so ``doc_count`` is
    the pair's trace count. Truncation is detected with a one-bucket probe.
    """
    sources = [
        {"src": {"terms": {"field": "src"}}},
        {"dest": {"terms": {"field": "dest"}}},
        {"ipv6": {"terms": {"field": "ipv6", "missing_bucket": True}}},
    ]

    def search(size: int, after: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        composite: Dict[str, Any] = {"size": size, "sources": sources}
        if after is not None:
            composite["after"] = after
        return es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "pairs": {
                    "composite": composite,
                    "aggs": {
                        "first_seen": {"min": {"field": "@timestamp"}},
                        "last_seen": {"max": {"field": "@timestamp"}},
                    },
                }
            },
            track_total_hits=False,
        )

    pairs: List[Dict[str, Any]] = []
    after: Optional[Dict[str, Any]] = None
    truncated = False
    pages = 0
    took = 0
    scanned = 0
    without_endpoint = {"host_pairs": 0, "traces": 0}
    while True:
        remaining = scan_limit - scanned
        if remaining <= 0:
            if after is not None:
                probe = search(1, after)
                pages += 1
                took += int(probe.get("took") or 0)
                truncated = bool(((probe.get("aggregations") or {}).get("pairs") or {}).get("buckets"))
            break
        size = min(page_size, remaining)
        response = search(size, after)
        pages += 1
        took += int(response.get("took") or 0)
        aggregation = (response.get("aggregations") or {}).get("pairs") or {}
        buckets = aggregation.get("buckets") or []
        scanned += len(buckets)
        for bucket in buckets:
            key = bucket.get("key") or {}
            if not key.get("src") or not key.get("dest"):
                # The extractor keeps traces whose destination is "" because
                # their hop topology is valid, but they have no destination
                # identity and cannot belong to a site corridor.
                without_endpoint["host_pairs"] += 1
                without_endpoint["traces"] += int(bucket.get("doc_count") or 0)
                continue
            pairs.append(
                {
                    "src": str(key["src"]),
                    "dest": str(key["dest"]),
                    "ipv6": key.get("ipv6"),
                    "trace_count": int(bucket.get("doc_count") or 0),
                    "first_seen": (bucket.get("first_seen") or {}).get("value_as_string"),
                    "last_seen": (bucket.get("last_seen") or {}).get("value_as_string"),
                }
            )
        after = aggregation.get("after_key")
        if not buckets or after is None or len(buckets) < size:
            break

    return pairs, {
        "host_pair_profiles_scanned": scanned,
        "excluded_without_endpoint": without_endpoint,
        "scan_limit": scan_limit,
        "scan_truncated": truncated,
        "composite_pages": pages,
        "elasticsearch_took_ms": took,
        "trace_count_method": TRACE_COUNT_METHOD,
    }


def _identity_from_resolution(resolution: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    mapping: Dict[str, Dict[str, Any]] = {}
    for endpoint in resolution["endpoints"]:
        mapping[endpoint["ip"]] = {
            "site_id": resolution["site_id"],
            "site_name": resolution["site_name"],
            "identity_source": endpoint["identity_source"],
            "identity_rank": IDENTITY_SOURCE_RANK.get(endpoint["identity_source"], 0),
            "cric": resolution["cric"],
            "host": endpoint.get("host"),
            "ip": endpoint["ip"],
        }
    return mapping


def _identity_from_scan(identified: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    mapping: Dict[str, Dict[str, Any]] = {}
    for ip, (identity, _profile) in identified["identities"].items():
        mapping[ip] = {
            "site_id": identity["site_id"],
            "site_name": identity["site_name"],
            "identity_source": identity["identity_source"],
            "identity_rank": identity["identity_rank"],
            "cric": identity.get("cric"),
            "host": identity.get("host"),
            "ip": ip,
        }
    return mapping


def _ip_only_identity(ip: str) -> Dict[str, Any]:
    return {
        "site_id": ip,
        "site_name": ip,
        "identity_source": "ip",
        "identity_rank": IDENTITY_SOURCE_RANK["ip"],
        "cric": None,
        "host": None,
        "ip": ip,
    }


def _public_identity(identity: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "site_id": identity["site_id"],
        "site_name": identity["site_name"],
        "identity_source": identity["identity_source"],
        "cric": identity.get("cric"),
    }


def query_corridors(
    es,
    *,
    index: str,
    start: str,
    end: str,
    src_site: Optional[str] = None,
    dest_site: Optional[str] = None,
    ipv6: Optional[bool] = None,
    limit: int = 50,
    src_netsite: Optional[str] = None,
    dest_netsite: Optional[str] = None,
    scan_limit: int = CORRIDOR_SCAN_LIMIT,
) -> Dict[str, Any]:
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    resolutions: Dict[str, Optional[Dict[str, Any]]] = {"source": None, "destination": None}
    if src_site or src_netsite:
        resolutions["source"] = resolve_site(
            es, index=index, start=start, end=end, site_id=src_site, netsite=src_netsite,
            direction="source", ipv6=ipv6,
        )
    if dest_site or dest_netsite:
        resolutions["destination"] = resolve_site(
            es, index=index, start=start, end=end, site_id=dest_site, netsite=dest_netsite,
            direction="destination", ipv6=ipv6,
        )
    public_resolution = {
        side: resolution_summary(value) if value is not None else None
        for side, value in resolutions.items()
    }

    unresolved = [
        side for side, value in resolutions.items() if value is not None and not value["resolved"]
    ]
    if unresolved:
        return {
            "corridors": [],
            "site_resolution": public_resolution,
            "diagnostics": {
                "host_pair_profiles_scanned": 0,
                "scan_limit": scan_limit,
                "scan_truncated": False,
                "normalized_corridors": 0,
                "unresolved_sites": unresolved,
            },
        }

    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
        FIRST_HOP_FILTER,
        {"exists": {"field": "src"}},
        {"exists": {"field": "dest"}},
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    if resolutions["source"] is not None:
        filters.append({"terms": {"src": resolutions["source"]["ips"]}})
    if resolutions["destination"] is not None:
        filters.append({"terms": {"dest": resolutions["destination"]["ips"]}})

    pairs, scan_diag = scan_host_pairs(es, index=index, filters=filters, scan_limit=scan_limit)

    identity_diag: Dict[str, Any] = {}
    identity_maps: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for side, ip_key in (("source", "src"), ("destination", "dest")):
        resolution = resolutions[side]
        if resolution is not None:
            identity_maps[side] = _identity_from_resolution(resolution)
            continue
        identified = identify_endpoint_ips(
            es,
            index=index,
            start=start,
            end=end,
            direction=side,
            ips=[pair[ip_key] for pair in pairs],
            ipv6=ipv6,
        )
        identity_maps[side] = _identity_from_scan(identified)
        identity_diag[side] = identified["diagnostics"]

    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    unidentified = 0
    for pair in pairs:
        src_identity = identity_maps["source"].get(pair["src"])
        dest_identity = identity_maps["destination"].get(pair["dest"])
        if src_identity is None or dest_identity is None:
            # The identity scan was truncated or the IP sits outside a
            # resolved set; fall back to explicit IP identity, never a guess.
            unidentified += 1
            src_identity = src_identity or _ip_only_identity(pair["src"])
            dest_identity = dest_identity or _ip_only_identity(pair["dest"])

        key = (src_identity["site_id"], dest_identity["site_id"])
        row = grouped.get(key)
        if row is None:
            row = {
                "source": _public_identity(src_identity),
                "destination": _public_identity(dest_identity),
                "trace_count": 0,
                "first_seen": None,
                "last_seen": None,
                "_pairs": [],
                "_families": set(),
                "_source_rank": src_identity["identity_rank"],
                "_destination_rank": dest_identity["identity_rank"],
                "_source_sources": set(),
                "_destination_sources": set(),
            }
            grouped[key] = row
        if src_identity["identity_rank"] > row["_source_rank"]:
            row["source"] = _public_identity(src_identity)
            row["_source_rank"] = src_identity["identity_rank"]
        if dest_identity["identity_rank"] > row["_destination_rank"]:
            row["destination"] = _public_identity(dest_identity)
            row["_destination_rank"] = dest_identity["identity_rank"]

        family = _family(pair["ipv6"])
        row["trace_count"] += pair["trace_count"]
        row["first_seen"] = _earlier(row["first_seen"], pair["first_seen"])
        row["last_seen"] = _later(row["last_seen"], pair["last_seen"])
        row["_families"].add(family)
        row["_source_sources"].add(src_identity["identity_source"])
        row["_destination_sources"].add(dest_identity["identity_source"])
        row["_pairs"].append(
            {
                "src_host": src_identity.get("host") or pair["src"],
                "src_ip": pair["src"],
                "dest_host": dest_identity.get("host") or pair["dest"],
                "dest_ip": pair["dest"],
                "address_family": family,
                "trace_count": pair["trace_count"],
                "first_seen": pair["first_seen"],
                "last_seen": pair["last_seen"],
            }
        )

    corridors: List[Dict[str, Any]] = []
    for row in grouped.values():
        host_pairs = sorted(
            row.pop("_pairs"),
            key=lambda item: (-item["trace_count"], item["src_host"], item["dest_host"], item["address_family"]),
        )
        source_sources = row.pop("_source_sources")
        destination_sources = row.pop("_destination_sources")
        row.pop("_source_rank", None)
        row.pop("_destination_rank", None)
        row["address_families"] = sorted(row.pop("_families"))
        row["source"]["identity_sources_seen"] = sorted(source_sources)
        row["destination"]["identity_sources_seen"] = sorted(destination_sources)
        row["host_pair_count"] = len(host_pairs)
        row["sample_host_pairs"] = host_pairs[:SAMPLE_HOST_PAIRS]
        corridors.append(row)

    corridors.sort(
        key=lambda row: (
            -int(row["trace_count"]),
            str(row["source"]["site_name"]).lower(),
            str(row["destination"]["site_name"]).lower(),
        )
    )

    diagnostics = dict(scan_diag)
    diagnostics.update(
        {
            "normalized_corridors": len(grouped),
            "unidentified_host_pairs": unidentified,
            "identity_scans": identity_diag,
        }
    )
    return {
        "corridors": corridors[:limit],
        "site_resolution": public_resolution,
        "diagnostics": diagnostics,
    }
