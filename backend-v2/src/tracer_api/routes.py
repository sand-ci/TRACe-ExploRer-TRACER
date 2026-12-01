from __future__ import annotations

import base64
import json
from typing import Any, Dict, List, Optional, Tuple

from .endpoints import FIRST_HOP_FILTER
from .query_filters import empty_endpoint_selection, endpoint_filters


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
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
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
    filters.extend(endpoint_filters(src=src, dest=dest, src_ips=src_ips, dest_ips=dest_ips))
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
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    after = decode_cursor(cursor) if cursor else None
    if empty_endpoint_selection(src_ips, dest_ips):
        return [], None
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
        src_ips=src_ips,
        dest_ips=dest_ips,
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


RANK_SCAN_LIMIT = 20000
RANK_PAGE_SIZE = 5000


def rank_route_summaries(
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
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
    scan_limit: int = RANK_SCAN_LIMIT,
    page_size: int = RANK_PAGE_SIZE,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Rank canonical routes by distinct-trace count across the bounded result.

    Unlike the route-ID-ordered cursor listing, this scans every
    (route, trace) pair up to ``scan_limit`` traces before ranking. When the
    cap is reached ``ranking.complete`` is false: the ranking then covers only
    the scanned subset (in route-ID order) and must not be presented as the
    dominant or "normal" route.
    """
    ranking: Dict[str, Any] = {
        "basis": "distinct_traces",
        "complete": True,
        "traces_scanned": 0,
        "routes_found": 0,
        "scan_limit": scan_limit,
        "scan_truncated": False,
        "elasticsearch_took_ms": 0,
    }
    if empty_endpoint_selection(src_ips, dest_ips):
        return [], ranking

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
        src_ips=src_ips,
        dest_ips=dest_ips,
    )
    relationship_filter = any(value is not None for value in (from_ip, to_ip, from_asn, to_asn, adjacency))
    if not relationship_filter:
        # Without a relationship selector every trace is represented by its
        # single first-relationship document, ~1/hop-count of the stream.
        filters.append(FIRST_HOP_FILTER)

    sources = [
        {"route_id": {"terms": {"field": "canonical_route_id"}}},
        {"trace_id": {"terms": {"field": "source_trace_id"}}},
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
                "route_traces": {
                    "composite": composite,
                    "aggs": {
                        "ts": {"max": {"field": "@timestamp", "format": "strict_date_time"}},
                    },
                }
            },
            track_total_hits=False,
        )

    per_route: Dict[str, Dict[str, Any]] = {}
    after: Optional[Dict[str, Any]] = None
    scanned = 0
    while True:
        remaining = scan_limit - scanned
        if remaining <= 0:
            if after is not None:
                probe = search(1, after)
                ranking["elasticsearch_took_ms"] += int(probe.get("took") or 0)
                if ((probe.get("aggregations") or {}).get("route_traces") or {}).get("buckets"):
                    ranking["scan_truncated"] = True
                    ranking["complete"] = False
            break
        size = min(page_size, remaining)
        response = search(size, after)
        ranking["elasticsearch_took_ms"] += int(response.get("took") or 0)
        aggregation = response["aggregations"]["route_traces"]
        buckets = aggregation.get("buckets") or []
        scanned += len(buckets)
        for bucket in buckets:
            key = bucket["key"]
            rid = str(key["route_id"])
            ts = _timestamp_value(bucket.get("ts") or {})
            row = per_route.get(rid)
            if row is None:
                row = {"traces": 0, "first_seen": None, "last_seen": None, "rep": None, "rep_ts": None}
                per_route[rid] = row
            row["traces"] += 1
            row["first_seen"] = _earlier(row["first_seen"], ts)
            row["last_seen"] = _later(row["last_seen"], ts)
            trace_id = str(key["trace_id"])
            if row["rep_ts"] is None or (ts is not None and (ts > row["rep_ts"] or (ts == row["rep_ts"] and trace_id < row["rep"]))):
                row["rep"], row["rep_ts"] = trace_id, ts
        after = aggregation.get("after_key")
        if not buckets or after is None or len(buckets) < size:
            break

    ranking["traces_scanned"] = scanned
    ranking["routes_found"] = len(per_route)

    ordered = sorted(per_route.items(), key=lambda item: (-item[1]["traces"], item[0]))[:limit]
    representatives = [row["rep"] for _, row in ordered if row["rep"]]
    metadata: Dict[str, Dict[str, Any]] = {}
    if representatives:
        response = es.search(
            index=index,
            size=len(representatives),
            query={
                "bool": {
                    "filter": [
                        {"range": {"@timestamp": {"gte": start, "lt": end}}},
                        {"terms": {"source_trace_id": representatives}},
                        FIRST_HOP_FILTER,
                    ]
                }
            },
            _source=["source_trace_id", "route_sha1", "src", "dest", "ipv6"],
            track_total_hits=False,
        )
        ranking["elasticsearch_took_ms"] += int(response.get("took") or 0)
        for hit in (response.get("hits") or {}).get("hits") or []:
            source = hit.get("_source") or {}
            metadata[str(source.get("source_trace_id"))] = source

    rows: List[Dict[str, Any]] = []
    for rank, (rid, row) in enumerate(ordered, start=1):
        meta = metadata.get(str(row["rep"]), {})
        rows.append(
            {
                "rank": rank,
                "route_id": rid,
                "legacy_route_sha1": meta.get("route_sha1") or "",
                "src": meta.get("src"),
                "dest": meta.get("dest"),
                "ipv6": meta.get("ipv6"),
                "observations": row["traces"],
                "share_of_scanned_traces": round(row["traces"] / scanned, 6) if scanned else 0.0,
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "representative_trace_id": row["rep"],
            }
        )
    return rows, ranking
