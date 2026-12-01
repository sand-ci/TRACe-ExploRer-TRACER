from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .config import Settings
from .elastic import build_client


RAW_FIELDS = {
    "source": {
        "ip": "src",
        "host": "src_host",
        "site": "src_site",
        "netsite": "src_netsite",
        "rcsite": "src_rcsite",
        "measurement_agent": "MA",
    },
    "destination": {
        "ip": "dest",
        "host": "dest_host",
        "site": "dest_site",
        "netsite": "dest_netsite",
        "rcsite": "dest_rcsite",
    },
}

OBSERVATION_FIELDS = {
    "source": {
        "ip": "src",
        "host": "src_host",
        "site": "src_site",
        "netsite": "src_netsite",
        "rcsite": "src_rcsite",
        "measurement_agent": "measurement_agent",
    },
    "destination": {
        "ip": "dest",
        "host": "dest_host",
        "site": "dest_site",
        "netsite": "dest_netsite",
        "rcsite": "dest_rcsite",
    },
}


def _field_caps(es, *, index: str, fields: Iterable[str]) -> set[str]:
    requested = sorted(set(fields))
    response = es.field_caps(index=index, fields=requested)
    return set((response.get("fields") or {}).keys())


def _raw_coverage(
    es,
    *,
    index: str,
    start: str,
    end: str,
    time_field: str,
    fields: Dict[str, str],
    available: set[str],
) -> Dict[str, Any]:
    filters = [{"range": {time_field: {"gte": start, "lt": end}}}]
    aggs: Dict[str, Any] = {}
    for name, field in fields.items():
        if field not in available:
            continue
        aggs[f"{name}_present"] = {
            "filter": {"exists": {"field": field}},
            "aggs": {
                "unique": {
                    "cardinality": {
                        "field": field,
                        "precision_threshold": 40000,
                    }
                }
            },
        }

    response = es.search(
        index=index,
        size=0,
        query={"bool": {"filter": filters}},
        aggs=aggs,
        track_total_hits=True,
    )
    total = int(((response.get("hits") or {}).get("total") or {}).get("value") or 0)

    result: Dict[str, Any] = {"documents": total, "fields": {}}
    for name, field in fields.items():
        if field not in available:
            result["fields"][name] = {
                "field": field,
                "mapped": False,
                "documents_present": 0,
                "coverage_percent": 0.0,
                "unique_values": 0,
            }
            continue

        bucket = (response.get("aggregations") or {}).get(f"{name}_present") or {}
        present = int(bucket.get("doc_count") or 0)
        unique = int(round(((bucket.get("unique") or {}).get("value") or 0)))
        result["fields"][name] = {
            "field": field,
            "mapped": True,
            "documents_present": present,
            "coverage_percent": round((present / total * 100.0) if total else 0.0, 3),
            "unique_values": unique,
        }
    return result


def _scan_raw_profiles(
    es,
    *,
    index: str,
    start: str,
    end: str,
    time_field: str,
    direction: str,
    fields: Dict[str, str],
    available: set[str],
    limit: int,
    page_size: int = 500,
) -> List[Dict[str, Any]]:
    usable = [(name, field) for name, field in fields.items() if field in available]
    if not any(name == "ip" for name, _ in usable):
        return []

    filters: List[Dict[str, Any]] = [
        {"range": {time_field: {"gte": start, "lt": end}}},
        {"exists": {"field": fields["ip"]}},
    ]
    profiles: List[Dict[str, Any]] = []
    after: Optional[Dict[str, Any]] = None

    while len(profiles) < limit:
        remaining = limit - len(profiles)
        composite: Dict[str, Any] = {
            "size": min(page_size, remaining),
            "sources": [
                {
                    name: {
                        "terms": {
                            "field": field,
                            "missing_bucket": True,
                        }
                    }
                }
                for name, field in usable
            ],
        }
        if after is not None:
            composite["after"] = after

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={"profiles": {"composite": composite}},
            track_total_hits=False,
        )
        aggregation = (response.get("aggregations") or {}).get("profiles") or {}
        buckets = aggregation.get("buckets") or []
        for bucket in buckets:
            key = bucket.get("key") or {}
            row = {"direction": direction, "documents": int(bucket.get("doc_count") or 0)}
            for name, _field in usable:
                row[name] = key.get(name)
            profiles.append(row)

        after = aggregation.get("after_key")
        if not buckets or after is None:
            break

    return profiles


