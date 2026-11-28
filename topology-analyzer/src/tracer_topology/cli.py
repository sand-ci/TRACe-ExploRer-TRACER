from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analyzer import analyze_records
from .client import ElasticsearchConfig, build_client
from .stream import iter_traces


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracer-topology",
        description="Stream traceroutes from Elasticsearch and produce a bounded-memory topology report.",
    )
    parser.add_argument("--start", required=True, help="Start time accepted by Elasticsearch, e.g. now-1h")
    parser.add_argument("--end", default="now", help="Exclusive end time (default: now)")
    parser.add_argument("--index", help="Override TRACER_ES_INDEX")
    parser.add_argument("--page-size", type=int, default=1000)
    parser.add_argument("--top-edges", type=int, default=100)
    parser.add_argument("--output", type=Path, default=Path("topology-report.json"))
    parser.add_argument("--src", help="Optional exact source IP filter")
    parser.add_argument("--dest", help="Optional exact destination IP filter")

    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true", help="Analyze IPv4 traces only")
    family.add_argument("--ipv6", action="store_true", help="Analyze IPv6 traces only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.page_size < 1 or args.page_size > 10000:
        raise SystemExit("--page-size must be between 1 and 10000")
    if args.top_edges < 0:
        raise SystemExit("--top-edges must be >= 0")

    ipv6 = True if args.ipv6 else False if args.ipv4 else None

    config = ElasticsearchConfig.from_env(index_override=args.index)
    es = build_client(config)

    records = iter_traces(
        es,
        index=config.index,
        start=args.start,
        end=args.end,
        page_size=args.page_size,
        ipv6=ipv6,
        src=args.src,
        dest=args.dest,
    )
    analyzer = analyze_records(records)
    report = analyzer.report(top_edges=args.top_edges)
    report["query"] = {
        "index": config.index,
        "start": args.start,
        "end": args.end,
        "ipv6": ipv6,
        "src": args.src,
        "dest": args.dest,
        "page_size": args.page_size,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    summary = report["summary"]
    print(f"Wrote {args.output}", file=sys.stderr)
    print(
        json.dumps(
            {
                "trace_count": summary["trace_count"],
                "hop_observations": summary["hop_observations"],
                "unique_source_route_sha1": summary["unique_source_route_sha1"],
                "unique_canonical_routes": summary["unique_canonical_routes"],
                "unique_nodes": summary["unique_nodes"],
                "unique_observed_edges": summary["unique_observed_edges"],
                "unique_gap_relationships": summary["unique_gap_relationships"],
                "unique_asn_edges": summary["unique_asn_edges"],
                "route_compression": summary["route_compression"],
                "topology_compression": summary["topology_compression"],
                "edge_coverage": report["coverage"]["observed_edges"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
