"""Before/after comparison of one site corridor.

    site pair + two periods
      -> one endpoint resolution over the span of both periods
      -> host pairs measured in both periods (default)
      -> per-period trace shares of routers, observed relationships, gaps,
         ASNs and AS transitions
      -> shared / gained / lost / shifted status + verdict
      -> raw-trace evidence for every gained or lost item

Design decisions (recorded in backend-v2/README.md):

* Canonical route IDs are not compared: missing-reply patterns make many
  traces unique, so the comparison counts routers, relationships, ASNs and AS
  transitions as shares of each period's traces.
* Endpoints are resolved once over both periods so endpoint churn cannot look
  like a route change.
* By default only host pairs measured in both periods are compared, because
  different host pairs of one site pair often take different networks; a
  change in which pairs were measured would otherwise look like a route change.
* Shares are per trace, so periods of different lengths compare fairly.
* Gap relationships are reported separately and never count as links;
  nothing is inferred toward an unreached destination.
* source_rtt_ms medians are source -> hop RTT, not link latency.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .corridors import scan_host_pairs
from .endpoints import FIRST_HOP_FILTER
from .site_resolution import resolution_summary, resolve_site
from .sites import canonical_ip
from .window import observation_retention, parse_time, retention_status


DEFAULT_MIN_SHARE = 0.05
# Hysteresis: "gained"/"lost" also require the item to be essentially absent
# (below min_share * ABSENT_FRACTION) in the other period. Live data showed a
# single cut-off turning ECMP jitter (e.g. 5.5% -> 4.6%) into false changes.
ABSENT_FRACTION = 0.2
MIN_SHARE_RANGE = (0.01, 0.5)
MAX_PAIR_CLAUSES = 500
ITEM_SCAN_LIMIT = 5000
COMPOSITE_PAGE = 1000
EVIDENCE_ITEMS = 25
EVIDENCE_TRACES = 3
LOW_VOLUME_TRACES = 30
MIX_COVERAGE_CAVEAT = 0.8

_TRACE_CARDINALITY = {"cardinality": {"field": "source_trace_id", "precision_threshold": 40000}}


def _family(ipv6: Any) -> str:
    return "ipv6" if ipv6 is True else "ipv4" if ipv6 is False else "unknown"


def _canon(value: Any) -> Any:
    if value is None:
        return None
    return canonical_ip(str(value)) or str(value)


def _parse_period(start: str, end: str, name: str, now: datetime) -> Tuple[datetime, datetime]:
    start_dt = parse_time(start, now=now)
    end_dt = parse_time(end, now=now)
    if start_dt is None or end_dt is None:
        raise ValueError(f"{name} period must use ISO-8601 timestamps or now / now-<n>[smhd]")
    if end_dt <= start_dt:
        raise ValueError(f"{name} period must end after it starts")
    return start_dt, end_dt


def _composite_rows(
    es,
    *,
    index: str,
    filters: List[Dict[str, Any]],
    sources: List[Dict[str, Any]],
    aggs: Dict[str, Any],
    limit: int = ITEM_SCAN_LIMIT,
) -> Tuple[List[Dict[str, Any]], bool, int]:
    """Page a composite aggregation; returns (buckets, truncated, took_ms)."""
    rows: List[Dict[str, Any]] = []
    after: Optional[Dict[str, Any]] = None
    took = 0
    truncated = False
    while True:
        remaining = limit - len(rows)
        if remaining <= 0:
            if after is not None:
                probe = es.search(
                    index=index,
                    size=0,
                    query={"bool": {"filter": filters}},
                    aggs={"rows": {"composite": {"size": 1, "sources": sources, "after": after}}},
                    track_total_hits=False,
                )
                took += int(probe.get("took") or 0)
                truncated = bool(((probe.get("aggregations") or {}).get("rows") or {}).get("buckets"))
            break
        size = min(COMPOSITE_PAGE, remaining)
        composite: Dict[str, Any] = {"size": size, "sources": sources}
        if after is not None:
            composite["after"] = after
        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={"rows": {"composite": composite, "aggs": aggs}},
            track_total_hits=False,
        )
        took += int(response.get("took") or 0)
        aggregation = (response.get("aggregations") or {}).get("rows") or {}
        buckets = aggregation.get("buckets") or []
        rows.extend(buckets)
        after = aggregation.get("after_key")
        if not buckets or after is None or len(buckets) < size:
            break
    return rows, truncated, took


def _pair_filter(pairs: List[Tuple[str, str, Any]]) -> Dict[str, Any]:
    clauses = []
    for src, dest, ipv6 in pairs:
        must: List[Dict[str, Any]] = [{"term": {"src": src}}, {"term": {"dest": dest}}]
        if ipv6 is not None:
            must.append({"term": {"ipv6": ipv6}})
        clauses.append({"bool": {"filter": must}})
    return {"bool": {"should": clauses, "minimum_should_match": 1}}


def _period_measurements(
    es,
    *,
    index: str,
    start: str,
    end: str,
    base_filters: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Trace shares of every comparison dimension for one period."""
    period = [{"range": {"@timestamp": {"gte": start, "lt": end}}}] + base_filters
    took = 0

    first_hop, fh_truncated, t = _composite_rows(
        es,
        index=index,
        filters=period + [FIRST_HOP_FILTER],
        sources=[{"reached": {"terms": {"field": "destination_reached", "missing_bucket": True}}}],
        aggs={},
        limit=10,
    )
    took += t
    traces = sum(int(b.get("doc_count") or 0) for b in first_hop)
    reached = sum(int(b.get("doc_count") or 0) for b in first_hop if (b.get("key") or {}).get("reached") is True)

    routers, r_trunc, t = _composite_rows(
        es,
        index=index,
        filters=period,
        sources=[{"ip": {"terms": {"field": "to_ip"}}}],
        aggs={
            "traces": _TRACE_CARDINALITY,
            "rtt": {"percentiles": {"field": "to_rtt_ms", "percents": [50]}},
            "asn": {"min": {"field": "to_asn"}},
        },
    )
    took += t
    relationships, rel_trunc, t = _composite_rows(
        es,
        index=index,
        filters=period,
        sources=[
            {"from_ip": {"terms": {"field": "from_ip"}}},
            {"to_ip": {"terms": {"field": "to_ip"}}},
            {"adjacency": {"terms": {"field": "adjacency"}}},
        ],
        aggs={"traces": _TRACE_CARDINALITY},
    )
    took += t
    asns, asn_trunc, t = _composite_rows(
        es,
        index=index,
        filters=period + [{"exists": {"field": "to_asn"}}],
        sources=[{"asn": {"terms": {"field": "to_asn"}}}],
        aggs={"traces": _TRACE_CARDINALITY},
    )
    took += t
    transitions, tr_trunc, t = _composite_rows(
        es,
        index=index,
        filters=period
        + [
            {"term": {"adjacency": "observed"}},
            {"exists": {"field": "from_asn"}},
            {"exists": {"field": "to_asn"}},
        ],
        sources=[{"from_asn": {"terms": {"field": "from_asn"}}}, {"to_asn": {"terms": {"field": "to_asn"}}}],
        aggs={"traces": _TRACE_CARDINALITY},
    )
    took += t

    def traces_of(bucket: Dict[str, Any]) -> int:
        return int(round(((bucket.get("traces") or {}).get("value")) or 0))

    router_map: Dict[str, Dict[str, Any]] = {}
    for bucket in routers:
        ip = _canon((bucket.get("key") or {}).get("ip"))
        if not ip:
            continue
        median = ((bucket.get("rtt") or {}).get("values") or {}).get("50.0")
        asn = (bucket.get("asn") or {}).get("value")
        router_map[ip] = {
            "traces": traces_of(bucket),
            "median_source_rtt_ms": round(float(median), 3) if median is not None else None,
            "asn": int(asn) if asn is not None else None,
        }

    observed: Dict[Tuple[str, str], int] = {}
    gaps: Dict[Tuple[str, str], int] = {}
    anomalous: Dict[Tuple[str, str], int] = {}
    for bucket in relationships:
        key = bucket.get("key") or {}
        pair = (_canon(key.get("from_ip")), _canon(key.get("to_ip")))
        target = {"observed": observed, "gap": gaps}.get(key.get("adjacency"), anomalous)
        target[pair] = target.get(pair, 0) + traces_of(bucket)

    asn_map = {int((b.get("key") or {}).get("asn")): traces_of(b) for b in asns if (b.get("key") or {}).get("asn") is not None}
    transition_map: Dict[Tuple[int, int], int] = {}
    for bucket in transitions:
        key = bucket.get("key") or {}
        a, b = key.get("from_asn"), key.get("to_asn")
        if a is None or b is None or int(a) == int(b):
            continue  # same-AS hops are internal topology, not AS transitions
        transition_map[(int(a), int(b))] = traces_of(bucket)

    return {
        "start": start,
        "end": end,
        "traces": traces,
        "destination_reached_traces": reached,
        "routers": router_map,
        "observed": observed,
        "gaps": gaps,
        "anomalous": anomalous,
        "asns": asn_map,
        "transitions": transition_map,
        "truncated": {
            "first_hop": fh_truncated,
            "routers": r_trunc,
            "relationships": rel_trunc,
            "asns": asn_trunc,
            "as_transitions": tr_trunc,
        },
        "elasticsearch_took_ms": took,
    }


