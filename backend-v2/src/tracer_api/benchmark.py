from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlencode
from urllib.request import urlopen


DEFAULT_WINDOWS = ("1m", "1h", "6h", "24h")
DEFAULT_PRODUCTION_COVERAGES = (90, 95, 99, 100)


def _window_start(end: str, window: str) -> str:
    if end == "now":
        return f"now-{window}"
    return f"{end}||-{window}"


def _request_topology(
    *,
    base_url: str,
    window: str,
    coverage: int,
    end: str,
    ipv6: Optional[bool],
    timeout: float,
    repetition: int,
) -> Dict[str, Any]:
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
    return {
        "window": window,
        "start": start,
        "end": end,
        "coverage": coverage,
        "repetition": repetition,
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


def _topology_signature(row: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        row.get("resolution"),
        row.get("coverage_actual"),
        row.get("total_observations"),
        row.get("returned_observations"),
        row.get("total_edges"),
        row.get("returned_edges"),
        row.get("returned_nodes"),
    )


def _summarize_results(results: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    for row in results:
        key = (str(row["window"]), int(row["coverage"]))
        grouped.setdefault(key, []).append(row)

    summaries: List[Dict[str, Any]] = []
    for (window, coverage), rows in grouped.items():
        elapsed = [float(row["elapsed_seconds"]) for row in rows]
        response_bytes = [int(row["response_bytes"]) for row in rows]
        signatures = {_topology_signature(row) for row in rows}
        representative = rows[0]
        stable_topology = len(signatures) == 1

        summaries.append(
            {
                "window": window,
                "coverage": coverage,
                "repetitions": len(rows),
                "stable_topology": stable_topology,
                "distinct_topology_shapes": len(signatures),
                "elapsed_seconds": {
                    "min": round(min(elapsed), 3),
                    "median": round(float(statistics.median(elapsed)), 3),
                    "max": round(max(elapsed), 3),
                },
                "response_bytes": {
                    "min": min(response_bytes),
                    "median": int(statistics.median(response_bytes)),
                    "max": max(response_bytes),
                },
                "resolution": representative.get("resolution") if stable_topology else None,
                "coverage_actual": representative.get("coverage_actual") if stable_topology else None,
                "total_observations": (
                    representative.get("total_observations") if stable_topology else None
                ),
                "returned_observations": (
                    representative.get("returned_observations") if stable_topology else None
                ),
                "total_edges": representative.get("total_edges") if stable_topology else None,
                "returned_edges": representative.get("returned_edges") if stable_topology else None,
                "returned_nodes": representative.get("returned_nodes") if stable_topology else None,
            }
        )

    return summaries


def benchmark_topology(
    *,
    base_url: str,
    windows: Iterable[str],
    coverage: int,
    end: str = "now",
    ipv6: Optional[bool] = None,
    timeout: float = 120.0,
    repetitions: int = 1,
) -> Dict[str, Any]:
    if repetitions < 1:
        raise ValueError("repetitions must be at least 1")

    window_values = list(windows)
    results: List[Dict[str, Any]] = []

    for window in window_values:
        for repetition in range(1, repetitions + 1):
            results.append(
                _request_topology(
                    base_url=base_url,
                    window=window,
                    coverage=coverage,
                    end=end,
                    ipv6=ipv6,
                    timeout=timeout,
                    repetition=repetition,
                )
            )

    return {
        "base_url": base_url.rstrip("/"),
        "end": end,
        "coverage": coverage,
        "repetitions": repetitions,
        "ipv6": ipv6,
        "results": results,
        "summary": _summarize_results(results),
    }


def benchmark_matrix(
    *,
    base_url: str,
    windows: Iterable[str],
    coverages: Iterable[int],
    end: str = "now",
    ipv6: Optional[bool] = None,
    timeout: float = 120.0,
    repetitions: int = 1,
) -> Dict[str, Any]:
    coverage_values = list(coverages)
    if not coverage_values:
        raise ValueError("coverages must contain at least one value")
    if any(not 1 <= coverage <= 100 for coverage in coverage_values):
        raise ValueError("coverage values must be between 1 and 100")
    if repetitions < 1:
        raise ValueError("repetitions must be at least 1")

    window_values = list(windows)
    results: List[Dict[str, Any]] = []
    for coverage in coverage_values:
        partial = benchmark_topology(
            base_url=base_url,
            windows=window_values,
            coverage=coverage,
            end=end,
            ipv6=ipv6,
            timeout=timeout,
            repetitions=repetitions,
        )
        results.extend(partial["results"])

    return {
        "base_url": base_url.rstrip("/"),
        "end": end,
        "coverages": coverage_values,
        "repetitions": repetitions,
        "ipv6": ipv6,
        "results": results,
        "summary": _summarize_results(results),
    }


def _parse_coverages(value: str) -> List[int]:
    coverages: List[int] = []
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        coverage = int(item)
        if not 1 <= coverage <= 100:
            raise ValueError("coverage values must be between 1 and 100")
        coverages.append(coverage)
    if not coverages:
        raise ValueError("coverages must contain at least one value")
    return coverages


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
    parser.add_argument(
        "--coverages",
        help=(
            "Comma-separated coverage matrix, e.g. 90,95,99,100. "
            "When supplied, this takes precedence over --coverage."
        ),
    )
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output", help="Optional JSON output file.")
    parser.add_argument(
        "--fail-on-unstable",
        action="store_true",
        help=(
            "Exit with status 2 if repeated requests for a fixed window/coverage "
            "return different topology shapes."
        ),
    )
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    if not 1 <= args.coverage <= 100:
        parser.error("--coverage must be between 1 and 100")
    if args.repetitions < 1:
        parser.error("--repetitions must be at least 1")

    windows = [value.strip() for value in args.windows.split(",") if value.strip()]
    if not windows:
        parser.error("--windows must contain at least one duration")

    ipv6 = True if args.ipv6 else False if args.ipv4 else None

    try:
        coverages = _parse_coverages(args.coverages) if args.coverages else None
    except ValueError as exc:
        parser.error(str(exc))

    if coverages is None:
        result = benchmark_topology(
            base_url=args.base_url,
            windows=windows,
            coverage=args.coverage,
            end=args.end,
            ipv6=ipv6,
            timeout=args.timeout,
            repetitions=args.repetitions,
        )
    else:
        result = benchmark_matrix(
            base_url=args.base_url,
            windows=windows,
            coverages=coverages,
            end=args.end,
            ipv6=ipv6,
            timeout=args.timeout,
            repetitions=args.repetitions,
        )

    rendered = json.dumps(result, indent=2)
    print(rendered)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"{rendered}\n", encoding="utf-8")

    unstable = any(not row["stable_topology"] for row in result["summary"])
    if args.fail_on_unstable and unstable:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
