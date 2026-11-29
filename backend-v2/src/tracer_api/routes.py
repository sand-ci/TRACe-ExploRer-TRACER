from __future__ import annotations

import base64
import json
from typing import Any, Dict, List, Optional, Tuple


CURSOR_VERSION = 1
DEFAULT_PAGE_SIZE = 1000


def encode_cursor(after: Dict[str, Any]) -> str:
    payload = json.dumps(
        {"v": CURSOR_VERSION, "after": after},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> Dict[str, Any]:
    try:
        padding = "=" * (-len(cursor) % 4)
        payload = base64.urlsafe_b64decode((cursor + padding).encode("ascii"))
        decoded = json.loads(payload.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Malformed route cursor") from exc

    if not isinstance(decoded, dict) or decoded.get("v") != CURSOR_VERSION:
        raise ValueError("Unsupported route cursor")
    after = decoded.get("after")
    if not isinstance(after, dict):
        raise ValueError("Malformed route cursor")

    expected = {"route_id", "trace_id"}
    if set(after) != expected:
        raise ValueError("Malformed route cursor")
    if not all(isinstance(after[key], str) and after[key] for key in expected):
        raise ValueError("Malformed route cursor")
    return after


def _filters(
    *,
    start: str,
    end: str,
    from_ip: Optional[str],
    to_ip: Optional[str],
    adjacency: Optional[str],
    src: Optional[str],
    dest: Optional[str],
    ipv6: Optional[bool],
    route_id: Optional[str],
    from_asn: Optional[int],
    to_asn: Optional[int],
) -> List[Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
    ]
    if from_ip is not None:
        filters.append({"term": {"from_ip": from_ip}})
    if to_ip is not None:
        filters.append({"term": {"to_ip": to_ip}})
    if adjacency is not None:
        filters.append({"term": {"adjacency": adjacency}})
    if src is not None:
        filters.append({"term": {"src": src}})
    if dest is not None:
        filters.append({"term": {"dest": dest}})
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    if route_id is not None:
        filters.append({"term": {"canonical_route_id": route_id}})
    if from_asn is not None:
        filters.append({"term": {"from_asn": from_asn}})
    if to_asn is not None:
        filters.append({"term": {"to_asn": to_asn}})
    return filters


def _new_route(route_id: str) -> Dict[str, Any]:
    return {
        "route_id": route_id,
        "legacy_route_sha1": "",
        "src": None,
        "dest": None,
        "ipv6": None,
        "observations": 0,
        "first_seen": None,
        "last_seen": None,
        "representative_trace_id": None,
        "_representative_timestamp": None,
        "_last_key": None,
    }


def _timestamp_value(metric: Dict[str, Any]) -> Optional[str]:
    value = metric.get("value_as_string")
    return str(value) if value is not None else None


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


def _accumulate_route(route: Dict[str, Any], bucket: Dict[str, Any]) -> None:
    key = bucket["key"]
    route["observations"] += 1
    route["_last_key"] = dict(key)

    first_seen = _timestamp_value(bucket.get("first_seen") or {})
    last_seen = _timestamp_value(bucket.get("last_seen") or {})
    route["first_seen"] = _earlier(route["first_seen"], first_seen)
    route["last_seen"] = _later(route["last_seen"], last_seen)

    hits = ((bucket.get("representative") or {}).get("hits") or {}).get("hits") or []
    if not hits:
        return

    hit = hits[0]
    source = hit.get("_source") or {}
    sort_values = hit.get("sort") or []
    representative_timestamp = source.get("@timestamp")
    if representative_timestamp is None and sort_values:
        representative_timestamp = str(sort_values[0])
    if representative_timestamp is not None:
        representative_timestamp = str(representative_timestamp)

    representative_trace_id = source.get("source_trace_id") or key.get("trace_id")
    current_trace_id = route.get("representative_trace_id")

    replace_representative = route["_representative_timestamp"] is None or (
        representative_timestamp is not None
        and (
            representative_timestamp > route["_representative_timestamp"]
            or (
                representative_timestamp == route["_representative_timestamp"]
                and representative_trace_id is not None
                and (
                    current_trace_id is None
                    or str(representative_trace_id) < str(current_trace_id)
                )
            )
        )
    )

    if replace_representative:
        route["_representative_timestamp"] = representative_timestamp
        route["representative_trace_id"] = representative_trace_id
        route["legacy_route_sha1"] = source.get("route_sha1") or ""
        route["src"] = source.get("src")
        route["dest"] = source.get("dest")
        route["ipv6"] = source.get("ipv6")


def _public_route(route: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "route_id": route["route_id"],
        "legacy_route_sha1": route["legacy_route_sha1"],
        "src": route["src"],
        "dest": route["dest"],
        "ipv6": route["ipv6"],
        "observations": route["observations"],
        "first_seen": route["first_seen"],
        "last_seen": route["last_seen"],
        "representative_trace_id": route["representative_trace_id"],
    }


def query_route_summaries(
    es,
    *,
    index: str,
    start: str,
    end: str,
    from_ip: Optional[str] = None,
    to_ip: Optional[str] = None,
    adjacency: Optional[str] = None,
    src: Optional[str] = None,
    dest: Optional[str] = None,
    ipv6: Optional[bool] = None,
    route_id: Optional[str] = None,
    from_asn: Optional[int] = None,
    to_asn: Optional[int] = None,
    limit: int = 25,
    cursor: Optional[str] = None,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    after = decode_cursor(cursor) if cursor else None
    filters = _filters(
        start=start,
        end=end,
        from_ip=from_ip,
        to_ip=to_ip,
        adjacency=adjacency,
        src=src,
        dest=dest,
        ipv6=ipv6,
        route_id=route_id,
        from_asn=from_asn,
        to_asn=to_asn,
    )

    routes: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    has_more = False
    last_returned_key: Optional[Dict[str, Any]] = None

    while True:
        composite: Dict[str, Any] = {
            "size": page_size,
            "sources": [
                {"route_id": {"terms": {"field": "canonical_route_id"}}},
                {"trace_id": {"terms": {"field": "source_trace_id"}}},
            ],
        }
        if after is not None:
            composite["after"] = after

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "route_traces": {
                    "composite": composite,
                    "aggs": {
                        "first_seen": {
                            "min": {
                                "field": "@timestamp",
                                "format": "strict_date_time",
                            }
                        },
                        "last_seen": {
                            "max": {
                                "field": "@timestamp",
                                "format": "strict_date_time",
                            }
                        },
                        "representative": {
                            "top_hits": {
                                "size": 1,
                                "sort": [
                                    {"@timestamp": {"order": "desc"}},
                                    {"source_trace_id": {"order": "asc"}},
                                ],
                                "_source": {
                                    "includes": [
                                        "@timestamp",
                                        "source_trace_id",
                                        "route_sha1",
                                        "src",
                                        "dest",
                                        "ipv6",
                                    ]
                                },
                            }
                        },
                    },
                }
            },
            track_total_hits=False,
        )

        aggregation = response["aggregations"]["route_traces"]
        buckets = aggregation.get("buckets") or []

        for bucket in buckets:
            key = bucket["key"]
            bucket_route_id = str(key["route_id"])

            if current is None:
                current = _new_route(bucket_route_id)
            elif bucket_route_id != current["route_id"]:
                routes.append(_public_route(current))
                last_returned_key = current["_last_key"]
                if len(routes) >= limit:
                    has_more = True
                    current = None
                    break
                current = _new_route(bucket_route_id)

            _accumulate_route(current, bucket)

        if has_more:
            break

        next_after = aggregation.get("after_key")
        if not buckets or next_after is None:
            if current is not None:
                routes.append(_public_route(current))
                last_returned_key = current["_last_key"]
                current = None
            break

        after = next_after

    next_cursor = (
        encode_cursor(last_returned_key)
        if has_more and last_returned_key is not None
        else None
    )
    return routes, next_cursor
