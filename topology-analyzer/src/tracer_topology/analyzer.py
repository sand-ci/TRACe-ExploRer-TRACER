from __future__ import annotations

import hashlib
import ipaddress
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable


def _safe_ip_version(value: str) -> int | None:
    try:
        return ipaddress.ip_address(value).version
    except ValueError:
        return None


def canonical_route_id(src: str, dest: str, ttls: list[int], hops: list[str]) -> str:
    pairs = [f"{ttl}:{hop}" for ttl, hop in zip(ttls, hops)]
    payload = "|".join([src, dest, *pairs])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class NodeStats:
    observations: int = 0
    asns: Counter[int] = field(default_factory=Counter)
    as_source: int = 0
    as_destination: int = 0
    ip_version: int | None = None

    def observe(self, asn: int | None = None) -> None:
        self.observations += 1
        if asn not in (None, 0):
            self.asns[int(asn)] += 1


@dataclass
class EdgeStats:
    observations: int = 0
    routes: Counter[str] = field(default_factory=Counter)
    srcs: Counter[str] = field(default_factory=Counter)
    dests: Counter[str] = field(default_factory=Counter)
    from_asns: Counter[int] = field(default_factory=Counter)
    to_asns: Counter[int] = field(default_factory=Counter)
    ttl_deltas: Counter[int] = field(default_factory=Counter)
    to_rtt_count: int = 0
    to_rtt_sum: float = 0.0
    to_rtt_min: float | None = None
    to_rtt_max: float | None = None

    def observe(
        self,
        *,
        route_id: str,
        src: str,
        dest: str,
        from_asn: int | None,
        to_asn: int | None,
        ttl_delta: int,
        to_rtt: float | None,
    ) -> None:
        self.observations += 1
        self.routes[route_id] += 1
        self.srcs[src] += 1
        self.dests[dest] += 1
        if from_asn not in (None, 0):
            self.from_asns[int(from_asn)] += 1
        if to_asn not in (None, 0):
            self.to_asns[int(to_asn)] += 1
        self.ttl_deltas[int(ttl_delta)] += 1

        if to_rtt is not None and math.isfinite(to_rtt):
            self.to_rtt_count += 1
            self.to_rtt_sum += to_rtt
            self.to_rtt_min = to_rtt if self.to_rtt_min is None else min(self.to_rtt_min, to_rtt)
            self.to_rtt_max = to_rtt if self.to_rtt_max is None else max(self.to_rtt_max, to_rtt)

    @property
    def rtt_average(self) -> float | None:
        if not self.to_rtt_count:
            return None
        return self.to_rtt_sum / self.to_rtt_count


