from __future__ import annotations

import base64
import json
from typing import Any, Dict, List, Optional, Tuple

from .query_filters import empty_endpoint_selection, endpoint_filters


CURSOR_VERSION = 1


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
        raise ValueError("Malformed trace cursor") from exc

    if not isinstance(decoded, dict) or decoded.get("v") != CURSOR_VERSION:
        raise ValueError("Unsupported trace cursor")
    after = decoded.get("after")
    if not isinstance(after, dict):
        raise ValueError("Malformed trace cursor")
    if set(after) != {"trace_id"}:
        raise ValueError("Malformed trace cursor")
    trace_id = after.get("trace_id")
    if not isinstance(trace_id, str) or not trace_id:
        raise ValueError("Malformed trace cursor")
    return {"trace_id": trace_id}


def _filters(
    *,
    start: str,
    end: str,
    route_id: Optional[str],
    from_ip: Optional[str],
    to_ip: Optional[str],
    adjacency: Optional[str],
    src: Optional[str],
    dest: Optional[str],
    ipv6: Optional[bool],
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
    ]
    if route_id is not None:
        filters.append({"term": {"canonical_route_id": route_id}})
    if from_ip is not None:
        filters.append({"term": {"from_ip": from_ip}})
    if to_ip is not None:
        filters.append({"term": {"to_ip": to_ip}})
    if adjacency is not None:
        filters.append({"term": {"adjacency": adjacency}})
    filters.extend(endpoint_filters(src=src, dest=dest, src_ips=src_ips, dest_ips=dest_ips))
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    return filters


def _trace_from_bucket(bucket: Dict[str, Any]) -> Dict[str, Any]:
    key = bucket["key"]
    hits = ((bucket.get("representative") or {}).get("hits") or {}).get("hits") or []
    source = (hits[0].get("_source") or {}) if hits else {}

    timestamp = source.get("@timestamp")
    if timestamp is None:
        metric = bucket.get("timestamp") or {}
        timestamp = metric.get("value_as_string")

    return {
        "trace_id": str(key["trace_id"]),
        "timestamp": str(timestamp) if timestamp is not None else None,
        "route_id": source.get("canonical_route_id"),
        "legacy_route_sha1": source.get("route_sha1") or "",
        "src": source.get("src"),
        "dest": source.get("dest"),
        "ipv6": source.get("ipv6"),
        "destination_reached": source.get("destination_reached"),
    }


def query_trace_summaries(
    es,
    *,
    index: str,
    start: str,
    end: str,
    route_id: Optional[str] = None,
    from_ip: Optional[str] = None,
    to_ip: Optional[str] = None,
    adjacency: Optional[str] = None,
    src: Optional[str] = None,
    dest: Optional[str] = None,
    ipv6: Optional[bool] = None,
    limit: int = 50,
    cursor: Optional[str] = None,
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    after = decode_cursor(cursor) if cursor else None
    if empty_endpoint_selection(src_ips, dest_ips):
        return [], None
    filters = _filters(
        start=start,
        end=end,
        route_id=route_id,
        from_ip=from_ip,
        to_ip=to_ip,
        adjacency=adjacency,
        src=src,
        dest=dest,
        ipv6=ipv6,
        src_ips=src_ips,
        dest_ips=dest_ips,
    )

    composite: Dict[str, Any] = {
        "size": limit + 1,
        "sources": [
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
            "traces": {
                "composite": composite,
                "aggs": {
                    "timestamp": {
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
                                    "canonical_route_id",
                                    "route_sha1",
                                    "src",
                                    "dest",
                                    "ipv6",
                                    "destination_reached",
                                ]
                            },
                        }
                    },
                },
            }
        },
        track_total_hits=False,
    )

    buckets = (response["aggregations"]["traces"].get("buckets") or [])
    has_more = len(buckets) > limit
    returned_buckets = buckets[:limit]
    rows = [_trace_from_bucket(bucket) for bucket in returned_buckets]

    next_cursor = None
    if has_more and returned_buckets:
        next_cursor = encode_cursor(dict(returned_buckets[-1]["key"]))

    return rows, next_cursor
