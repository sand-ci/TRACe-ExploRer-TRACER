from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple
from urllib.parse import urlencode
from urllib.request import urlopen


DEFAULT_CASES: Tuple[Tuple[str, str, int, bool], ...] = (
    ("router-90", "/api/v2/topology", 90, False),
    ("asn-90", "/api/v2/topology/asn", 90, False),
    ("gaps-90", "/api/v2/topology", 90, True),
    ("gaps-100", "/api/v2/topology", 100, True),
)


def _window_start(end: str, window: str) -> str:
    return f"now-{window}" if end == "now" else f"{end}||-{window}"


def _case_order(round_number: int, cases: Sequence[Tuple[str, str, int, bool]]):
    values = list(cases)
    if not values:
        return values
    shift = (round_number - 1) % len(values)
    rotated = values[shift:] + values[:shift]
    return list(reversed(rotated)) if round_number % 2 == 0 else rotated


def _request_case(
    *,
    base_url: str,
    end: str,
    window: str,
    page_size: int,
    case: Tuple[str, str, int, bool],
    round_number: int,
    timeout: float,
) -> Dict[str, Any]:
    name, path, coverage, include_gaps = case
    params: Dict[str, Any] = {
        "start": _window_start(end, window),
        "end": end,
        "coverage": coverage,
        "composite_page_size": page_size,
    }
    if include_gaps:
        params["include_gaps"] = "true"

    url = f"{base_url.rstrip('/')}{path}?{urlencode(params)}"
    started = time.monotonic()
    with urlopen(url, timeout=timeout) as response:
        payload = response.read()
        status = response.status
    elapsed = time.monotonic() - started

    body = json.loads(payload)
    summary = body.get("summary") or {}
    diagnostics = body.get("diagnostics") or {}
    return {
        "case": name,
        "path": path,
        "round": round_number,
        "page_size": page_size,
        "status": status,
        "elapsed_seconds": round(elapsed, 3),
        "response_bytes": len(payload),
        "resolution": body.get("resolution"),
        "coverage_requested": body.get("coverage_requested"),
        "coverage_actual": body.get("coverage_actual"),
        "total_edges": summary.get("total_edges"),
        "returned_edges": summary.get("returned_edges"),
        "returned_nodes": summary.get("returned_nodes"),
        "composite_pages": diagnostics.get("composite_pages"),
        "elasticsearch_took_ms": diagnostics.get("elasticsearch_took_ms"),
    }


def _summaries(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((str(row["case"]), int(row["page_size"])), []).append(row)

    result: List[Dict[str, Any]] = []
    for (case, page_size), values in sorted(grouped.items()):
        elapsed = [float(v["elapsed_seconds"]) for v in values]
        took = [
            int(v["elasticsearch_took_ms"])
            for v in values
            if v.get("elasticsearch_took_ms") is not None
        ]
        pages = [
            int(v["composite_pages"])
            for v in values
            if v.get("composite_pages") is not None
        ]
        result.append(
            {
                "case": case,
                "page_size": page_size,
                "rounds": len(values),
                "elapsed_seconds": {
                    "min": round(min(elapsed), 3),
                    "median": round(float(statistics.median(elapsed)), 3),
                    "max": round(max(elapsed), 3),
                },
                "elasticsearch_took_ms": (
                    {
                        "min": min(took),
                        "median": int(statistics.median(took)),
                        "max": max(took),
                    }
                    if took
                    else None
                ),
                "composite_pages": (
                    {
                        "min": min(pages),
                        "median": int(statistics.median(pages)),
                        "max": max(pages),
                    }
                    if pages
                    else None
                ),
            }
        )
    return result


def run_benchmark(
    *,
    base_url: str,
    end: str,
    window: str,
    page_sizes: Sequence[int],
    rounds: int,
    timeout: float,
) -> Dict[str, Any]:
    if rounds < 1:
        raise ValueError("rounds must be at least 1")
    if any(not 100 <= value <= 10000 for value in page_sizes):
        raise ValueError("page sizes must be between 100 and 10000")

    rows: List[Dict[str, Any]] = []
    for page_size in page_sizes:
        for round_number in range(1, rounds + 1):
            for case in _case_order(round_number, DEFAULT_CASES):
                rows.append(
                    _request_case(
                        base_url=base_url,
                        end=end,
                        window=window,
                        page_size=page_size,
                        case=case,
                        round_number=round_number,
                        timeout=timeout,
                    )
                )

    return {
        "base_url": base_url.rstrip("/"),
        "end": end,
        "window": window,
        "page_sizes": list(page_sizes),
        "rounds": rounds,
        "results": rows,
        "summary": _summaries(rows),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tracer_api.composite_benchmark",
        description=(
            "Compare TRACER topology composite aggregation page sizes while "
            "rotating router, ASN, and gap cases to reduce cache-order bias."
        ),
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--end", required=True)
    parser.add_argument("--window", default="24h")
    parser.add_argument("--page-sizes", default="1000,2000,5000,10000")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--output")
    args = parser.parse_args(argv)

    try:
        page_sizes = [int(v.strip()) for v in args.page_sizes.split(",") if v.strip()]
        result = run_benchmark(
            base_url=args.base_url,
            end=args.end,
            window=args.window,
            page_sizes=page_sizes,
            rounds=args.rounds,
            timeout=args.timeout,
        )
    except ValueError as exc:
        parser.error(str(exc))

    rendered = json.dumps(result, indent=2)
    print(rendered)
    if args.output:
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
