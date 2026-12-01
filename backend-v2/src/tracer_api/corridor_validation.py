"""Live, read-only validation of the site-corridor API contracts.

Follows the operator workflow against a running API:

    /api/v2/sites                       recent directory
    /api/v2/corridors                   selected ordered site pair
    /api/v2/corridor/summary            ranked route variants, AS paths, timeline
    /api/v2/routes?sort=observations    independent ranking of the same corridor
    /api/v2/topology (+ /asn)           site-filtered topology
    /api/v2/traces/{trace_id}           authoritative raw evidence

and checks semantic consistency between them. Every stage is requested
``--repetitions`` times so cold and warm latency are both recorded.

Exit status: 0 when every check passes, 2 when a semantic check fails, and
3 when the corridor has no measured evidence in the window (for example a
site that never sources traceroutes); that is a data fact, not a failure.
Prefer fixed ISO windows inside the 48h observation retention so counts
across endpoints are comparable.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .drilldown_validation import _get_json, _relationship_checks
from .sites import canonical_ip


def _canon(value: Any) -> Any:
    return canonical_ip(str(value)) or value if value is not None else None


def _is_fixed_window(start: str, end: str) -> bool:
    return not start.startswith("now") and not end.startswith("now")


def _timed(base_url: str, path: str, params: Optional[Dict[str, Any]], timeout: float, repetitions: int):
    runs = []
    body: Dict[str, Any] = {}
    for _ in range(max(1, repetitions)):
        body, meta = _get_json(base_url=base_url, path=path, params=params, timeout=timeout)
        runs.append(meta)
    return body, {
        "path": path,
        "params": params,
        "latency_seconds": [run["elapsed_seconds"] for run in runs],
        "response_bytes": runs[-1]["response_bytes"],
        "status": runs[-1]["status"],
    }


def _check(name: str, passed: bool, detail: str) -> Dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def summary_checks(summary: Dict[str, Any], *, fixed_window: bool) -> List[Dict[str, Any]]:
    checks: List[Dict[str, Any]] = []
    resolution = summary.get("site_resolution") or {}
    src_ips = set((resolution.get("source") or {}).get("ips") or [])
    dest_ips = set((resolution.get("destination") or {}).get("ips") or [])
    checks.append(_check("sites_resolved", bool(src_ips and dest_ips), f"{len(src_ips)} source / {len(dest_ips)} destination endpoint IPs"))

    routes = summary.get("routes") or []
    traces = int((summary.get("summary") or {}).get("traces") or 0)
    counts = [int(r["traces"]) for r in routes]
    checks.append(_check("route_ranking_monotonic", counts == sorted(counts, reverse=True), f"route trace counts {counts[:10]}"))
    checks.append(_check("route_ranks_sequential", [r["rank"] for r in routes] == list(range(1, len(routes) + 1)), "ranks are 1..N"))
    checks.append(_check("route_traces_bounded", sum(counts) <= traces, f"{sum(counts)} route traces <= {traces} corridor traces"))
    checks.append(
        _check(
            "route_endpoints_in_resolved_sets",
            all(r["src"] in src_ips and r["dest"] in dest_ips for r in routes),
            "every route src/dest belongs to the resolved endpoint sets",
        )
    )
    pair_total = sum(int(p["traces"]) for p in summary.get("host_pairs") or [])
    checks.append(_check("host_pairs_sum_to_traces", pair_total == traces, f"host pairs {pair_total} vs traces {traces}"))

    grouping = summary.get("as_path_grouping") or {}
    group_total = sum(int(g["traces"]) for g in summary.get("as_path_groups") or [])
    checks.append(
        _check("as_path_groups_sum", group_total == int(grouping.get("traces_grouped") or 0), f"groups {group_total} vs grouped {grouping.get('traces_grouped')}")
    )

    timeline = summary.get("timeline")
    if timeline and timeline.get("basis") == "requested_window":
        bucketed = sum(int(b["traces"]) for b in timeline.get("buckets") or [])
        # Relative windows move between the scan and bucketing; allow edge loss there only.
        ok = bucketed == traces if fixed_window else traces - bucketed <= max(2, traces // 100)
        checks.append(_check("timeline_accounts_for_traces", ok, f"timeline {bucketed} vs traces {traces}"))

    semantics_ok = True
    synthetic_dest = False
    for route in routes:
        path = route.get("path") or {}
        for rel in path.get("relationships") or []:
            delta = int(rel.get("ttl_delta") or 0)
            expected = "observed" if delta == 1 else "gap" if delta > 1 else "anomalous"
            if rel.get("adjacency") != expected or int(rel.get("missing_hops") or 0) != max(0, delta - 1):
                semantics_ok = False
        hop_ips = {h.get("ip") for h in path.get("hops") or []}
        if not route.get("representative_destination_reached") and route.get("dest") not in hop_ips:
            if any(rel.get("to_ip") == route.get("dest") for rel in path.get("relationships") or []):
                synthetic_dest = True
    checks.append(_check("route_path_relationship_semantics", semantics_ok, "ttl_delta/adjacency/missing_hops agree on every route path"))
    checks.append(_check("no_synthetic_destination_edges", not synthetic_dest, "incomplete routes have no relationship to the destination"))
    checks.append(_check("ranking_complete", bool((summary.get("ranking") or {}).get("complete")), "corridor scan was not truncated"))
    return checks


def validate_live_corridor(
    *,
    base_url: str,
    src_site: str,
    dest_site: str,
    start: str,
    end: str,
    ipv6: Optional[bool],
    route_limit: int,
    repetitions: int,
    timeout: float,
) -> Dict[str, Any]:
    stages: Dict[str, Any] = {}
    checks: List[Dict[str, Any]] = []
    family = {} if ipv6 is None else {"ipv6": str(ipv6).lower()}
    fixed_window = _is_fixed_window(start, end)

    directory, stages["sites_directory"] = _timed(base_url, "/api/v2/sites", {"limit": 500, **family}, timeout, repetitions)
    listed = {row["site_id"] for row in directory.get("sites") or []}
    checks.append(_check("directory_lists_source", src_site in listed, f"{src_site} in recent directory (informational for older windows)"))
    checks.append(_check("directory_truncation_reported", "scan_truncated" in (directory.get("diagnostics") or {}), "directory reports scan truncation"))

    window = {"start": start, "end": end, **family}
    corridors, stages["corridors"] = _timed(
        base_url, "/api/v2/corridors", {**window, "src_site": src_site, "dest_site": dest_site}, timeout, repetitions
    )
    rows = corridors.get("corridors") or []
    checks.append(
        _check(
            "corridor_found",
            len(rows) == 1 and rows[0]["source"]["site_id"] == src_site and rows[0]["destination"]["site_id"] == dest_site,
            f"{len(rows)} corridor rows",
        )
    )

    summary, stages["corridor_summary"] = _timed(
        base_url,
        "/api/v2/corridor/summary",
        {**window, "src_site": src_site, "dest_site": dest_site, "route_limit": route_limit},
        timeout,
        repetitions,
    )
    checks.extend(summary_checks(summary, fixed_window=fixed_window))
    traces = int((summary.get("summary") or {}).get("traces") or 0)
    if rows:
        corridor_traces = int(rows[0]["trace_count"])
        ok = corridor_traces == traces if fixed_window else abs(corridor_traces - traces) <= max(2, traces // 100)
        checks.append(_check("corridor_and_summary_trace_counts", ok, f"/corridors {corridor_traces} vs summary {traces}"))

    ranked, stages["routes_ranked"] = _timed(
        base_url,
        "/api/v2/routes",
        {**window, "src_site": src_site, "dest_site": dest_site, "sort": "observations", "limit": route_limit},
        timeout,
        repetitions,
    )
    summary_counts = [(r["route_id"], r["traces"]) for r in summary.get("routes") or []]
    route_counts = [(r["route_id"], r["observations"]) for r in ranked.get("routes") or []]
    if fixed_window:
        agree = summary_counts == route_counts
    else:
        # Relative windows move between requests; compare count sequences loosely.
        agree = [c for _, c in summary_counts][:3] == [c for _, c in route_counts][:3] or bool(
            {rid for rid, _ in summary_counts[:3]} & {rid for rid, _ in route_counts[:3]}
        )
    checks.append(_check("summary_and_routes_rank_agree", agree, "corridor summary and /routes?sort=observations rankings agree"))

    topology, stages["topology_router"] = _timed(
        base_url, "/api/v2/topology", {**window, "src_site": src_site, "dest_site": dest_site, "coverage": 100}, timeout, repetitions
    )
    checks.append(_check("topology_uses_observations", topology.get("resolution") == "edge_observations", str(topology.get("resolution"))))
    src_ips = set(((summary.get("site_resolution") or {}).get("source") or {}).get("ips_canonical") or [])
    node_ids = {_canon(node["id"]) for node in topology.get("nodes") or []}
    checks.append(_check("topology_contains_source_endpoint", bool(src_ips & node_ids) or not traces, "a resolved source IP is a topology node"))

    _, stages["topology_asn"] = _timed(
        base_url, "/api/v2/topology/asn", {**window, "src_site": src_site, "dest_site": dest_site, "coverage": 100}, timeout, repetitions
    )

    raw_evidence: Dict[str, Any] = {}
    routes = summary.get("routes") or []
    if routes:
        top = routes[0]
        detail, stages["raw_trace_detail"] = _timed(
            base_url, f"/api/v2/traces/{top['representative_trace_id']}", None, timeout, 1
        )
        checks.extend(_relationship_checks(detail))
        derived_hops = [(h["ttl"], _canon(h["ip"])) for h in (top.get("path") or {}).get("hops") or []]
        raw_hops = [(h["ttl"], _canon(h["ip"])) for h in detail.get("hops") or []]
        checks.append(_check("derived_path_matches_raw_trace", derived_hops == raw_hops, f"{len(derived_hops)} derived vs {len(raw_hops)} raw replies"))
        checks.append(_check("raw_route_id_matches", detail.get("route_id") == top["route_id"], "canonical route ID matches raw trace"))
        checks.append(
            _check(
                "raw_destination_reached_matches",
                bool(detail.get("destination_reached")) == bool(top.get("representative_destination_reached")),
                f"raw destination_reached={detail.get('destination_reached')}",
            )
        )
        checks.append(_check("raw_source_authoritative", bool((detail.get("source") or {}).get("authoritative")), "raw ps_trace source"))
        raw_evidence = {"trace_id": detail.get("trace_id"), "route_id": detail.get("route_id")}

    passed = all(check["passed"] for check in checks if check["name"] != "directory_lists_source")
    no_evidence = traces == 0
    return {
        "status": "no_evidence" if no_evidence else ("passed" if passed else "failed"),
        "window": {"start": start, "end": end, "fixed": fixed_window},
        "corridor": {"src_site": src_site, "dest_site": dest_site, "ipv6": ipv6},
        "summary": summary.get("summary"),
        "ranking": summary.get("ranking"),
        "as_path_grouping": summary.get("as_path_grouping"),
        "top_routes": [
            {k: r.get(k) for k in ("rank", "route_id", "traces", "share", "as_path_key", "src_host", "dest_host")}
            for r in routes[:5]
        ],
        "raw_evidence": raw_evidence,
        "stages": stages,
        "checks": checks,
        "passed": passed and not no_evidence,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate TRACER site-corridor API contracts against a running API (read-only).")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--src-site", required=True)
    parser.add_argument("--dest-site", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", default="now")
    parser.add_argument("--route-limit", type=int, default=10)
    parser.add_argument("--repetitions", type=int, default=2, help="requests per stage; first is cold, later are warm")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output")
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    ipv6 = True if args.ipv6 else False if args.ipv4 else None
    result = validate_live_corridor(
        base_url=args.base_url,
        src_site=args.src_site,
        dest_site=args.dest_site,
        start=args.start,
        end=args.end,
        ipv6=ipv6,
        route_limit=args.route_limit,
        repetitions=args.repetitions,
        timeout=args.timeout,
    )
    text = json.dumps(result, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return {"passed": 0, "failed": 2, "no_evidence": 3}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
