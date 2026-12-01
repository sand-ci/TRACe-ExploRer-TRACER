from __future__ import annotations

from typing import Any, Dict, List, Optional


PROFILE_SCAN_LIMIT = 1000
PROFILE_PAGE_SIZE = 250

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
    if direction not in _DIRECTION_FIELDS:
        raise ValueError("direction must be 'source' or 'destination'")

    fields = _DIRECTION_FIELDS[direction]
    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
        {"exists": {"field": fields["ip"]}},
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    if q is not None:
        filters.append(_wildcard_filter(q, fields))

    after: Optional[Dict[str, Any]] = None
    profiles: List[Dict[str, Any]] = []

    while len(profiles) < PROFILE_SCAN_LIMIT:
        remaining = PROFILE_SCAN_LIMIT - len(profiles)
        page_size = min(PROFILE_PAGE_SIZE, remaining)
        sources = []
        for name, field in fields.items():
            sources.append(
                {
                    name: {
                        "terms": {
                            "field": field,
                            "missing_bucket": True,
                        }
                    }
                }
            )

        composite: Dict[str, Any] = {
            "size": page_size,
            "sources": sources,
        }
        if after is not None:
            composite["after"] = after

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "profiles": {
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

        aggregation = response["aggregations"]["profiles"]
        buckets = aggregation.get("buckets") or []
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
                    "trace_count": int(round((bucket.get("trace_count") or {}).get("value") or 0)),
                    "first_seen": (bucket.get("first_seen") or {}).get("value_as_string"),
                    "last_seen": (bucket.get("last_seen") or {}).get("value_as_string"),
                }
            )

        after = aggregation.get("after_key")
        if not buckets or after is None:
            break

    return _collapse_profiles_by_ip(profiles, direction=direction)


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