def _relationship_stats(
    profiles: List[Dict[str, Any]],
    left: str,
    right: str,
) -> Dict[str, Any]:
    forward: Dict[str, set[str]] = defaultdict(set)
    reverse: Dict[str, set[str]] = defaultdict(set)
    paired_documents = 0

    for row in profiles:
        a = row.get(left)
        b = row.get(right)
        if not a or not b:
            continue
        a = str(a)
        b = str(b)
        forward[a].add(b)
        reverse[b].add(a)
        paired_documents += int(row.get("documents") or 0)

    return {
        "pair": f"{left}->{right}",
        "paired_documents_in_scanned_profiles": paired_documents,
        "left_values": len(forward),
        "right_values": len(reverse),
        "left_with_multiple_right_values": sum(1 for values in forward.values() if len(values) > 1),
        "right_with_multiple_left_values": sum(1 for values in reverse.values() if len(values) > 1),
        "max_right_values_per_left": max((len(values) for values in forward.values()), default=0),
        "max_left_values_per_right": max((len(values) for values in reverse.values()), default=0),
    }


def summarize_profiles(profiles: List[Dict[str, Any]]) -> Dict[str, Any]:
    fields = ["host", "site", "netsite", "rcsite"]
    ip_aliases: Dict[str, Dict[str, set[str]]] = defaultdict(
        lambda: {field: set() for field in fields}
    )
    document_total = 0

    for row in profiles:
        document_total += int(row.get("documents") or 0)
        ip = row.get("ip")
        if not ip:
            continue
        for field in fields:
            value = row.get(field)
            if value:
                ip_aliases[str(ip)][field].add(str(value))

    collisions = {}
    for field in fields:
        counts = [len(values[field]) for values in ip_aliases.values()]
        collisions[field] = {
            "ips_with_multiple_values": sum(1 for count in counts if count > 1),
            "max_values_per_ip": max(counts, default=0),
        }

    return {
        "profiles_scanned": len(profiles),
        "documents_in_scanned_profiles": document_total,
        "unique_ips_in_scanned_profiles": len(ip_aliases),
        "ip_alias_collisions": collisions,
        "relationships": [
            _relationship_stats(profiles, "host", "site"),
            _relationship_stats(profiles, "host", "netsite"),
            _relationship_stats(profiles, "host", "rcsite"),
            _relationship_stats(profiles, "site", "netsite"),
            _relationship_stats(profiles, "site", "rcsite"),
            _relationship_stats(profiles, "netsite", "rcsite"),
        ],
        "sample_profiles": sorted(
            profiles,
            key=lambda row: (-int(row.get("documents") or 0), str(row.get("ip") or "")),
        )[:25],
    }


