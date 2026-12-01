from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .query_filters import empty_endpoint_selection, endpoint_filters


COVERAGE_LEVELS = (50, 75, 90, 95, 99, 100)


def select_edges(edges: Iterable[Dict[str, Any]], coverage: int) -> Tuple[List[Dict[str, Any]], float]:
    ordered = sorted(
        list(edges),
        key=lambda edge: (-int(edge.get("observations", 0)), edge["source"], edge["target"]),
    )
    total = sum(int(edge.get("observations", 0)) for edge in ordered)
    if total <= 0:
        return [], 0.0

    target = total * coverage / 100.0
    running = 0
    selected: List[Dict[str, Any]] = []
    for edge in ordered:
        selected.append(edge)
        running += int(edge.get("observations", 0))
        if running >= target:
            break

    actual = (running / total) * 100.0
    return selected, round(actual, 3)


def build_nodes(edges: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    observations: Dict[str, int] = {}
    for edge in edges:
        count = int(edge.get("observations", 0))
        observations[edge["source"]] = observations.get(edge["source"], 0) + count
        observations[edge["target"]] = observations.get(edge["target"], 0) + count

    return [
        {"id": node, "observations": count}
        for node, count in sorted(observations.items(), key=lambda item: (-item[1], item[0]))
    ]


def _composite_edges(
    es,
    *,
    index: str,
    filters: List[Dict[str, Any]],
    time_field: str,
    observation_agg: Dict[str, Any],
    page_size: int = 1000,
    include_adjacency: bool = False,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    after: Optional[Dict[str, Any]] = None
    edges: List[Dict[str, Any]] = []
    page_count = 0
    es_took_ms = 0

    while True:
        sources: List[Dict[str, Any]] = [
            {"from_ip": {"terms": {"field": "from_ip"}}},
            {"to_ip": {"terms": {"field": "to_ip"}}},
        ]
        if include_adjacency:
            sources.append({"adjacency": {"terms": {"field": "adjacency"}}})

        composite: Dict[str, Any] = {"size": page_size, "sources": sources}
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
                        "observations": observation_agg,
                        "rtt_min": {"min": {"field": "to_rtt_ms"}} if time_field == "@timestamp" else {"min": {"field": "rtt_to_min"}},
                        "rtt_max": {"max": {"field": "to_rtt_ms"}} if time_field == "@timestamp" else {"max": {"field": "rtt_to_max"}},
                    },
                }
            },
            track_total_hits=False,
        )

        page_count += 1
        es_took_ms += int(response.get("took") or 0)

        agg = response["aggregations"]["edges"]
        buckets = agg["buckets"]
        for bucket in buckets:
            key = bucket["key"]
            edge: Dict[str, Any] = {
                "source": key["from_ip"],
                "target": key["to_ip"],
                "observations": int(round(bucket["observations"]["value"])),
                "rtt_to_ms": {
                    "min": bucket["rtt_min"]["value"],
                    "max": bucket["rtt_max"]["value"],
                },
            }
            if include_adjacency:
                edge["adjacency"] = key["adjacency"]
            edges.append(edge)

        after = agg.get("after_key")
        if not buckets or after is None:
            break

    if diagnostics is not None:
        diagnostics.update(
            {
                "composite_page_size": page_size,
                "composite_pages": page_count,
                "elasticsearch_took_ms": es_took_ms,
            }
        )

    return edges


def query_rollup_edges(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool],
    page_size: int = 1000,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [{"range": {"minute": {"gte": start, "lt": end}}}]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})

    return _composite_edges(
        es,
        index=index,
        filters=filters,
        time_field="minute",
        observation_agg={"sum": {"field": "observations"}},
        page_size=page_size,
        diagnostics=diagnostics,
    )


def query_observation_edges(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool],
    src: Optional[str],
    dest: Optional[str],
    include_gaps: bool,
    page_size: int = 1000,
    diagnostics: Optional[Dict[str, Any]] = None,
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    if empty_endpoint_selection(src_ips, dest_ips):
        if diagnostics is not None:
            diagnostics.update({"composite_page_size": page_size, "composite_pages": 0, "elasticsearch_took_ms": 0})
        return []
    filters: List[Dict[str, Any]] = [{"range": {"@timestamp": {"gte": start, "lt": end}}}]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    filters.extend(endpoint_filters(src=src or None, dest=dest or None, src_ips=src_ips, dest_ips=dest_ips))
    if include_gaps:
        filters.append({"terms": {"adjacency": ["observed", "gap"]}})
    else:
        filters.append({"term": {"adjacency": "observed"}})

    return _composite_edges(
        es,
        index=index,
        filters=filters,
        time_field="@timestamp",
        observation_agg={"value_count": {"field": "source_trace_id"}},
        page_size=page_size,
        include_adjacency=include_gaps,
        diagnostics=diagnostics,
    )


def query_asn_edges(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool],
    src: Optional[str] = None,
    dest: Optional[str] = None,
    page_size: int = 1000,
    diagnostics: Optional[Dict[str, Any]] = None,
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Aggregate observed inter-AS transitions from normalized edge observations.

    Only directly observed router adjacencies with both endpoint ASNs known are
    eligible. Same-AS router edges are intentionally omitted because this view
    represents transitions between autonomous systems, not internal topology.
    """

    filters: List[Dict[str, Any]] = [
        {"range": {"@timestamp": {"gte": start, "lt": end}}},
        {"term": {"adjacency": "observed"}},
        {"exists": {"field": "from_asn"}},
        {"exists": {"field": "to_asn"}},
    ]
    if empty_endpoint_selection(src_ips, dest_ips):
        if diagnostics is not None:
            diagnostics.update({"composite_page_size": page_size, "composite_pages": 0, "elasticsearch_took_ms": 0})
        return []
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    filters.extend(endpoint_filters(src=src or None, dest=dest or None, src_ips=src_ips, dest_ips=dest_ips))

    after: Optional[Dict[str, Any]] = None
    edges: List[Dict[str, Any]] = []
    page_count = 0
    es_took_ms = 0

    while True:
        composite: Dict[str, Any] = {
            "size": page_size,
            "sources": [
                {"from_asn": {"terms": {"field": "from_asn"}}},
                {"to_asn": {"terms": {"field": "to_asn"}}},
            ],
        }
        if after is not None:
            composite["after"] = after

        response = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={
                "asn_edges": {
                    "composite": composite,
                    "aggs": {
                        "observations": {
                            "value_count": {"field": "source_trace_id"}
                        }
                    },
                }
            },
            track_total_hits=False,
        )

        page_count += 1
        es_took_ms += int(response.get("took") or 0)

        aggregation = response["aggregations"]["asn_edges"]
        buckets = aggregation.get("buckets") or []

        for bucket in buckets:
            key = bucket["key"]
            from_asn = int(key["from_asn"])
            to_asn = int(key["to_asn"])
            if from_asn == to_asn:
                continue

            edges.append(
                {
                    "source": f"AS{from_asn}",
                    "target": f"AS{to_asn}",
                    "observations": int(round(bucket["observations"]["value"])),
                    "adjacency": "observed",
                    "rtt_to_ms": {"min": None, "max": None},
                }
            )

        after = aggregation.get("after_key")
        if not buckets or after is None:
            break

    if diagnostics is not None:
        diagnostics.update(
            {
                "composite_page_size": page_size,
                "composite_pages": page_count,
                "elasticsearch_took_ms": es_took_ms,
            }
        )

    return edges
