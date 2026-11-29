from __future__ import annotations

import hashlib
import ipaddress
import math
from typing import Any, Dict, List, Optional


RAW_SOURCE_FIELDS = [
    "@timestamp",
    "timestamp",
    "src",
    "dest",
    "hops",
    "ttls",
    "asns",
    "rtts",
    "route-sha1",
    "destination_reached",
    "ipv6",
]


class DuplicateTraceIdError(RuntimeError):
    pass


def _coerce_int(value: Any) -> Optional[int]:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result != 0 else None


def _coerce_float(value: Any) -> Optional[float]:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _is_ipv6(src: str, record: Dict[str, Any]) -> bool:
    explicit = record.get("ipv6")
    if explicit is not None:
        return bool(explicit)
    try:
        return ipaddress.ip_address(src).version == 6
    except ValueError:
        return ":" in src


def canonical_route_id(src: str, dest: str, ttls: List[int], hops: List[str]) -> str:
    pairs = [f"{ttl}:{hop}" for ttl, hop in zip(ttls, hops)]
    payload = "|".join([src, dest, *pairs])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fetch_raw_trace(es, *, index: str, trace_id: str) -> Optional[Dict[str, Any]]:
    response = es.search(
        index=index,
        size=2,
        query={"ids": {"values": [trace_id]}},
        _source=RAW_SOURCE_FIELDS,
        track_total_hits=False,
    )
    hits = (response.get("hits") or {}).get("hits") or []
    if not hits:
        return None
    if len(hits) > 1:
        raise DuplicateTraceIdError(
            f"Trace ID {trace_id!r} matched multiple raw documents"
        )

    hit = hits[0]
    source = dict(hit.get("_source") or {})
    source["_id"] = hit.get("_id")
    source["_index"] = hit.get("_index")
    return source


def normalize_raw_trace(
    record: Dict[str, Any],
    *,
    index_pattern: str = "ps_trace-*",
) -> Dict[str, Any]:
    trace_id = str(record.get("_id") or "")
    if not trace_id:
        raise ValueError("Raw trace is missing its document ID")

    src_value = record.get("src")
    dest_value = record.get("dest")
    if src_value is None:
        raise ValueError("Raw trace is missing src")
    if dest_value is None:
        raise ValueError("Raw trace is missing dest")

    src = str(src_value)
    dest = str(dest_value)

    hops = [str(value) for value in (record.get("hops") or [])]
    try:
        ttls = [int(value) for value in (record.get("ttls") or [])]
    except (TypeError, ValueError) as exc:
        raise ValueError("Raw trace contains invalid TTL values") from exc

    length = min(len(hops), len(ttls))
    hops = hops[:length]
    ttls = ttls[:length]
    asns = list(record.get("asns") or [])
    rtts = list(record.get("rtts") or [])

    hop_rows: List[Dict[str, Any]] = []
    for idx, (ttl, ip) in enumerate(zip(ttls, hops)):
        hop_rows.append(
            {
                "ttl": ttl,
                "ip": ip,
                "asn": _coerce_int(asns[idx]) if idx < len(asns) else None,
                "rtt_ms": _coerce_float(rtts[idx]) if idx < len(rtts) else None,
            }
        )

    relationships: List[Dict[str, Any]] = []
    if hop_rows:
        pairs = [(src, 0, hop_rows[0]["ip"], hop_rows[0]["ttl"])]
        for idx in range(1, len(hop_rows)):
            pairs.append(
                (
                    hop_rows[idx - 1]["ip"],
                    hop_rows[idx - 1]["ttl"],
                    hop_rows[idx]["ip"],
                    hop_rows[idx]["ttl"],
                )
            )

        for from_ip, from_ttl, to_ip, to_ttl in pairs:
            ttl_delta = int(to_ttl) - int(from_ttl)
            if ttl_delta == 1:
                adjacency = "observed"
            elif ttl_delta > 1:
                adjacency = "gap"
            else:
                adjacency = "anomalous"

            relationships.append(
                {
                    "from_ip": from_ip,
                    "to_ip": to_ip,
                    "from_ttl": int(from_ttl),
                    "to_ttl": int(to_ttl),
                    "ttl_delta": ttl_delta,
                    "adjacency": adjacency,
                    "missing_hops": max(0, ttl_delta - 1),
                }
            )

    timestamp = record.get("@timestamp") or record.get("timestamp")

    return {
        "trace_id": trace_id,
        "timestamp": str(timestamp) if timestamp is not None else None,
        "route_id": canonical_route_id(src, dest, ttls, hops),
        "legacy_route_sha1": str(record.get("route-sha1") or ""),
        "src": src,
        "dest": dest,
        "ipv6": _is_ipv6(src, record),
        "destination_reached": bool(record.get("destination_reached")),
        "source": {
            "name": "raw_ps_trace",
            "index_pattern": index_pattern,
            "matched_index": record.get("_index"),
            "authoritative": True,
        },
        "hops": hop_rows,
        "relationships": relationships,
    }