def _observation_readiness(
    es,
    *,
    index: str,
    start: str,
    end: str,
) -> Dict[str, Any]:
    all_fields = sorted(
        {
            field
            for mapping in OBSERVATION_FIELDS.values()
            for field in mapping.values()
        }
    )
    available = _field_caps(es, index=index, fields=all_fields)

    result: Dict[str, Any] = {
        "mapped_fields": sorted(available),
        "directions": {},
    }

    for direction, fields in OBSERVATION_FIELDS.items():
        mapped = [name for name, field in fields.items() if field in available]
        missing = [name for name, field in fields.items() if field not in available]
        filters = [{"range": {"@timestamp": {"gte": start, "lt": end}}}]
        aggs: Dict[str, Any] = {
            "total_traces": {
                "cardinality": {
                    "field": "source_trace_id",
                    "precision_threshold": 40000,
                }
            }
        }
        for name, field in fields.items():
            if field not in available:
                continue
            aggs[f"{name}_traces"] = {
                "filter": {"exists": {"field": field}},
                "aggs": {
                    "traces": {
                        "cardinality": {
                            "field": "source_trace_id",
                            "precision_threshold": 40000,
                        }
                    }
                },
            }

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs=aggs,
            track_total_hits=False,
        )
        aggregations = response.get("aggregations") or {}
        total = int(round(((aggregations.get("total_traces") or {}).get("value") or 0)))
        coverage: Dict[str, Any] = {}
        for name, field in fields.items():
            bucket = aggregations.get(f"{name}_traces") or {}
            traces = int(round(((bucket.get("traces") or {}).get("value") or 0)))
            coverage[name] = {
                "field": field,
                "mapped": field in available,
                "approximate_traces_present": traces,
                "coverage_percent": round((traces / total * 100.0) if total else 0.0, 3),
            }

        result["directions"][direction] = {
            "approximate_total_traces": total,
            "mapped_aliases": mapped,
            "missing_aliases": missing,
            "coverage": coverage,
        }

    return result


def build_report(
    es,
    *,
    raw_index: str,
    observation_index: str,
    start: str,
    end: str,
    raw_time_field: str,
    profile_limit: int,
) -> Dict[str, Any]:
    raw_field_names = sorted(
        {field for mapping in RAW_FIELDS.values() for field in mapping.values()}
    )
    available_raw = _field_caps(es, index=raw_index, fields=raw_field_names)

    raw: Dict[str, Any] = {
        "index": raw_index,
        "time_field": raw_time_field,
        "mapped_fields": sorted(available_raw),
        "directions": {},
    }

    for direction, fields in RAW_FIELDS.items():
        profiles = _scan_raw_profiles(
            es,
            index=raw_index,
            start=start,
            end=end,
            time_field=raw_time_field,
            direction=direction,
            fields=fields,
            available=available_raw,
            limit=profile_limit,
        )
        raw["directions"][direction] = {
            "coverage": _raw_coverage(
                es,
                index=raw_index,
                start=start,
                end=end,
                time_field=raw_time_field,
                fields=fields,
                available=available_raw,
            ),
            "profile_analysis": summarize_profiles(profiles),
            "profile_scan_limit": profile_limit,
            "profile_scan_truncated": len(profiles) >= profile_limit,
        }

    return {
        "window": {"start": start, "end": end},
        "raw": raw,
        "observations": {
            "index": observation_index,
            **_observation_readiness(
                es,
                index=observation_index,
                start=start,
                end=end,
            ),
        },
        "interpretation": {
            "canonical_site_id_selected": False,
            "purpose": (
                "Compare raw host/site/netsite/rcsite completeness and alias "
                "relationships before defining TRACER's canonical site identity."
            ),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tracer_api.endpoint_identity_profile",
        description="Profile raw and derived endpoint/site identity metadata.",
    )
    parser.add_argument("--start", default="now-24h")
    parser.add_argument("--end", default="now")
    parser.add_argument("--raw-time-field", default="@timestamp")
    parser.add_argument("--profile-limit", type=int, default=5000)
    parser.add_argument("--output")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.profile_limit < 100 or args.profile_limit > 20000:
        raise SystemExit("--profile-limit must be between 100 and 20000")

    cfg = Settings.from_env()
    es = build_client(cfg)
    report = build_report(
        es,
        raw_index=cfg.es_index_raw,
        observation_index=cfg.es_index_edges,
        start=args.start,
        end=args.end,
        raw_time_field=args.raw_time_field,
        profile_limit=args.profile_limit,
    )

    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
