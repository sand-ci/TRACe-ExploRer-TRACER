from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Optional

from .drilldown_validation import (
    _get_json,
    _relationship_checks,
    _select_edge,
    _select_route,
    _select_trace,
)


def _asn_number(label: Any) -> int:
    value = str(label or "")
    if not value.startswith("AS"):
        raise ValueError(f"Invalid ASN node label: {value!r}")
    try:
        number = int(value[2:])
    except ValueError as exc:
        raise ValueError(f"Invalid ASN node label: {value!r}") from exc
    if number < 1:
        raise ValueError(f"Invalid ASN node label: {value!r}")
    return number


def validate_live_asn_drilldown(
    *,
    base_url: str,
    start: str,
    end: str,
    coverage: int = 90,
    edge_rank: int = 1,
    timeout: float = 120.0,
    ipv6: Optional[bool] = None,
) -> Dict[str, Any]:
    if not 1 <= coverage <= 100:
        raise ValueError("coverage must be between 1 and 100")
    if edge_rank < 1:
        raise ValueError("edge_rank must be at least 1")

    common_params: Dict[str, Any] = {
        "start": start,
        "end": end,
        "coverage": coverage,
    }
    if ipv6 is not None:
        common_params["ipv6"] = str(ipv6).lower()

    router_topology, router_request = _get_json(
        base_url=base_url,
        path="/api/v2/topology",
        params=common_params,
        timeout=timeout,
    )
    asn_topology, asn_request = _get_json(
        base_url=base_url,
        path="/api/v2/topology/asn",
        params=common_params,
        timeout=timeout,
    )

    edge = _select_edge(asn_topology, edge_rank)
    from_asn = _asn_number(edge.get("source"))
    to_asn = _asn_number(edge.get("target"))

    routes, routes_request = _get_json(
        base_url=base_url,
        path="/api/v2/routes",
        params={
            "start": start,
            "end": end,
            "from_asn": from_asn,
            "to_asn": to_asn,
            "adjacency": "observed",
            "limit": 25,
        },
        timeout=timeout,
    )
    selected_route = _select_route(list(routes.get("routes") or []))

    traces, traces_request = _get_json(
        base_url=base_url,
        path="/api/v2/traces",
        params={
            "start": start,
            "end": end,
            "route_id": selected_route["route_id"],
            "limit": 50,
        },
        timeout=timeout,
    )
    selected_trace = _select_trace(list(traces.get("traces") or []))

    detail, detail_request = _get_json(
        base_url=base_url,
        path=f"/api/v2/traces/{selected_trace['trace_id']}",
        params=None,
        timeout=timeout,
    )

    router_summary = router_topology.get("summary") or {}
    asn_summary = asn_topology.get("summary") or {}

    router_nodes = int(router_summary.get("returned_nodes") or 0)
    router_edges = int(router_summary.get("returned_edges") or 0)
    asn_nodes = int(asn_summary.get("returned_nodes") or 0)
    asn_edges = int(asn_summary.get("returned_edges") or 0)

    checks = [
        {
            "name": "asn_resolution",
            "passed": asn_topology.get("resolution") == "asn_observations",
            "detail": f"resolution={asn_topology.get('resolution')}",
        },
        {
            "name": "observed_asn_semantics",
            "passed": str(edge.get("adjacency") or "observed") == "observed",
            "detail": "selected ASN transition is observed-only",
        },
        {
            "name": "inter_as_transition",
            "passed": from_asn != to_asn,
            "detail": f"AS{from_asn} -> AS{to_asn}",
        },
        {
            "name": "asn_graph_is_smaller",
            "passed": asn_nodes < router_nodes and asn_edges < router_edges,
            "detail": (
                f"router={router_nodes} nodes/{router_edges} edges; "
                f"asn={asn_nodes} nodes/{asn_edges} edges"
            ),
        },
        {
            "name": "route_filter_consistency",
            "passed": (
                (routes.get("filters") or {}).get("from_asn") == from_asn
                and (routes.get("filters") or {}).get("to_asn") == to_asn
                and (routes.get("filters") or {}).get("adjacency") == "observed"
            ),
            "detail": str(routes.get("filters")),
        },
        {
            "name": "trace_id_consistency",
            "passed": detail.get("trace_id") == selected_trace.get("trace_id"),
            "detail": (
                f"list={selected_trace.get('trace_id')} detail={detail.get('trace_id')}"
            ),
        },
        {
            "name": "route_id_consistency",
            "passed": detail.get("route_id") == selected_route.get("route_id"),
            "detail": (
                f"route={selected_route.get('route_id')} detail={detail.get('route_id')}"
            ),
        },
        {
            "name": "raw_source_authoritative",
            "passed": bool((detail.get("source") or {}).get("authoritative")),
            "detail": str(detail.get("source")),
        },
    ]
    checks.extend(_relationship_checks(detail))

    passed = all(bool(check["passed"]) for check in checks)

    return {
        "passed": passed,
        "base_url": base_url.rstrip("/"),
        "window": {"start": start, "end": end},
        "coverage": coverage,
        "edge_rank": edge_rank,
        "router_topology": {
            "resolution": router_topology.get("resolution"),
            "coverage_actual": router_topology.get("coverage_actual"),
            "summary": router_summary,
        },
        "asn_topology": {
            "resolution": asn_topology.get("resolution"),
            "coverage_actual": asn_topology.get("coverage_actual"),
            "summary": asn_summary,
            "selected_edge": {
                "source": edge.get("source"),
                "target": edge.get("target"),
                "from_asn": from_asn,
                "to_asn": to_asn,
                "observations": edge.get("observations"),
                "adjacency": edge.get("adjacency") or "observed",
            },
            "reduction": {
                "nodes_ratio": round(asn_nodes / router_nodes, 4) if router_nodes else None,
                "edges_ratio": round(asn_edges / router_edges, 4) if router_edges else None,
                "nodes_reduction_percent": (
                    round((1 - asn_nodes / router_nodes) * 100, 2)
                    if router_nodes
                    else None
                ),
                "edges_reduction_percent": (
                    round((1 - asn_edges / router_edges) * 100, 2)
                    if router_edges
                    else None
                ),
            },
        },
        "route": {
            "returned_routes": (routes.get("summary") or {}).get("returned_routes"),
            "next_cursor_present": routes.get("next_cursor") is not None,
            "selected": selected_route,
        },
        "trace": {
            "returned_traces": (traces.get("summary") or {}).get("returned_traces"),
            "next_cursor_present": traces.get("next_cursor") is not None,
            "selected": selected_trace,
        },
        "detail": {
            "trace_id": detail.get("trace_id"),
            "route_id": detail.get("route_id"),
            "src": detail.get("src"),
            "dest": detail.get("dest"),
            "ipv6": detail.get("ipv6"),
            "destination_reached": detail.get("destination_reached"),
            "hop_count": len(detail.get("hops") or []),
            "relationship_count": len(detail.get("relationships") or []),
            "gap_relationships": sum(
                1
                for row in (detail.get("relationships") or [])
                if row.get("adjacency") == "gap"
            ),
            "anomalous_relationships": sum(
                1
                for row in (detail.get("relationships") or [])
                if row.get("adjacency") == "anomalous"
            ),
            "source": detail.get("source"),
        },
        "requests": {
            "router_topology": router_request,
            "asn_topology": asn_request,
            "routes": routes_request,
            "traces": traces_request,
            "detail": detail_request,
        },
        "checks": checks,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tracer_api.asn_validation",
        description=(
            "Validate the live TRACER v2 ASN overview -> route -> trace -> "
            "raw-detail chain and compare ASN/router graph size."
        ),
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", default="now")
    parser.add_argument("--coverage", type=int, default=90)
    parser.add_argument(
        "--edge-rank",
        type=int,
        default=1,
        help="1-based rank after sorting returned ASN edges by observation count.",
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output")
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    ipv6 = True if args.ipv6 else False if args.ipv4 else None

    try:
        result = validate_live_asn_drilldown(
            base_url=args.base_url,
            start=args.start,
            end=args.end,
            coverage=args.coverage,
            edge_rank=args.edge_rank,
            timeout=args.timeout,
            ipv6=ipv6,
        )
    except ValueError as exc:
        parser.error(str(exc))

    rendered = json.dumps(result, indent=2)
    print(rendered)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"{rendered}\n", encoding="utf-8")

    return 0 if result["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