class TopologyAnalyzer:
    def __init__(self) -> None:
        self.trace_count = 0
        self.hop_observation_count = 0
        self.route_counts: Counter[str] = Counter()
        self.canonical_route_counts: Counter[str] = Counter()
        self.nodes: dict[str, NodeStats] = {}
        self.edges: dict[tuple[str, str], EdgeStats] = {}
        self.gap_edges: dict[tuple[str, str, int], EdgeStats] = {}
        self.asn_edges: Counter[tuple[int, int]] = Counter()
        self.invalid_records = 0
        self.array_length_mismatches = 0
        self.empty_hop_records = 0
        self.looping_traces = 0
        self.destination_reached = 0
        self.first_timestamp: str | None = None
        self.last_timestamp: str | None = None

    def _node(self, ip: str) -> NodeStats:
        node = self.nodes.get(ip)
        if node is None:
            node = NodeStats(ip_version=_safe_ip_version(ip))
            self.nodes[ip] = node
        return node

    def consume(self, record: dict[str, Any]) -> None:
        try:
            src = str(record["src"])
            dest = str(record["dest"])
            hops = list(record.get("hops") or [])
            ttls = [int(v) for v in (record.get("ttls") or [])]
            asns = list(record.get("asns") or [])
            rtts = list(record.get("rtts") or [])
        except (KeyError, TypeError, ValueError):
            self.invalid_records += 1
            return

        self.trace_count += 1
        timestamp = record.get("@timestamp") or record.get("timestamp")
        if timestamp:
            timestamp = str(timestamp)
            self.first_timestamp = timestamp if self.first_timestamp is None else min(self.first_timestamp, timestamp)
            self.last_timestamp = timestamp if self.last_timestamp is None else max(self.last_timestamp, timestamp)

        supplied_route = str(record.get("route-sha1") or "")
        if supplied_route:
            self.route_counts[supplied_route] += 1

        if not hops:
            self.empty_hop_records += 1
            return

        if not (len(hops) == len(ttls) == len(asns) == len(rtts)):
            self.array_length_mismatches += 1

        length = min(len(hops), len(ttls))
        hops = [str(v) for v in hops[:length]]
        ttls = ttls[:length]
        asns = asns[:length]
        rtts = rtts[:length]

        canonical = canonical_route_id(src, dest, ttls, hops)
        self.canonical_route_counts[canonical] += 1
        route_id = supplied_route or canonical

        if len(set(hops)) != len(hops):
            self.looping_traces += 1
        if bool(record.get("destination_reached")):
            self.destination_reached += 1

        src_node = self._node(src)
        src_node.as_source += 1
        dest_node = self._node(dest)
        dest_node.as_destination += 1

        for idx, hop in enumerate(hops):
            asn = _coerce_int(asns[idx]) if idx < len(asns) else None
            self._node(hop).observe(asn)
            self.hop_observation_count += 1

        # The measurement source is conceptually TTL 0. A TTL-1 reply is
        # therefore an observed first-hop adjacency; a later first response is
        # a gap and must not be presented as direct connectivity.
        first_ttl = ttls[0]
        first_asn = _coerce_int(asns[0]) if asns else None
        first_rtt = _coerce_float(rtts[0]) if rtts else None
        if first_ttl == 1:
            first_edge = self.edges.setdefault((src, hops[0]), EdgeStats())
        else:
            first_edge = self.gap_edges.setdefault((src, hops[0], first_ttl), EdgeStats())
        first_edge.observe(
            route_id=route_id,
            src=src,
            dest=dest,
            from_asn=None,
            to_asn=first_asn,
            ttl_delta=first_ttl,
            to_rtt=first_rtt,
        )

        for idx in range(1, len(hops)):
            from_ip = hops[idx - 1]
            to_ip = hops[idx]
            from_ttl = ttls[idx - 1]
            to_ttl = ttls[idx]
            ttl_delta = to_ttl - from_ttl
            from_asn = _coerce_int(asns[idx - 1]) if idx - 1 < len(asns) else None
            to_asn = _coerce_int(asns[idx]) if idx < len(asns) else None
            to_rtt = _coerce_float(rtts[idx]) if idx < len(rtts) else None

            if ttl_delta <= 0:
                # Preserve anomalous ordering as a gap-like relationship rather than
                # claiming physical adjacency.
                gap_key = (from_ip, to_ip, ttl_delta)
                edge = self.gap_edges.setdefault(gap_key, EdgeStats())
            elif ttl_delta == 1:
                edge_key = (from_ip, to_ip)
                edge = self.edges.setdefault(edge_key, EdgeStats())
            else:
                gap_key = (from_ip, to_ip, ttl_delta)
                edge = self.gap_edges.setdefault(gap_key, EdgeStats())

            edge.observe(
                route_id=route_id,
                src=src,
                dest=dest,
                from_asn=from_asn,
                to_asn=to_asn,
                ttl_delta=ttl_delta,
                to_rtt=to_rtt,
            )

            if from_asn not in (None, 0) and to_asn not in (None, 0):
                self.asn_edges[(int(from_asn), int(to_asn))] += 1

    def report(self, top_edges: int = 100) -> dict[str, Any]:
        edge_items = sorted(
            self.edges.items(),
            key=lambda item: (-item[1].observations, item[0][0], item[0][1]),
        )
        gap_items = sorted(
            self.gap_edges.items(),
            key=lambda item: (-item[1].observations, item[0][0], item[0][1], item[0][2]),
        )

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "window": {
                "first_observation": self.first_timestamp,
                "last_observation": self.last_timestamp,
            },
            "summary": {
                "trace_count": self.trace_count,
                "hop_observations": self.hop_observation_count,
                "unique_source_route_sha1": len(self.route_counts),
                "unique_canonical_routes": len(self.canonical_route_counts),
                "unique_nodes": len(self.nodes),
                "unique_observed_edges": len(self.edges),
                "unique_gap_relationships": len(self.gap_edges),
                "unique_asn_edges": len(self.asn_edges),
                "invalid_records": self.invalid_records,
                "array_length_mismatches": self.array_length_mismatches,
                "empty_hop_records": self.empty_hop_records,
                "looping_traces": self.looping_traces,
                "destination_reached": self.destination_reached,
                "route_compression": _ratio(self.trace_count, len(self.route_counts)),
                "topology_compression": _ratio(self.hop_observation_count, len(self.edges)),
            },
            "coverage": {
                "observed_edges": _coverage_points(edge_items),
                "routes": _coverage_points(self.route_counts.most_common()),
            },
            "top_edges": [
                _edge_json(source, target, stats)
                for (source, target), stats in edge_items[:top_edges]
            ],
            "top_gap_relationships": [
                {
                    **_edge_json(source, target, stats),
                    "ttl_delta": ttl_delta,
                    "missing_hops": max(0, ttl_delta - 1),
                }
                for (source, target, ttl_delta), stats in gap_items[:top_edges]
            ],
            "top_asn_edges": [
                {"from_asn": a, "to_asn": b, "observations": count}
                for (a, b), count in self.asn_edges.most_common(top_edges)
            ],
            "nodes": [
                {
                    "id": ip,
                    "ip_version": stats.ip_version,
                    "observations": stats.observations,
                    "as_source": stats.as_source,
                    "as_destination": stats.as_destination,
                    "top_asns": [
                        {"asn": asn, "observations": count}
                        for asn, count in stats.asns.most_common(3)
                    ],
                }
                for ip, stats in sorted(
                    self.nodes.items(),
                    key=lambda item: (-item[1].observations, item[0]),
                )
            ],
        }


