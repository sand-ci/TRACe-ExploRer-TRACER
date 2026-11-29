from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlencode
from urllib.request import urlopen


DEFAULT_LIMITS = (10, 25, 50)


def _request_routes(
    *,
    base_url: str,
    start: str,
    end: str,
    limit: int,
    repetition: int,
    from_ip: Optional[str],
    to_ip: Optional[str],
    adjacency: Optional[str],
    src: Optional[str],
    dest: Optional[str],
    ipv6: Optional[bool],
    route_id: Optional[str],
    cursor: Optional[str],
    timeout: float,
    page: int,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "start": start,
        "end": end,
        "limit": limit,
    }
    optional = {
        "from_ip": from_ip,
        "to_ip": to_ip,
        "adjacency": adjacency,
        "src": src,
        "dest": dest,
        "ipv6": str(ipv6).lower() if ipv6 is not None else None,
        "route_id": route_id,
        "cursor": cursor,
    }
    for key, value in optional.items():
        if value is not None:
            params[key] = value

    url = f"{base_url.rstrip('/')}/api/v2/routes?{urlencode(params)}"
    started = time.monotonic()
    with urlopen(url, timeout=timeout) as response:
        payload = response.read()
        status = response.status
    elapsed = time.monotonic() - started

    body = json.loads(payload)
    routes = body.get("routes") or []
    summary = body.get("summary") or {}
    return {
        "repetition": repetition,
        "page": page,
        "limit": limit,
        "status": status,
        "elapsed_seconds": round(elapsed, 3),
        "response_bytes": len(payload),
        "returned_routes": int(summary.get("returned_routes") or len(routes)),
        "next_cursor_present": body.get("next_cursor") is not None,
        "next_cursor": body.get("next_cursor"),
        "route_observations": [int(route.get("observations", 0)) for route in routes],
        "source": body.get("source"),
    }


def _summarize(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[tuple[int, int], List[Dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((int(row["limit"]), int(row["page"])), []).append(row)

    output: List[Dict[str, Any]] = []
    for (limit, page), group in sorted(grouped.items()):
        elapsed = [float(row["elapsed_seconds"]) for row in group]
        sizes = [int(row["response_bytes"]) for row in group]
        route_counts = [int(row["returned_routes"]) for row in group]
        output.append(
            {
                "limit": limit,
                "page": page,
                "repetitions": len(group),
                "elapsed_seconds": {
                    "min": round(min(elapsed), 3),
                    "median": round(float(statistics.median(elapsed)), 3),
                    "max": round(max(elapsed), 3),
                },
                "response_bytes": {
                    "min": min(sizes),
                    "median": int(statistics.median(sizes)),
                    "max": max(sizes),
                },
                "returned_routes": {
                    "min": min(route_counts),
                    "median": int(statistics.median(route_counts)),
                    "max": max(route_counts),
                },
                "next_cursor_seen": any(bool(row["next_cursor_present"]) for row in group),
            }
        )

    return output


def benchmark_routes(
    *,
    base_url: str,
    start: str,
    end: str,
    limits: Iterable[int],
    repetitions: int,
    pages: int,
    from_ip: Optional[str] = None,
    to_ip: Optional[str] = None,
    adjacency: Optional[str] = None,
    src: Optional[str] = None,
    dest: Optional[str] = None,
    ipv6: Optional[bool] = None,
    route_id: Optional[str] = None,
    timeout: float = 120.0,
) -> Dict[str, Any]:
    if repetitions < 1:
        raise ValueError("repetitions must be at least 1")
    if pages < 1:
        raise ValueError("pages must be at least 1")
    if (from_ip is None) != (to_ip is None):
        raise ValueError("from_ip and to_ip must be supplied together")
    if not any([from_ip, src, dest, route_id]):
        raise ValueError(
            "benchmark requires a bounded selector: from_ip/to_ip, src, dest, or route_id"
        )

    limit_values = list(limits)
    if not limit_values:
        raise ValueError("limits must contain at least one value")
    if any(limit < 1 or limit > 100 for limit in limit_values):
        raise ValueError("limits must be between 1 and 100")

    rows: List[Dict[str, Any]] = []
    for limit in limit_values:
        for repetition in range(1, repetitions + 1):
            cursor: Optional[str] = None
            for page in range(1, pages + 1):
                row = _request_routes(
                    base_url=base_url,
                    start=start,
                    end=end,
                    limit=limit,
                    repetition=repetition,
                    from_ip=from_ip,
                    to_ip=to_ip,
                    adjacency=adjacency,
                    src=src,
                    dest=dest,
                    ipv6=ipv6,
                    route_id=route_id,
                    cursor=cursor,
                    timeout=timeout,
                    page=page,
                )
                rows.append(row)
                cursor = row["next_cursor"]
                if cursor is None:
                    break

    return {
        "base_url": base_url.rstrip("/"),
        "window": {"start": start, "end": end},
        "filters": {
            "from_ip": from_ip,
            "to_ip": to_ip,
            "adjacency": adjacency,
            "src": src,
            "dest": dest,
            "ipv6": ipv6,
            "route_id": route_id,
        },
        "limits": limit_values,
        "repetitions": repetitions,
        "pages": pages,
        "results": rows,
        "summary": _summarize(rows),
    }


def _parse_limits(value: str) -> List[int]:
    limits = [int(item.strip()) for item in value.split(",") if item.strip()]
    if not limits:
        raise ValueError("limits must contain at least one value")
    if any(limit < 1 or limit > 100 for limit in limits):
        raise ValueError("limits must be between 1 and 100")
    return limits


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tracer_api.route_benchmark",
        description="Benchmark the TRACER v2 route drill-down API.",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", default="now")
    parser.add_argument("--from-ip")
    parser.add_argument("--to-ip")
    parser.add_argument(
        "--adjacency",
        choices=("observed", "gap", "anomalous"),
    )
    parser.add_argument("--src")
    parser.add_argument("--dest")
    parser.add_argument("--route-id")
    parser.add_argument("--limits", default=",".join(str(v) for v in DEFAULT_LIMITS))
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--pages", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output")
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    try:
        limits = _parse_limits(args.limits)
    except ValueError as exc:
        parser.error(str(exc))

    ipv6 = True if args.ipv6 else False if args.ipv4 else None

    try:
        result = benchmark_routes(
            base_url=args.base_url,
            start=args.start,
            end=args.end,
            limits=limits,
            repetitions=args.repetitions,
            pages=args.pages,
            from_ip=args.from_ip,
            to_ip=args.to_ip,
            adjacency=args.adjacency,
            src=args.src,
            dest=args.dest,
            ipv6=ipv6,
            route_id=args.route_id,
            timeout=args.timeout,
        )
    except ValueError as exc:
        parser.error(str(exc))

    rendered = json.dumps(result, indent=2)
    print(rendered)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"{rendered}\n", encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
