"""Bounded site-corridor investigation summary.

site pair -> resolved endpoints -> host pairs -> ranked route variants
          -> AS-path grouping -> time distribution -> recent traces
          -> raw evidence (trace IDs for /api/v2/traces/{trace_id})

Cost per request (after cached site resolution):

1. one paginated scan of first-relationship observation documents (exactly
   one per traceroute) for the resolved endpoint IP sets, newest first, capped
   at ``trace_scan_limit``;
2. one search for the observation documents of each ranked route's
   representative trace, capped at ``path_route_limit`` routes.

Route variants are ranked by distinct-trace count across the whole scanned
result. If the scan cap is hit the oldest traces are excluded and
``ranking.complete`` is false.

Invariants preserved:
- relationships come from extractor observation documents: ttl_delta == 1 is
  observed, > 1 is a gap (with missing_hops), <= 0 is anomalous;
- no router is created for a missing TTL and no relationship is added to the
  destination for incomplete traces;
- ``source_rtt_ms`` is source -> hop RTT of the representative trace, never
  link latency.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .endpoints import FIRST_HOP_FILTER
from .site_resolution import resolution_summary, resolve_site
from .sites import canonical_ip
from .window import isoformat_z, observation_retention, parse_time, resolve_window, retention_status


TRACE_SCAN_LIMIT = 20000
TRACE_PAGE_SIZE = 5000
PATH_ROUTE_LIMIT = 1000
PATH_PAGE_SIZE = 5000
MAX_ROUTES = 25
MAX_RECENT_TRACES = 20
MAX_BUCKETS = 96
TIMELINE_AS_PATH_GROUPS = 10

_TRACE_FIELDS = [
    "@timestamp",
    "source_trace_id",
    "canonical_route_id",
    "route_sha1",
    "src",
    "dest",
    "ipv6",
    "destination_reached",
]
_PATH_FIELDS = [
    "source_trace_id",
    "src",
    "from_ip",
    "to_ip",
    "from_ttl",
    "to_ttl",
    "ttl_delta",
    "adjacency",
    "missing_hops",
    "from_asn",
    "to_asn",
    "to_rtt_ms",
]


def _family(ipv6: Any) -> str:
    if ipv6 is True:
        return "ipv6"
    if ipv6 is False:
        return "ipv4"
    return "unknown"


def scan_corridor_traces(
    es,
    *,
    index: str,
    start: str,
    end: str,
    src_ips: List[str],
    dest_ips: List[str],
    ipv6: Optional[bool],
    scan_limit: int = TRACE_SCAN_LIMIT,
    page_size: int = TRACE_PAGE_SIZE,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
        FIRST_HOP_FILTER,
        {"terms": {"src": sorted(set(src_ips))}},
        {"terms": {"dest": sorted(set(dest_ips))}},
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})

    traces: List[Dict[str, Any]] = []
    seen = set()
    duplicates = 0
    search_after: Optional[List[Any]] = None
    pages = 0
    took = 0
    truncated = False
    raw_hits = 0

    while True:
        remaining = scan_limit - raw_hits
        # Ask for one extra document on the final page to detect truncation.
        size = min(page_size, remaining + 1)
        kwargs: Dict[str, Any] = {
            "index": index,
            "size": size,
            "query": {"bool": {"filter": filters}},
            "sort": [{"@timestamp": {"order": "desc"}}, {"source_trace_id": {"order": "asc"}}],
            "_source": _TRACE_FIELDS,
            "track_total_hits": False,
        }
        if search_after is not None:
            kwargs["search_after"] = search_after
        response = es.search(**kwargs)
        pages += 1
        took += int(response.get("took") or 0)
        hits = (response.get("hits") or {}).get("hits") or []
        for hit in hits:
            if raw_hits >= scan_limit:
                truncated = True
                break
            raw_hits += 1
            source = hit.get("_source") or {}
            trace_id = source.get("source_trace_id")
            if not trace_id:
                continue
            if trace_id in seen:
                # Deterministic IDs can repeat across data-stream backing indices.
                duplicates += 1
                continue
            seen.add(trace_id)
            traces.append(source)
        if truncated or len(hits) < size:
            break
        search_after = hits[-1].get("sort")
        if search_after is None:
            break

    return traces, {
        "traces_scanned": len(traces),
        "documents_scanned": raw_hits,
        "duplicate_documents": duplicates,
        "scan_limit": scan_limit,
        "scan_truncated": truncated,
        "pages": pages,
        "elasticsearch_took_ms": took,
        "oldest_scanned": traces[-1].get("@timestamp") if traces else None,
        "newest_scanned": traces[0].get("@timestamp") if traces else None,
    }


def fetch_route_paths(
    es,
    *,
    index: str,
    start: str,
    end: str,
    trace_ids: List[str],
    page_size: int = PATH_PAGE_SIZE,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    """Fetch all observation documents for the given representative traces."""
    docs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if not trace_ids:
        return {}, {"documents": 0, "pages": 0, "elasticsearch_took_ms": 0}
    search_after: Optional[List[Any]] = None
    pages = 0
    took = 0
    count = 0
    while True:
        kwargs: Dict[str, Any] = {
            "index": index,
            "size": page_size,
            "query": {
                "bool": {
                    "filter": [
                        {"range": {"@timestamp": {"gte": start, "lt": end}}},
                        {"terms": {"source_trace_id": sorted(set(trace_ids))}},
                    ]
                }
            },
            "sort": [
                {"source_trace_id": {"order": "asc"}},
                {"from_ttl": {"order": "asc"}},
                {"to_ttl": {"order": "asc"}},
            ],
            "_source": _PATH_FIELDS,
            "track_total_hits": False,
        }
        if search_after is not None:
            kwargs["search_after"] = search_after
        response = es.search(**kwargs)
        pages += 1
        took += int(response.get("took") or 0)
        hits = (response.get("hits") or {}).get("hits") or []
        for hit in hits:
            source = hit.get("_source") or {}
            trace_id = source.get("source_trace_id")
            if trace_id:
                docs[str(trace_id)].append(source)
                count += 1
        if len(hits) < page_size:
            break
        search_after = hits[-1].get("sort")
        if search_after is None:
            break
    return dict(docs), {"documents": count, "pages": pages, "elasticsearch_took_ms": took}


def reconstruct_path(src: Optional[str], docs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Rebuild the ordered relationship chain of one trace.

    The extractor emits (src, TTL 0) -> reply[0], then reply[i-1] -> reply[i].
    Following (to_ip, to_ttl) -> (from_ip, from_ttl) reproduces the original
    reply order, including loops and anomalous TTL ordering. Nothing is
    invented: missing TTLs remain gaps and no destination edge is added.
    """
    unique: List[Dict[str, Any]] = []
    seen = set()
    for doc in docs:
        key = (doc.get("from_ip"), doc.get("from_ttl"), doc.get("to_ip"), doc.get("to_ttl"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(doc)

    remaining = sorted(unique, key=lambda d: (int(d.get("from_ttl") or 0), int(d.get("to_ttl") or 0), str(d.get("to_ip"))))
    chain: List[Dict[str, Any]] = []
    current_ip, current_ttl = src, 0
    while remaining:
        index = next(
            (
                i
                for i, doc in enumerate(remaining)
                if str(doc.get("from_ip")) == str(current_ip) and int(doc.get("from_ttl") or 0) == int(current_ttl)
            ),
            None,
        )
        if index is None:
            break
        doc = remaining.pop(index)
        chain.append(doc)
        current_ip, current_ttl = doc.get("to_ip"), doc.get("to_ttl")

    complete = not remaining
    if remaining:
        # Keep every observed relationship visible even if the chain is
        # ambiguous; ordering of the remainder falls back to TTL order.
        chain.extend(remaining)

    def canon(value: Any) -> Any:
        # Path IPs are canonical so they match topology node IDs.
        return canonical_ip(value) or value if value is not None else None

    relationships = [
        {
            "from_ip": canon(doc.get("from_ip")),
            "to_ip": canon(doc.get("to_ip")),
            "from_ttl": doc.get("from_ttl"),
            "to_ttl": doc.get("to_ttl"),
            "ttl_delta": doc.get("ttl_delta"),
            "adjacency": doc.get("adjacency"),
            "missing_hops": doc.get("missing_hops") or 0,
        }
        for doc in chain
    ]
    hops = [
        {
            "ttl": doc.get("to_ttl"),
            "ip": canon(doc.get("to_ip")),
            "asn": doc.get("to_asn"),
            "source_rtt_ms": doc.get("to_rtt_ms"),
        }
        for doc in chain
    ]
    return {
        "hops": hops,
        "relationships": relationships,
        "path_reconstruction": "complete" if complete else "partial",
        "gap_relationships": sum(1 for rel in relationships if rel["adjacency"] == "gap"),
        "missing_hops": sum(int(rel["missing_hops"] or 0) for rel in relationships),
        "anomalous_relationships": sum(1 for rel in relationships if rel["adjacency"] == "anomalous"),
    }


def as_path_from_hops(hops: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Collapse the per-reply ASN sequence into an AS path.

    Unknown ASNs are skipped (never guessed) and counted, so two routes with
    the same known AS sequence group together while the unknown count stays
    visible.
    """
    path: List[int] = []
    unknown = 0
    for hop in hops:
        asn = hop.get("asn")
        if asn is None:
            unknown += 1
            continue
        asn = int(asn)
        if not path or path[-1] != asn:
            path.append(asn)
    return {"as_path": path, "unknown_asn_replies": unknown}


def _as_path_key(path: List[int]) -> str:
    return " ".join(f"AS{asn}" for asn in path) if path else "(no known ASN)"


def _bucket_plan(
    start: str,
    end: str,
    traces: List[Dict[str, Any]],
    buckets: int,
    now: datetime,
) -> Optional[Dict[str, Any]]:
    window = resolve_window(start, end, now=now)
    basis = "requested_window"
    if window is None:
        stamps = [parse_time(str(t.get("@timestamp")), now=now) for t in traces]
        stamps = [s for s in stamps if s is not None]
        if not stamps:
            return None
        window = (min(stamps), max(stamps))
        basis = "observed_span"
    span = (window[1] - window[0]).total_seconds()
    if span <= 0:
        span = 60.0
    bucket_seconds = max(60, int(math.ceil(span / buckets)))
    count = max(1, int(math.ceil(span / bucket_seconds)))
    return {"start": window[0], "bucket_seconds": bucket_seconds, "count": count, "basis": basis}


def build_corridor_summary(
    es,
    *,
    index: str,
    start: str,
    end: str,
    src_site: Optional[str] = None,
    dest_site: Optional[str] = None,
    ipv6: Optional[bool] = None,
    route_limit: int = 10,
    recent_traces: int = 5,
    buckets: int = 24,
    trace_scan_limit: int = TRACE_SCAN_LIMIT,
    path_route_limit: int = PATH_ROUTE_LIMIT,
    now: Optional[datetime] = None,
    src_netsite: Optional[str] = None,
    dest_netsite: Optional[str] = None,
) -> Dict[str, Any]:
    if not 1 <= route_limit <= MAX_ROUTES:
        raise ValueError(f"route_limit must be between 1 and {MAX_ROUTES}")
    if not 0 <= recent_traces <= MAX_RECENT_TRACES:
        raise ValueError(f"recent_traces must be between 0 and {MAX_RECENT_TRACES}")
    if not 1 <= buckets <= MAX_BUCKETS:
        raise ValueError(f"buckets must be between 1 and {MAX_BUCKETS}")
    now = now or datetime.now(timezone.utc)

    src_resolution = resolve_site(
        es, index=index, start=start, end=end, site_id=src_site, netsite=src_netsite,
        direction="source", ipv6=ipv6,
    )
    dest_resolution = resolve_site(
        es, index=index, start=start, end=end, site_id=dest_site, netsite=dest_netsite,
        direction="destination", ipv6=ipv6,
    )
    resolution = {
        "source": resolution_summary(src_resolution),
        "destination": resolution_summary(dest_resolution),
    }
    retention = retention_status(start, end, now=now, retention=observation_retention(es, index))

    empty_reason = None
    if not src_resolution["resolved"]:
        empty_reason = "source_site_unresolved"
    elif not dest_resolution["resolved"]:
        empty_reason = "destination_site_unresolved"

    if empty_reason:
        traces: List[Dict[str, Any]] = []
        scan_diag: Dict[str, Any] = {
            "traces_scanned": 0,
            "scan_limit": trace_scan_limit,
            "scan_truncated": False,
            "elasticsearch_took_ms": 0,
        }
    else:
        traces, scan_diag = scan_corridor_traces(
            es,
            index=index,
            start=start,
            end=end,
            src_ips=src_resolution["ips"],
            dest_ips=dest_resolution["ips"],
            ipv6=ipv6,
            scan_limit=trace_scan_limit,
        )
        if not traces:
            empty_reason = "no_traces_in_window"

    endpoint_hosts: Dict[Tuple[str, str], Optional[str]] = {}
    for side, res in (("source", src_resolution), ("destination", dest_resolution)):
        for endpoint in res["endpoints"]:
            endpoint_hosts[(side, endpoint["ip"])] = endpoint.get("host")

    # Host pairs and route accumulation from the deduplicated trace scan.
    host_pairs: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    routes: Dict[str, Dict[str, Any]] = {}
    reached_total = 0
    for trace in traces:  # newest first
        ts = trace.get("@timestamp")
        reached = bool(trace.get("destination_reached"))
        reached_total += int(reached)
        family = _family(trace.get("ipv6"))
        pair_key = (str(trace.get("src")), str(trace.get("dest")), family)
        pair = host_pairs.get(pair_key)
        if pair is None:
            pair = {
                "src_ip": pair_key[0],
                "src_host": endpoint_hosts.get(("source", pair_key[0])),
                "dest_ip": pair_key[1],
                "dest_host": endpoint_hosts.get(("destination", pair_key[1])),
                "address_family": family,
                "traces": 0,
                "destination_reached_traces": 0,
                "first_seen": ts,
                "last_seen": ts,
                "_routes": set(),
            }
            host_pairs[pair_key] = pair
        pair["traces"] += 1
        pair["destination_reached_traces"] += int(reached)
        pair["first_seen"] = ts  # iterating newest -> oldest
        route_id = str(trace.get("canonical_route_id") or "")
        pair["_routes"].add(route_id)

        route = routes.get(route_id)
        if route is None:
            route = {
                "route_id": route_id,
                "legacy_route_sha1": trace.get("route_sha1") or "",
                "src": trace.get("src"),
                "dest": trace.get("dest"),
                "ipv6": trace.get("ipv6"),
                "address_family": family,
                "traces": 0,
                "destination_reached_traces": 0,
                "first_seen": ts,
                "last_seen": ts,
                "representative_trace_id": trace.get("source_trace_id"),
                "representative_destination_reached": reached,
                "recent_traces": [],
            }
            routes[route_id] = route
        route["traces"] += 1
        route["destination_reached_traces"] += int(reached)
        route["first_seen"] = ts
        if len(route["recent_traces"]) < recent_traces:
            route["recent_traces"].append(
                {
                    "trace_id": trace.get("source_trace_id"),
                    "timestamp": ts,
                    "src": trace.get("src"),
                    "dest": trace.get("dest"),
                    "ipv6": trace.get("ipv6"),
                    "destination_reached": reached,
                }
            )

    total = len(traces)
    ranked = sorted(routes.values(), key=lambda r: (-r["traces"], r["route_id"]))
    for rank, route in enumerate(ranked, start=1):
        route["rank"] = rank
        route["share"] = round(route["traces"] / total, 6) if total else 0.0

    # Hop paths for the top ranked routes (enough to group most traces by AS path).
    path_routes = ranked[:path_route_limit]
    paths, path_diag = fetch_route_paths(
        es,
        index=index,
        start=start,
        end=end,
        trace_ids=[str(r["representative_trace_id"]) for r in path_routes if r["representative_trace_id"]],
    ) if path_routes else ({}, {"documents": 0, "pages": 0, "elasticsearch_took_ms": 0})

    groups: Dict[str, Dict[str, Any]] = {}
    for route in path_routes:
        docs = paths.get(str(route["representative_trace_id"])) or []
        if not docs:
            route["path"] = None
            continue
        path = reconstruct_path(route["src"], docs)
        as_info = as_path_from_hops(path["hops"])
        route["path"] = path
        route["as_path"] = as_info["as_path"]
        route["unknown_asn_replies"] = as_info["unknown_asn_replies"]
        key = _as_path_key(as_info["as_path"])
        route["as_path_key"] = key
        group = groups.get(key)
        if group is None:
            group = {
                "as_path_key": key,
                "as_path": as_info["as_path"],
                "traces": 0,
                "destination_reached_traces": 0,
                "route_variants": 0,
                "route_ids": [],
                "first_seen": route["first_seen"],
                "last_seen": route["last_seen"],
            }
            groups[key] = group
        group["traces"] += route["traces"]
        group["destination_reached_traces"] += route["destination_reached_traces"]
        group["route_variants"] += 1
        if len(group["route_ids"]) < 25:
            group["route_ids"].append(route["route_id"])
        if route["first_seen"] and (group["first_seen"] is None or route["first_seen"] < group["first_seen"]):
            group["first_seen"] = route["first_seen"]
        if route["last_seen"] and (group["last_seen"] is None or route["last_seen"] > group["last_seen"]):
            group["last_seen"] = route["last_seen"]

    grouped_traces = sum(g["traces"] for g in groups.values())
    as_path_groups = sorted(groups.values(), key=lambda g: (-g["traces"], g["as_path_key"]))
    for rank, group in enumerate(as_path_groups, start=1):
        group["rank"] = rank
        group["share"] = round(group["traces"] / total, 6) if total else 0.0
        # Several router-level variants sharing one AS path means router-only
        # variation inside the same networks.
        group["router_level_variation"] = group["route_variants"] > 1

    top_routes = ranked[:route_limit]
    top_route_ids = {r["route_id"] for r in top_routes}
    route_group = {r["route_id"]: r.get("as_path_key") for r in path_routes}
    top_group_keys = [g["as_path_key"] for g in as_path_groups[:TIMELINE_AS_PATH_GROUPS]]

    timeline: Optional[Dict[str, Any]] = None
    plan = _bucket_plan(start, end, traces, buckets, now) if traces else None
    if plan is not None:
        rows = []
        for i in range(plan["count"]):
            bucket_start = plan["start"].timestamp() + i * plan["bucket_seconds"]
            rows.append(
                {
                    "start": isoformat_z(datetime.fromtimestamp(bucket_start, tz=timezone.utc)),
                    "end": isoformat_z(datetime.fromtimestamp(bucket_start + plan["bucket_seconds"], tz=timezone.utc)),
                    "traces": 0,
                    "destination_reached_traces": 0,
                    "routes": {},
                    "other_routes": 0,
                    "as_paths": {},
                    "other_as_paths": 0,
                    "unclassified_as_path": 0,
                }
            )
        origin = plan["start"].timestamp()
        for trace in traces:
            stamp = parse_time(str(trace.get("@timestamp")), now=now)
            if stamp is None:
                continue
            index = int((stamp.timestamp() - origin) // plan["bucket_seconds"])
            if index < 0 or index >= len(rows):
                continue
            row = rows[index]
            row["traces"] += 1
            row["destination_reached_traces"] += int(bool(trace.get("destination_reached")))
            rid = str(trace.get("canonical_route_id") or "")
            if rid in top_route_ids:
                row["routes"][rid] = row["routes"].get(rid, 0) + 1
            else:
                row["other_routes"] += 1
            key = route_group.get(rid)
            if key is None:
                row["unclassified_as_path"] += 1
            elif key in top_group_keys:
                row["as_paths"][key] = row["as_paths"].get(key, 0) + 1
            else:
                row["other_as_paths"] += 1
        timeline = {
            "basis": plan["basis"],
            "bucket_seconds": plan["bucket_seconds"],
            "route_ids": [r["route_id"] for r in top_routes],
            "as_path_keys": top_group_keys,
            "buckets": rows,
        }

    public_routes = []
    for route in top_routes:
        public_routes.append(
            {
                "rank": route["rank"],
                "route_id": route["route_id"],
                "legacy_route_sha1": route["legacy_route_sha1"],
                "src": route["src"],
                "src_canonical": canonical_ip(str(route["src"])) if route["src"] else None,
                "src_host": endpoint_hosts.get(("source", str(route["src"]))),
                "dest": route["dest"],
                "dest_canonical": canonical_ip(str(route["dest"])) if route["dest"] else None,
                "dest_host": endpoint_hosts.get(("destination", str(route["dest"]))),
                "address_family": route["address_family"],
                "traces": route["traces"],
                "share": route["share"],
                "destination_reached_traces": route["destination_reached_traces"],
                "first_seen": route["first_seen"],
                "last_seen": route["last_seen"],
                "as_path": route.get("as_path"),
                "as_path_key": route.get("as_path_key"),
                "unknown_asn_replies": route.get("unknown_asn_replies"),
                "representative_trace_id": route["representative_trace_id"],
                "representative_destination_reached": route["representative_destination_reached"],
                "path": route.get("path"),
                "recent_traces": route["recent_traces"],
            }
        )

    public_pairs = []
    for pair in sorted(host_pairs.values(), key=lambda p: (-p["traces"], p["src_ip"], p["dest_ip"])):
        routes_seen = pair.pop("_routes")
        pair["route_variants"] = len(routes_seen)
        public_pairs.append(pair)

    first_seen = traces[-1].get("@timestamp") if traces else None
    last_seen = traces[0].get("@timestamp") if traces else None
    took = (
        int(scan_diag.get("elasticsearch_took_ms") or 0)
        + int(path_diag.get("elasticsearch_took_ms") or 0)
    )
    return {
        "site_resolution": resolution,
        "retention": retention,
        "empty_reason": empty_reason,
        "summary": {
            "traces": total,
            "host_pairs": len(public_pairs),
            "route_variants": len(ranked),
            "as_path_variants": len(as_path_groups),
            "destination_reached_traces": reached_total,
            "destination_reached_fraction": round(reached_total / total, 6) if total else None,
            "first_seen": first_seen,
            "last_seen": last_seen,
        },
        "ranking": {
            "basis": "distinct_traces",
            "complete": not scan_diag.get("scan_truncated"),
            "traces_scanned": total,
            "scan_limit": trace_scan_limit,
            "scan_truncated": bool(scan_diag.get("scan_truncated")),
            "oldest_scanned": scan_diag.get("oldest_scanned"),
            "routes_returned": len(public_routes),
        },
        "as_path_grouping": {
            "routes_with_paths": sum(1 for r in path_routes if r.get("path")),
            "path_route_limit": path_route_limit,
            "traces_grouped": grouped_traces,
            "traces_ungrouped": total - grouped_traces,
            "coverage": round(grouped_traces / total, 6) if total else None,
        },
        "host_pairs": public_pairs,
        "routes": public_routes,
        "as_path_groups": as_path_groups,
        "timeline": timeline,
        "diagnostics": {
            "trace_scan": scan_diag,
            "path_fetch": path_diag,
            "elasticsearch_took_ms": took,
        },
    }