def analyze_records(records: Iterable[dict[str, Any]]) -> TopologyAnalyzer:
    analyzer = TopologyAnalyzer()
    for record in records:
        analyzer.consume(record)
    return analyzer


def _coerce_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _coerce_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _edge_json(source: str, target: str, stats: EdgeStats) -> dict[str, Any]:
    return {
        "source": source,
        "target": target,
        "observations": stats.observations,
        "unique_routes": len(stats.routes),
        "unique_sources": len(stats.srcs),
        "unique_destinations": len(stats.dests),
        "top_from_asns": [
            {"asn": asn, "observations": count}
            for asn, count in stats.from_asns.most_common(3)
        ],
        "top_to_asns": [
            {"asn": asn, "observations": count}
            for asn, count in stats.to_asns.most_common(3)
        ],
        "rtt_to_ms": {
            "count": stats.to_rtt_count,
            "average": round(stats.rtt_average, 3) if stats.rtt_average is not None else None,
            "min": stats.to_rtt_min,
            "max": stats.to_rtt_max,
        },
    }


def _coverage_points(items: Iterable[Any]) -> dict[str, int | None]:
    counts: list[int] = []
    for item in items:
        if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], EdgeStats):
            counts.append(item[1].observations)
        elif isinstance(item, tuple) and len(item) == 2:
            counts.append(int(item[1]))

    total = sum(counts)
    if total <= 0:
        return {str(p): None for p in (50, 75, 90, 95, 99)}

    thresholds = {p: math.ceil(total * p / 100) for p in (50, 75, 90, 95, 99)}
    result: dict[str, int | None] = {}
    running = 0
    for idx, count in enumerate(counts, start=1):
        running += count
        for p, threshold in thresholds.items():
            key = str(p)
            if key not in result and running >= threshold:
                result[key] = idx
    for p in thresholds:
        result.setdefault(str(p), len(counts))
    return result
