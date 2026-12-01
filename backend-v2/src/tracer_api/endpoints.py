from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


PROFILE_SCAN_LIMIT = 1000
PROFILE_PAGE_SIZE = 250

# Every accepted traceroute produces exactly one edge-observation document for
# the conceptual source (TTL 0) -> first reply relationship. Restricting
# endpoint scans to those documents makes each document one trace, so the
# bucket doc_count is the trace count without a cardinality sub-aggregation
# and the scan touches roughly 1/hop-count of the stream.
FIRST_HOP_FILTER: Dict[str, Any] = {"term": {"from_ttl": 0}}
TRACE_COUNT_METHOD = "first_relationship_documents"

_DIRECTION_FIELDS = {
    "source": {
        "ip": "src",
        "host": "src_host",
        "site": "src_site",
        "netsite": "src_netsite",
        "rcsite": "src_rcsite",
    },
    "destination": {
        "ip": "dest",
        "host": "dest_host",
        "site": "dest_site",
        "netsite": "dest_netsite",
        "rcsite": "dest_rcsite",
    },
}


def _wildcard_filter(q: str, fields: Dict[str, str]) -> Dict[str, Any]:
    value = q.strip()
    if not value:
        raise ValueError("q must contain at least one non-whitespace character")
    pattern = f"*{value}*"
    return {
        "bool": {
            "should": [
                {
                    "wildcard": {
                        field: {
                            "value": pattern,
                            "case_insensitive": True,
                        }
                    }
                }
                for field in fields.values()
            ],
            "minimum_should_match": 1,
        }
    }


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


def _metadata_score(row: Dict[str, Any]) -> tuple[int, int, str]:
    populated = sum(
        1 for field in ("host", "site", "netsite", "rcsite")
        if row.get(field)
    )
    return (
        populated,
        int(row.get("trace_count") or 0),
        str(row.get("last_seen") or ""),
    )


def _collapse_profiles_by_ip(
    profiles: List[Dict[str, Any]],
    *,
    direction: str,
) -> List[Dict[str, Any]]:
    grouped: Dict[str, Dict[str, Any]] = {}

    for row in profiles:
        ip = str(row["ip"])
        current = grouped.get(ip)
        metadata_present = any(
            row.get(field) for field in ("host", "site", "netsite", "rcsite")
        )

        if current is None:
            grouped[ip] = {
                "direction": direction,
                "ip": ip,
                "host": row.get("host"),
                "site": row.get("site"),
                "netsite": row.get("netsite"),
                "rcsite": row.get("rcsite"),
                "trace_count": int(row.get("trace_count") or 0),
                "first_seen": row.get("first_seen"),
                "last_seen": row.get("last_seen"),
                "metadata_variants": 1 if metadata_present else 0,
                "historical_null_metadata": not metadata_present,
                "_primary_score": _metadata_score(row),
            }
            continue

        current["trace_count"] += int(row.get("trace_count") or 0)
        current["first_seen"] = _earlier(current.get("first_seen"), row.get("first_seen"))
        current["last_seen"] = _later(current.get("last_seen"), row.get("last_seen"))
        if metadata_present:
            current["metadata_variants"] += 1
        else:
            current["historical_null_metadata"] = True

        score = _metadata_score(row)
        if score > current["_primary_score"]:
            current["_primary_score"] = score
            for field in ("host", "site", "netsite", "rcsite"):
                current[field] = row.get(field)

    collapsed = []
    for row in grouped.values():
        row.pop("_primary_score", None)
        collapsed.append(row)

    collapsed.sort(
        key=lambda row: (
            -int(row["trace_count"]),
            0 if any(row.get(field) for field in ("host", "site", "netsite", "rcsite")) else 1,
            str(row.get("site") or ""),
            str(row.get("host") or ""),
            row["ip"],
        )
    )
    return collapsed


def direction_fields(direction: str) -> Dict[str, str]:
    if direction not in _DIRECTION_FIELDS:
        raise ValueError("direction must be 'source' or 'destination'")
    return dict(_DIRECTION_FIELDS[direction])


def _profile_sources(fields: Dict[str, str]) -> List[Dict[str, Any]]:
    return [
        {name: {"terms": {"field": field, "missing_bucket": True}}}
        for name, field in fields.items()
    ]


