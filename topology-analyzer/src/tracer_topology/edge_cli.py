from __future__ import annotations

import argparse
import json

from .client import ElasticsearchConfig, build_client
from .edge_extractor import write_edge_observations
from .stream import iter_traces


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracer-edge-extract",
        description="Stream raw traceroutes and write normalized edge observations.",
    )
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", default="now")
    parser.add_argument("--source-index", help="Override TRACER_ES_INDEX")
    parser.add_argument("--target", default="tracer-edge-observations")
    parser.add_argument("--page-size", type=int, default=1000)
    parser.add_argument("--chunk-size", type=int, default=1000)
    parser.add_argument("--src")
    parser.add_argument("--dest")
    family = parser.add_mutually_exclusive_group()
    family.add_argument("--ipv4", action="store_true")
    family.add_argument("--ipv6", action="store_true")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    ipv6 = True if args.ipv6 else False if args.ipv4 else None

    config = ElasticsearchConfig.from_env(index_override=args.source_index)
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
    result = write_edge_observations(
        es,
        records,
        target=args.target,
        chunk_size=args.chunk_size,
    )
    print(json.dumps(result, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
