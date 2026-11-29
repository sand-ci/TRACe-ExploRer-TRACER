from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode
from urllib.request import urlopen


def _get_json(
    *,
    base_url: str,
    path: str,
    params: Optional[Dict[str, Any]],
    timeout: float,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    query = f"?{urlencode(params)}" if params else ""
    url = f"{base_url.rstrip('/')}{path}{query}"
    started = time.monotonic()
    with urlopen(url, timeout=timeout) as response:
        payload = response.read()
        status = response.status
    elapsed = time.monotonic() - started
    return json.loads(payload), {
        "url": url,
        "status": status,
        "elapsed_seconds": round(elapsed, 3),
        "response_bytes": len(payload),
    }


def _select_edge(topology: Dict[str, Any], edge_rank: int) -> Dict[str, Any]:
    edges = list(topology.get("edges") or [])
    if not edges:
        raise ValueError("Topology returned no edges")
    ordered = sorted(
        edges,
        key=lambda edge: (
            -int(edge.get("observations", 0)),
            str(edge.get("source", "")),
            str(edge.get("target", "")),
        ),
    )
    if edge_rank < 1 or edge_rank > len(ordered):
        raise ValueError(
            f"edge_rank {edge_rank} is outside the returned topology edge range 1..{len(ordered)}"
        )
    return ordered[edge_rank - 1]


def _select_route(routes: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not routes:
        raise ValueError("Route drill-down returned no routes for the selected edge")
    return sorted(
        routes,
        key=lambda route: (
            -int(route.get("observations", 0)),
            str(route.get("route_id", "")),
        ),
    )[0]


def _select_trace(traces: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not traces:
        raise ValueError("Trace listing returned no traces for the selected route")
    return sorted(
        traces,
        key=lambda trace: (
            str(trace.get("timestamp") or ""),
            str(trace.get("trace_id") or ""),
        ),
        reverse=True,
    )[0]


def _relationship_checks(detail: Dict[str, Any]) -> List[Dict[str, Any]]:
    checks: List[Dict[str, Any]] = []
    relationships = list(detail.get("relationships") or [])

    semantics_ok = True
    for relationship in relationships:
        delta = int(relationship.get("ttl_delta", 0))
        adjacency = relationship.get("adjacency")
        missing = int(relationship.get("missing_hops", 0))

        expected_adjacency = (
            "observed" if delta == 1 else "gap" if delta > 1 else "anomalous"
        )
        expected_missing = max(0, delta - 1)
        if adjacency != expected_adjacency or missing != expected_missing:
            semantics_ok = False
            break

    checks.append(
        {
            "name": "relationship_semantics",
            "passed": semantics_ok,
            "detail": (
                "ttl_delta and missing_hops agree with observed/gap/anomalous semantics"
                if semantics_ok
                else "one or more relationships violate ttl_delta adjacency semantics"
            ),
        }
    )

    hops = list(detail.get("hops") or [])
    checks.append(
        {
            "name": "relationship_count",
            "passed": len(relationships) == len(hops),
            "detail": (
                f"{len(relationships)} relationships for {len(hops)} observed hop replies"
            ),
        }
    )

    rtt_ok = True
    for hop in hops:
        value = hop.get("rtt_ms")
        if value is None:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            rtt_ok = False
            break
        if not math.isfinite(numeric):
            rtt_ok = False
            break

    checks.append(
        {
            "name": "rtt_values",
            "passed": rtt_ok,
            "detail": "all returned rtt_ms values are finite source-to-hop RTTs or null",
        }
    )

    if not bool(detail.get("destination_reached")):
        dest = str(detail.get("dest") or "")
        observed_ips = {str(hop.get("ip") or "") for hop in hops}
        synthetic_destination = (
            bool(dest)
            and dest not in observed_ips
            and any(str(row.get("to_ip") or "") == dest for row in relationships)
        )
        checks.append(
            {
                "name": "incomplete_trace_destination",
                "passed": not synthetic_destination,
                "detail": (
                    "no synthetic final hop-to-destination relationship"
                    if not synthetic_destination
                    else "destination relationship exists even though destination was not observed"
                ),
            }
        )

    return checks


def validate_live_drilldown(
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

    topology_params: Dict[str, Any] = {
        "start": start,
        "end": end,
        "coverage": coverage,
    }
    if ipv6 is not None:
        topology_params["ipv6"] = str(ipv6).lower()

    topology, topology_request = _get_json(
        base_url=base_url,
        path="/api/v2/topology",
        params=topology_params,
        timeout=timeout,
    )
    edge = _select_edge(topology, edge_rank)
    adjacency = str(edge.get("adjacency") or "observed")

    routes, routes_request = _get_json(
        base_url=base_url,
        path="/api/v2/routes",
        params={
            "start": start,
            "end": end,
            "from_ip": edge["source"],
            "to_ip": edge["target"],
            "adjacency": adjacency,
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

    checks: List[Dict[str, Any]] = [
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
        "topology": {
            "resolution": topology.get("resolution"),
            "coverage_actual": topology.get("coverage_actual"),
            "summary": topology.get("summary"),
            "selected_edge": {
                "source": edge.get("source"),
                "target": edge.get("target"),
                "observations": edge.get("observations"),
                "adjacency": adjacency,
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
            "topology": topology_request,
            "routes": routes_request,
            "traces": traces_request,
            "detail": detail_request,
        },
        "checks": checks,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tracer_api.drilldown_validation",
        description=(
            "Validate the live TRACER v2 topology -> route -> trace -> raw-detail chain."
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
        help="1-based rank after sorting returned topology edges by observation count.",
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output")
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    ipv6 = True if args.ipv6 else False if args.ipv4 else None

    try:
        result = validate_live_drilldown(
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
