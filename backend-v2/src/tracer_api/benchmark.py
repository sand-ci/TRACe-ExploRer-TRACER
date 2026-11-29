from __future__ import annotations

import argparse
import json
import time
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlencode
from urllib.request import urlopen


DEFAULT_WINDOWS = ("1m", "1h", "6h", "24h")


def _window_start(end: str, window: str) -> str:
    if end == "now":
        return f"now-{window}"
    return f"{end}||-{window}"


def benchmark_topology(
    *,
    base_url: str,
    windows: Iterable[str],
    coverage: int,
    end: str = "now",
    ipv6: Optional[bool] = None,
    timeout: float = 120.0,
) -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []

    for window in windows:
        start = _window_start(end, window)
        params: Dict[str, Any] = {
            "start": start,
            "end": end,
            "coverage": coverage,
        }
        if ipv6 is not None:
            params["ipv6"] = str(ipv6).lower()

        url = f"{base_url.rstrip('/')}/api/v2/topology?{urlencode(params)}"
        started = time.monotonic()
        with urlopen(url, timeout=timeout) as response:
            payload = response.read()
            status = response.status
        elapsed = time.monotonic() - started

        body = json.loads(payload)
        summary = body.get("summary") or {}
        results.append(
            {
                "window": window,
                "start": start,
                "end": end,
                "status": status,
                "elapsed_seconds": round(elapsed, 3),
                "response_bytes": len(payload),
                "resolution": body.get("resolution"),
                "coverage_requested": body.get("coverage_requested"),
                "coverage_actual": body.get("coverage_actual"),
                "total_observations": summary.get("total_observations"),
                "returned_observations": summary.get("returned_observations"),
                "total_edges": summary.get("total_edges"),
                "returned_edges": summary.get("returned_edges"),
                "returned_nodes": summary.get("returned_nodes"),
            }
        )

    return {
        "base_url": base_url.rstrip("/"),
        "end": end,
        "coverage": coverage,
        "ipv6": ipv6,
        "results": results,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tracer_api.benchmark",
        description="Benchmark the TRACER v2 topology API over one or more time windows.",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--windows",
        default=",".join(DEFAULT_WINDOWS),
        help="Comma-separated Elasticsearch date-math durations, e.g. 1m,1h,6h,24h",
    )
    parser.add_argument("--end", default="now")
    parser.add_argument("--coverage", type=int, default=90)
    parser.add_argument("--timeout", type=float, default=120.0)
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    if not 1 <= args.coverage <= 100:
        parser.error("--coverage must be between 1 and 100")

    windows = [value.strip() for value in args.windows.split(",") if value.strip()]
    if not windows:
        parser.error("--windows must contain at least one duration")

    ipv6 = True if args.ipv6 else False if args.ipv4 else None
    result = benchmark_topology(
        base_url=args.base_url,
        windows=windows,
        coverage=args.coverage,
        end=args.end,
        ipv6=ipv6,
        timeout=args.timeout,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
