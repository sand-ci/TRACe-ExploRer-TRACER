from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from .sites import IDENTITY_SOURCE_RANK, normalize_endpoint_site, site_selector_filter


CORRIDOR_SCAN_LIMIT = 5000
CORRIDOR_PAGE_SIZE = 500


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


def _endpoint_sources(prefix: str) -> List[Dict[str, Any]]:
    return [
        {f"{prefix}_ip": {"terms": {"field": prefix, "missing_bucket": True}}},
        {f"{prefix}_host": {"terms": {"field": f"{prefix}_host", "missing_bucket": True}}},
        {f"{prefix}_site": {"terms": {"field": f"{prefix}_site", "missing_bucket": True}}},
        {f"{prefix}_netsite": {"terms": {"field": f"{prefix}_netsite", "missing_bucket": True}}},
        {f"{prefix}_rcsite": {"terms": {"field": f"{prefix}_rcsite", "missing_bucket": True}}},
    ]


def _profile_from_key(key: Dict[str, Any], prefix: str) -> Dict[str, Any]:
    return {
        "ip": key.get(f"{prefix}_ip"),
        "host": key.get(f"{prefix}_host"),
        "site": key.get(f"{prefix}_site"),
        "netsite": key.get(f"{prefix}_netsite"),
        "rcsite": key.get(f"{prefix}_rcsite"),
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
) -> Dict[str, Any]:
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
        {"exists": {"field": "src"}},
        {"exists": {"field": "dest"}},
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    if src_site:
        filters.append(site_selector_filter("src", src_site))
    if dest_site:
        filters.append(site_selector_filter("dest", dest_site))

    sources = _endpoint_sources("src") + _endpoint_sources("dest")
    sources.append({"ipv6": {"terms": {"field": "ipv6", "missing_bucket": True}}})

    after: Optional[Dict[str, Any]] = None
    scanned = 0
    truncated = False
    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}

    while scanned < CORRIDOR_SCAN_LIMIT:
        page_size = min(CORRIDOR_PAGE_SIZE, CORRIDOR_SCAN_LIMIT - scanned)
        composite: Dict[str, Any] = {"size": page_size, "sources": sources}
        if after is not None:
            composite["after"] = after

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "pairs": {
                    "composite": composite,
                    "aggs": {
                        "trace_count": {
                            "cardinality": {
                                "field": "source_trace_id",
                                "precision_threshold": 40000,
                            }
                        },
                        "first_seen": {"min": {"field": "@timestamp"}},
                        "last_seen": {"max": {"field": "@timestamp"}},
                    },
                }
            },
            track_total_hits=False,
        )

        aggregation = (response.get("aggregations") or {}).get("pairs") or {}
        buckets = aggregation.get("buckets") or []
        scanned += len(buckets)

        for bucket in buckets:
            key = bucket.get("key") or {}
            try:
                src_identity = normalize_endpoint_site(_profile_from_key(key, "src"))
                dest_identity = normalize_endpoint_site(_profile_from_key(key, "dest"))
            except ValueError:
                continue

            if src_site and src_identity["site_id"] != src_site:
                continue
            if dest_site and dest_identity["site_id"] != dest_site:
                continue

            pair_key = (src_identity["site_id"], dest_identity["site_id"])
            row = grouped.get(pair_key)
            if row is None:
                row = {
                    "source": _public_identity(src_identity),
                    "destination": _public_identity(dest_identity),
                    "trace_count": 0,
                    "first_seen": None,
                    "last_seen": None,
                    "_host_pairs": set(),
                    "_address_families": set(),
                    "_source_rank": src_identity["identity_rank"],
                    "_destination_rank": dest_identity["identity_rank"],
                }
                grouped[pair_key] = row

            if src_identity["identity_rank"] > row["_source_rank"]:
                row["source"] = _public_identity(src_identity)
                row["_source_rank"] = src_identity["identity_rank"]
            if dest_identity["identity_rank"] > row["_destination_rank"]:
                row["destination"] = _public_identity(dest_identity)
                row["_destination_rank"] = dest_identity["identity_rank"]

            trace_count = int(round(((bucket.get("trace_count") or {}).get("value") or 0)))
            row["trace_count"] += trace_count
            row["first_seen"] = _earlier(
                row["first_seen"],
                (bucket.get("first_seen") or {}).get("value_as_string"),
            )
            row["last_seen"] = _later(
                row["last_seen"],
                (bucket.get("last_seen") or {}).get("value_as_string"),
            )

            src_host = src_identity.get("host") or src_identity.get("ip")
            dest_host = dest_identity.get("host") or dest_identity.get("ip")
            if key.get("ipv6") is True:
                family = "ipv6"
            elif key.get("ipv6") is False:
                family = "ipv4"
            else:
                family = (
                    src_identity.get("address_family")
                    or dest_identity.get("address_family")
                    or "unknown"
                )
            if src_host and dest_host:
                row["_host_pairs"].add(
                    (
                        str(src_host),
                        str(src_identity.get("ip") or ""),
                        str(dest_host),
                        str(dest_identity.get("ip") or ""),
                        family,
                    )
                )
            row["_address_families"].add(family)

        after = aggregation.get("after_key")
        if not buckets or after is None:
            break
        if scanned >= CORRIDOR_SCAN_LIMIT:
            truncated = True
            break

    corridors: List[Dict[str, Any]] = []
    for row in grouped.values():
        host_pairs: Set[Tuple[str, str, str, str, str]] = row.pop("_host_pairs")
        row.pop("_source_rank", None)
        row.pop("_destination_rank", None)
        address_families = sorted(row.pop("_address_families"))

        sample_pairs = [
            {
                "src_host": pair[0],
                "src_ip": pair[1] or None,
                "dest_host": pair[2],
                "dest_ip": pair[3] or None,
                "address_family": pair[4],
            }
            for pair in sorted(host_pairs)[:10]
        ]

        row["host_pair_count"] = len(host_pairs)
        row["address_families"] = address_families
        row["sample_host_pairs"] = sample_pairs
        corridors.append(row)

    corridors.sort(
        key=lambda row: (
            -int(row["trace_count"]),
            str(row["source"]["site_name"]).lower(),
            str(row["destination"]["site_name"]).lower(),
        )
    )

    return {
        "corridors": corridors[:limit],
        "diagnostics": {
            "host_pair_profiles_scanned": scanned,
            "scan_limit": CORRIDOR_SCAN_LIMIT,
            "scan_truncated": truncated,
            "normalized_corridors": len(grouped),
        },
    }
