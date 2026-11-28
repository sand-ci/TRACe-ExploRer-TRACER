from __future__ import annotations

import argparse
import json
import math
import time
from typing import Any, Dict, List, Optional, Tuple

from .client import ElasticsearchConfig, build_client


def _coverage(counts: List[int]) -> Dict[str, Optional[int]]:
    total = sum(counts)
    if total <= 0:
        return {str(p): None for p in (50, 75, 90, 95, 99)}

    counts = sorted(counts, reverse=True)
    result: Dict[str, Optional[int]] = {}
    thresholds = {p: math.ceil(total * p / 100) for p in (50, 75, 90, 95, 99)}
    running = 0
    for index, count in enumerate(counts, start=1):
        running += count
        for percent, threshold in thresholds.items():
            key = str(percent)
            if key not in result and running >= threshold:
                result[key] = index
    return result


def benchmark_rollup(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool] = None,
    page_size: int = 1000,
) -> Dict[str, Any]:
    filters: List[Dict[str, Any]] = [
        {"range": {"minute": {"gte": start, "lt": end}}}
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})

    after = None
    edge_counts: List[int] = []
    pages = 0
    started = time.monotonic()

    while True:
        composite: Dict[str, Any] = {
            "size": page_size,
            "sources": [
                {"from_ip": {"terms": {"field": "from_ip"}}},
                {"to_ip": {"terms": {"field": "to_ip"}}}
            ]
        }
        if after is not None:
            composite["after"] = after

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "edges": {
                    "composite": composite,
                    "aggs": {
                        "observations": {"sum": {"field": "observations"}}
                    }
                }
            },
            track_total_hits=False,
        )

        pages += 1
        buckets = response["aggregations"]["edges"]["buckets"]
        for bucket in buckets:
            edge_counts.append(int(round(bucket["observations"]["value"])))

        after = response["aggregations"]["edges"].get("after_key")
        if not buckets or after is None:
            break

    elapsed = time.monotonic() - started
    return {
        "index": index,
        "start": start,
        "end": end,
        "unique_observed_edges": len(edge_counts),
        "rolled_observations": sum(edge_counts),
        "edge_coverage": _coverage(edge_counts),
        "composite_pages": pages,
        "elapsed_seconds": round(elapsed, 3),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="tracer-rollup-benchmark",
        description="Benchmark topology aggregation from tracer-edges-1m.",
    )
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", default="now")
    parser.add_argument("--index", default="tracer-edges-1m")
    parser.add_argument("--page-size", type=int, default=1000)
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    args = parser.parse_args(argv)

    config = ElasticsearchConfig.from_env()
    es = build_client(config)
    ipv6 = True if args.ipv6 else False if args.ipv4 else None
    result = benchmark_rollup(
        es,
        index=args.index,
        start=args.start,
        end=args.end,
        ipv6=ipv6,
        page_size=args.page_size,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