def scan_endpoint_profiles_detailed(
    es,
    *,
    index: str,
    start: str,
    end: str,
    direction: str,
    ipv6: Optional[bool] = None,
    q: Optional[str] = None,
    extra_filters: Optional[List[Dict[str, Any]]] = None,
    scan_limit: int = PROFILE_SCAN_LIMIT,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Scan raw endpoint identity profiles and collapse them by IP.

    Returns ``(profiles, diagnostics)``. ``diagnostics["scan_truncated"]`` is
    true only when more profile buckets exist beyond ``scan_limit``; composite
    order is by key, so truncation drops lexically later IPs rather than
    low-volume ones and must always be reported.
    """
    fields = direction_fields(direction)
    if scan_limit < 1:
        raise ValueError("scan_limit must be positive")

    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
        {"exists": {"field": fields["ip"]}},
        FIRST_HOP_FILTER,
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    if q is not None:
        filters.append(_wildcard_filter(q, fields))
    filters.extend(extra_filters or [])

    sources = _profile_sources(fields)
    after: Optional[Dict[str, Any]] = None
    profiles: List[Dict[str, Any]] = []
    buckets_scanned = 0
    pages = 0
    took_ms = 0
    truncated = False

    def search(size: int, after_key: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        composite: Dict[str, Any] = {"size": size, "sources": sources}
        if after_key is not None:
            composite["after"] = after_key
        return es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "profiles": {
                    "composite": composite,
                    "aggs": {
                        "first_seen": {"min": {"field": "@timestamp"}},
                        "last_seen": {"max": {"field": "@timestamp"}},
                    },
                }
            },
            track_total_hits=False,
        )

    while True:
        remaining = scan_limit - buckets_scanned
        if remaining <= 0:
            # Probe for one more bucket so truncation is reported exactly.
            if after is not None:
                probe = search(1, after)
                pages += 1
                took_ms += int(probe.get("took") or 0)
                truncated = bool(
                    ((probe.get("aggregations") or {}).get("profiles") or {}).get("buckets")
                )
            break

        page_size = min(PROFILE_PAGE_SIZE, remaining)
        response = search(page_size, after)
        pages += 1
        took_ms += int(response.get("took") or 0)

        aggregation = response["aggregations"]["profiles"]
        buckets = aggregation.get("buckets") or []
        buckets_scanned += len(buckets)
        for bucket in buckets:
            key = bucket["key"]
            ip = key.get("ip")
            if not ip:
                continue
            profiles.append(
                {
                    "direction": direction,
                    "ip": str(ip),
                    "host": key.get("host"),
                    "site": key.get("site"),
                    "netsite": key.get("netsite"),
                    "rcsite": key.get("rcsite"),
                    "trace_count": int(bucket.get("doc_count") or 0),
                    "first_seen": (bucket.get("first_seen") or {}).get("value_as_string"),
                    "last_seen": (bucket.get("last_seen") or {}).get("value_as_string"),
                }
            )

        after = aggregation.get("after_key")
        if not buckets or after is None or len(buckets) < page_size:
            break

    diagnostics = {
        "direction": direction,
        "profiles_scanned": buckets_scanned,
        "scan_limit": scan_limit,
        "scan_truncated": truncated,
        "composite_pages": pages,
        "elasticsearch_took_ms": took_ms,
        "trace_count_method": TRACE_COUNT_METHOD,
    }
    return _collapse_profiles_by_ip(profiles, direction=direction), diagnostics


def scan_endpoint_profiles(
    es,
    *,
    index: str,
    start: str,
    end: str,
    direction: str,
    ipv6: Optional[bool] = None,
    q: Optional[str] = None,
) -> List[Dict[str, Any]]:
    profiles, _ = scan_endpoint_profiles_detailed(
        es,
        index=index,
        start=start,
        end=end,
        direction=direction,
        ipv6=ipv6,
        q=q,
    )
    return profiles


def query_endpoint_profiles(
    es,
    *,
    index: str,
    start: str,
    end: str,
    direction: str,
    ipv6: Optional[bool] = None,
    q: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    return scan_endpoint_profiles(
        es,
        index=index,
        start=start,
        end=end,
        direction=direction,
        ipv6=ipv6,
        q=q,
    )[:limit]