def status_for(before: float, after: float, threshold: float) -> str:
    """Classify one item's share change between periods.

    gained:  present after (>= threshold) and absent before (< threshold * ABSENT_FRACTION)
    lost:    the mirror image
    shifted: otherwise, if the share moved by >= threshold
    shared:  otherwise, present in at least one period
    minor:   below threshold in both periods
    """
    absent = threshold * ABSENT_FRACTION
    if after >= threshold and before < absent:
        return "gained"
    if before >= threshold and after < absent:
        return "lost"
    if abs(after - before) >= threshold:
        return "shifted"
    if before >= threshold or after >= threshold:
        return "shared"
    return "minor"


_status = status_for


_STATUS_ORDER = {"gained": 0, "lost": 1, "shifted": 2, "shared": 3, "minor": 4}


def _compare(
    keys: List[Any],
    before_counts: Callable[[Any], int],
    after_counts: Callable[[Any], int],
    before_total: int,
    after_total: int,
    threshold: float,
    describe: Callable[[Any], Dict[str, Any]],
    extra: Optional[Callable[[Any, str], Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    rows = []
    for key in keys:
        b, a = before_counts(key), after_counts(key)
        sb = b / before_total if before_total else 0.0
        sa = a / after_total if after_total else 0.0
        row = dict(describe(key))
        before_side: Dict[str, Any] = {"traces": b, "share": round(sb, 6)}
        after_side: Dict[str, Any] = {"traces": a, "share": round(sa, 6)}
        if extra is not None:
            before_side.update(extra(key, "before"))
            after_side.update(extra(key, "after"))
        row.update(
            {
                "before": before_side,
                "after": after_side,
                "share_delta": round(sa - sb, 6),
                "status": _status(sb, sa, threshold),
            }
        )
        rows.append(row)
    rows.sort(key=lambda r: (_STATUS_ORDER[r["status"]], -abs(r["share_delta"]), str(r.get("id"))))
    return rows


def _evidence(
    es,
    *,
    index: str,
    start: str,
    end: str,
    base_filters: List[Dict[str, Any]],
    clauses: List[Tuple[str, Dict[str, Any]]],
) -> Dict[str, List[Dict[str, Any]]]:
    """Recent trace IDs per item key from one period (one search per call)."""
    if not clauses:
        return {}
    filters_agg = {key: clause for key, clause in clauses}
    response = es.search(
        index=index,
        size=0,
        query={"bool": {"filter": [{"range": {"@timestamp": {"gte": start, "lt": end}}}] + base_filters}},
        aggs={
            "evidence": {
                "filters": {"filters": filters_agg},
                "aggs": {
                    "recent": {
                        "top_hits": {
                            "size": EVIDENCE_TRACES * 4,
                            "sort": [{"@timestamp": {"order": "desc"}}],
                            "_source": {"includes": ["source_trace_id", "@timestamp"]},
                        }
                    }
                },
            }
        },
        track_total_hits=False,
    )
    buckets = (((response.get("aggregations") or {}).get("evidence") or {}).get("buckets")) or {}
    result: Dict[str, List[Dict[str, Any]]] = {}
    for key, bucket in buckets.items():
        seen = []
        for hit in ((bucket.get("recent") or {}).get("hits") or {}).get("hits") or []:
            source = hit.get("_source") or {}
            trace_id = source.get("source_trace_id")
            if trace_id and trace_id not in {s["trace_id"] for s in seen}:
                seen.append({"trace_id": trace_id, "timestamp": source.get("@timestamp")})
            if len(seen) >= EVIDENCE_TRACES:
                break
        result[key] = seen
    return result


def build_corridor_comparison(
    es,
    *,
    index: str,
    src_site: Optional[str] = None,
    dest_site: Optional[str] = None,
    before_start: str,
    before_end: str,
    after_start: str,
    after_end: str,
    ipv6: Optional[bool] = None,
    min_share: float = DEFAULT_MIN_SHARE,
    common_host_pairs: bool = True,
    now: Optional[datetime] = None,
    src_netsite: Optional[str] = None,
    dest_netsite: Optional[str] = None,
) -> Dict[str, Any]:
    if not MIN_SHARE_RANGE[0] <= min_share <= MIN_SHARE_RANGE[1]:
        raise ValueError(f"min_share must be between {MIN_SHARE_RANGE[0]} and {MIN_SHARE_RANGE[1]}")
    now = now or datetime.now(timezone.utc)
    before_window = _parse_period(before_start, before_end, "before", now)
    after_window = _parse_period(after_start, after_end, "after", now)

    # One resolution over the span of both periods.
    span_start = before_start if before_window[0] <= after_window[0] else after_start
    span_end = before_end if before_window[1] >= after_window[1] else after_end
    src = resolve_site(
        es, index=index, start=span_start, end=span_end, site_id=src_site, netsite=src_netsite,
        direction="source", ipv6=ipv6,
    )
    dest = resolve_site(
        es, index=index, start=span_start, end=span_end, site_id=dest_site, netsite=dest_netsite,
        direction="destination", ipv6=ipv6,
    )

    stream_retention = observation_retention(es, index)
    result: Dict[str, Any] = {
        "site_resolution": {"source": resolution_summary(src), "destination": resolution_summary(dest)},
        "resolution_window": {"start": span_start, "end": span_end},
        "parameters": {
            "min_share": min_share,
            "absent_share": round(min_share * ABSENT_FRACTION, 6),
            "common_host_pairs": common_host_pairs,
        },
        "periods_overlap": before_window[0] < after_window[1] and after_window[0] < before_window[1],
        "retention": {
            "before": retention_status(before_start, before_end, now=now, retention=stream_retention),
            "after": retention_status(after_start, after_end, now=now, retention=stream_retention),
        },
        "empty_reason": None,
    }

    def empty(reason: str) -> Dict[str, Any]:
        result.update(
            {
                "empty_reason": reason,
                "periods": {},
                "verdict": {"kind": "insufficient_data", "caveats": []},
                "asns": [], "as_transitions": [], "routers": [], "relationships": [], "gaps": [],
                "diagnostics": {},
            }
        )
        return result

    if not src["resolved"]:
        return empty("source_site_unresolved")
    if not dest["resolved"]:
        return empty("destination_site_unresolved")

    endpoint_filters: List[Dict[str, Any]] = [
        {"terms": {"src": sorted(set(src["ips"]))}},
        {"terms": {"dest": sorted(set(dest["ips"]))}},
    ]
    if ipv6 is not None:
        endpoint_filters.append({"term": {"ipv6": ipv6}})
    hosts = {(side, e["ip"]): e.get("host") for side, res in (("src", src), ("dest", dest)) for e in res["endpoints"]}

    periods = {"before": (before_start, before_end), "after": (after_start, after_end)}

    def host_pairs(name: str):
        start, end = periods[name]
        return scan_host_pairs(
            es,
            index=index,
            filters=[{"range": {"@timestamp": {"gte": start, "lt": end}}}, FIRST_HOP_FILTER] + endpoint_filters,
        )

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="tracer-compare") as pool:
        pair_scans = dict(zip(periods, pool.map(host_pairs, periods)))

    def pair_key(pair: Dict[str, Any]) -> Tuple[str, str, Any]:
        return (pair["src"], pair["dest"], pair["ipv6"])

    pair_sets = {name: {pair_key(p): p for p in scan[0]} for name, scan in pair_scans.items()}
    common = sorted(set(pair_sets["before"]) & set(pair_sets["after"]), key=str)

    def public_pair(key: Tuple[str, str, Any], name: str) -> Dict[str, Any]:
        pair = pair_sets[name].get(key)
        return {
            "src_ip": key[0], "src_host": hosts.get(("src", key[0])),
            "dest_ip": key[1], "dest_host": hosts.get(("dest", key[1])),
            "address_family": _family(key[2]),
            "traces": pair["trace_count"] if pair else 0,
        }

    period_info: Dict[str, Dict[str, Any]] = {}
    for name in periods:
        compared = set(common) if common_host_pairs else set(pair_sets[name])
        total = sum(p["trace_count"] for p in pair_sets[name].values())
        compared_traces = sum(pair_sets[name][k]["trace_count"] for k in compared if k in pair_sets[name])
        period_info[name] = {
            "start": periods[name][0],
            "end": periods[name][1],
            "host_pairs_measured": len(pair_sets[name]),
            "traces_measured": total,
            "traces_compared": compared_traces,
            "compared_fraction": round(compared_traces / total, 6) if total else None,
            "excluded_host_pairs": [
                public_pair(k, name) for k in sorted(set(pair_sets[name]) - compared, key=str)
            ][:50],
            "host_pair_scan_truncated": pair_scans[name][1]["scan_truncated"],
        }

    compare_keys = common if common_host_pairs else sorted(set(pair_sets["before"]) | set(pair_sets["after"]), key=str)
    if not compare_keys:
        empty("no_common_host_pairs" if common_host_pairs else "no_traces_in_periods")
        result["periods"] = period_info
        return result

    if len(compare_keys) <= MAX_PAIR_CLAUSES:
        base_filters = endpoint_filters + [_pair_filter(compare_keys)]
    else:  # fall back to IP sets of the compared pairs (superset, reported)
        base_filters = [
            {"terms": {"src": sorted({k[0] for k in compare_keys})}},
            {"terms": {"dest": sorted({k[1] for k in compare_keys})}},
        ] + ([{"term": {"ipv6": ipv6}}] if ipv6 is not None else [])

    def measure(name: str):
        start, end = periods[name]
        return _period_measurements(es, index=index, start=start, end=end, base_filters=base_filters)

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="tracer-compare") as pool:
        measured = dict(zip(periods, pool.map(measure, periods)))
    before, after = measured["before"], measured["after"]
    tb, ta = before["traces"], after["traces"]
    threshold = min_share

    for name, data in measured.items():
        period_info[name].update(
            {
                "traces": data["traces"],
                "destination_reached_traces": data["destination_reached_traces"],
                "destination_reached_fraction": round(data["destination_reached_traces"] / data["traces"], 6)
                if data["traces"] else None,
                "host_pairs_compared": [public_pair(k, name) for k in compare_keys if k in pair_sets[name]],
            }
        )

    def rtt(key: str, side: str) -> Dict[str, Any]:
        info = measured[side]["routers"].get(key) or {}
        return {"median_source_rtt_ms": info.get("median_source_rtt_ms")}

    routers = _compare(
        sorted(set(before["routers"]) | set(after["routers"])),
        lambda k: before["routers"].get(k, {}).get("traces", 0),
        lambda k: after["routers"].get(k, {}).get("traces", 0),
        tb, ta, threshold,
        lambda k: {
            "id": k,
            "ip": k,
            "asn": (after["routers"].get(k) or before["routers"].get(k) or {}).get("asn"),
        },
        rtt,
    )

    def relation_rows(attr: str, adjacency: str) -> List[Dict[str, Any]]:
        return _compare(
            sorted(set(before[attr]) | set(after[attr])),
            lambda k: before[attr].get(k, 0),
            lambda k: after[attr].get(k, 0),
            tb, ta, threshold,
            lambda k: {"id": f"{k[0]}->{k[1]}", "from_ip": k[0], "to_ip": k[1], "adjacency": adjacency},
        )

    relationships = relation_rows("observed", "observed")
    gaps = relation_rows("gaps", "gap")
    asns = _compare(
        sorted(set(before["asns"]) | set(after["asns"])),
        lambda k: before["asns"].get(k, 0),
        lambda k: after["asns"].get(k, 0),
        tb, ta, threshold,
        lambda k: {"id": f"AS{k}", "asn": k},
    )
    transitions = _compare(
        sorted(set(before["transitions"]) | set(after["transitions"])),
        lambda k: before["transitions"].get(k, 0),
        lambda k: after["transitions"].get(k, 0),
        tb, ta, threshold,
        lambda k: {"id": f"AS{k[0]}->AS{k[1]}", "from_asn": k[0], "to_asn": k[1]},
    )

    # Raw evidence for gained (after period) and lost (before period) items.
    def evidence_clauses(status: str) -> List[Tuple[str, Dict[str, Any]]]:
        clauses: List[Tuple[str, Dict[str, Any]]] = []
        for row in [r for r in routers if r["status"] == status][:EVIDENCE_ITEMS]:
            clauses.append((f"router|{row['ip']}", {"term": {"to_ip": row["ip"]}}))
        for row in [r for r in relationships if r["status"] == status][:EVIDENCE_ITEMS]:
            clauses.append(
                (
                    f"rel|{row['id']}",
                    {"bool": {"filter": [
                        {"term": {"from_ip": row["from_ip"]}},
                        {"term": {"to_ip": row["to_ip"]}},
                        {"term": {"adjacency": "observed"}},
                    ]}},
                )
            )
        for row in [r for r in asns if r["status"] == status][:EVIDENCE_ITEMS]:
            clauses.append((f"asn|{row['asn']}", {"term": {"to_asn": row["asn"]}}))
        for row in [r for r in transitions if r["status"] == status][:EVIDENCE_ITEMS]:
            clauses.append(
                (
                    f"tr|{row['id']}",
                    {"bool": {"filter": [
                        {"term": {"from_asn": row["from_asn"]}},
                        {"term": {"to_asn": row["to_asn"]}},
                        {"term": {"adjacency": "observed"}},
                    ]}},
                )
            )
        return clauses

    evidence: Dict[str, List[Dict[str, Any]]] = {}
    for status, name in (("gained", "after"), ("lost", "before")):
        found = _evidence(
            es, index=index, start=periods[name][0], end=periods[name][1],
            base_filters=base_filters, clauses=evidence_clauses(status),
        )
        for key, traces in found.items():
            evidence[key] = [dict(t, period=name) for t in traces]

    def attach(rows: List[Dict[str, Any]], prefix: str, key: Callable[[Dict[str, Any]], str]) -> None:
        for row in rows:
            if row["status"] in ("gained", "lost"):
                row["evidence"] = evidence.get(f"{prefix}|{key(row)}", [])

    attach(routers, "router", lambda r: r["ip"])
    attach(relationships, "rel", lambda r: r["id"])
    attach(asns, "asn", lambda r: str(r["asn"]))
    attach(transitions, "tr", lambda r: r["id"])

    def count(rows: List[Dict[str, Any]], *statuses: str) -> int:
        return sum(1 for r in rows if r["status"] in statuses)

    as_changes = count(asns, "gained", "lost") + count(transitions, "gained", "lost")
    router_changes = count(routers, "gained", "lost") + count(relationships, "gained", "lost")
    shifted = sum(count(rows, "shifted") for rows in (asns, transitions, routers, relationships))
    kind = (
        "as_path_change" if as_changes
        else "router_change" if router_changes
        else "share_shift" if shifted
        else "stable"
    )

    caveats: List[Dict[str, Any]] = []
    for name in periods:
        fraction = period_info[name]["compared_fraction"]
        if common_host_pairs and fraction is not None and fraction < MIX_COVERAGE_CAVEAT:
            caveats.append(
                {
                    "code": "partial_host_pair_coverage",
                    "period": name,
                    "message": f"Only {fraction:.0%} of {name}-period traces come from host pairs measured in both periods.",
                }
            )
        if measured[name]["traces"] < LOW_VOLUME_TRACES:
            caveats.append(
                {
                    "code": "low_volume",
                    "period": name,
                    "message": f"Only {measured[name]['traces']} traces in the {name} period; shares are noisy.",
                }
            )
        if any(measured[name]["truncated"].values()):
            caveats.append({"code": "scan_truncated", "period": name, "message": "A comparison scan hit its limit."})
    if not common_host_pairs:
        b_mix = {k: p["trace_count"] / max(1, period_info["before"]["traces_measured"]) for k, p in pair_sets["before"].items()}
        a_mix = {k: p["trace_count"] / max(1, period_info["after"]["traces_measured"]) for k, p in pair_sets["after"].items()}
        distance = 0.5 * sum(abs(b_mix.get(k, 0.0) - a_mix.get(k, 0.0)) for k in set(b_mix) | set(a_mix))
        if distance >= 0.2:
            caveats.append(
                {
                    "code": "host_pair_mix_changed",
                    "message": f"The measured host-pair mix changed (total variation {distance:.2f}); differences may reflect different host pairs, not a route change.",
                }
            )
    if result["periods_overlap"]:
        caveats.append({"code": "periods_overlap", "message": "The before and after periods overlap."})

    result.update(
        {
            "periods": period_info,
            "verdict": {
                "kind": kind,
                "as_level_changes": as_changes,
                "router_level_changes": router_changes,
                "shifted_items": shifted,
                "rule": (
                    "as_path_change if any ASN or AS transition is gained/lost; otherwise router_change if any "
                    "router or observed relationship is gained/lost; otherwise share_shift if any item's share "
                    "moved by >= min_share; otherwise stable. gained/lost require share >= min_share in one "
                    "period and < absent_share in the other"
                ),
                "caveats": caveats,
            },
            "asns": asns,
            "as_transitions": transitions,
            "routers": routers,
            "relationships": relationships,
            "gaps": gaps,
            "diagnostics": {
                name: {
                    "truncated": measured[name]["truncated"],
                    "anomalous_relationships": len(measured[name]["anomalous"]),
                    "elasticsearch_took_ms": measured[name]["elasticsearch_took_ms"],
                }
                for name in periods
            },
        }
    )
    return result
