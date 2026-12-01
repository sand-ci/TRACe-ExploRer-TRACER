from __future__ import annotations

import hashlib
import ipaddress
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Iterator, Optional

from elasticsearch import Elasticsearch
from elasticsearch.helpers import streaming_bulk

from .analyzer import canonical_route_id


def _as_int(value: Any) -> Optional[int]:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result != 0 else None


def _as_float(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


ENDPOINT_METADATA_FIELDS = (
    "src_host",
    "dest_host",
    "src_site",
    "dest_site",
    "src_netsite",
    "dest_netsite",
    "src_rcsite",
    "dest_rcsite",
)


def _endpoint_metadata(record: Dict[str, Any]) -> Dict[str, str]:
    metadata: Dict[str, str] = {}
    for field in ENDPOINT_METADATA_FIELDS:
        value = record.get(field)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            metadata[field] = text

    measurement_agent = record.get("MA")
    if measurement_agent is not None:
        text = str(measurement_agent).strip()
        if text:
            metadata["measurement_agent"] = text

    return metadata


def _is_ipv6(src: str, record: Dict[str, Any]) -> bool:
    explicit = record.get("ipv6")
    if explicit is not None:
        return bool(explicit)
    try:
        return ipaddress.ip_address(src).version == 6
    except ValueError:
        return ":" in src


def _edge_id(trace_id: str, ordinal: int, from_ip: str, to_ip: str, from_ttl: int, to_ttl: int) -> str:
    payload = f"{trace_id}|{ordinal}|{from_ip}|{to_ip}|{from_ttl}|{to_ttl}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _increment(stats: Optional[Dict[str, Any]], key: str, amount: int = 1) -> None:
    if stats is not None:
        stats[key] = int(stats.get(key, 0)) + amount


def _record_skip(
    stats: Optional[Dict[str, Any]],
    *,
    reason: str,
    skipped_hops: int,
) -> None:
    if stats is None:
        return
    _increment(stats, "records_skipped")
    _increment(stats, "skipped_hops", skipped_hops)
    reasons = stats.setdefault("skip_reasons", {})
    reasons[reason] = int(reasons.get(reason, 0)) + 1


def iter_edge_observations(
    record: Dict[str, Any],
    stats: Optional[Dict[str, Any]] = None,
    *,
    include_endpoint_metadata: bool = True,
) -> Iterator[Dict[str, Any]]:
    _increment(stats, "records_seen")

    timestamp = record.get("@timestamp") or record.get("timestamp")
    src = record.get("src")
    dest = record.get("dest")
    hops = list(record.get("hops") or [])
    ttls_raw = list(record.get("ttls") or [])
    candidate_hops = min(len(hops), len(ttls_raw))

    # Preserve the existing extraction semantics while reporting why a source
    # record could not produce edge observations.
    if not timestamp:
        _record_skip(stats, reason="missing_timestamp", skipped_hops=candidate_hops)
        return
    if not src:
        _record_skip(stats, reason="missing_src", skipped_hops=candidate_hops)
        return
    # An empty destination is incomplete metadata, but it does not invalidate
    # the observed source-to-hop or hop-to-hop topology. Only a missing/null
    # destination is rejected.
    if dest is None:
        _record_skip(stats, reason="missing_dest", skipped_hops=candidate_hops)
        return
    if not hops:
        _record_skip(stats, reason="missing_hops", skipped_hops=0)
        return
    if not ttls_raw:
        _record_skip(stats, reason="missing_ttls", skipped_hops=0)
        return

    try:
        ttls = [int(v) for v in ttls_raw]
    except (TypeError, ValueError):
        _record_skip(stats, reason="invalid_ttls", skipped_hops=candidate_hops)
        return

    length = min(len(hops), len(ttls))
    if length == 0:
        _record_skip(stats, reason="empty_hop_sequence", skipped_hops=0)
        return

    _increment(stats, "records_accepted")
    _increment(stats, "hop_observations_emitted", length)

    hops = [str(v) for v in hops[:length]]
    ttls = ttls[:length]
    asns = list(record.get("asns") or [])
    rtts = list(record.get("rtts") or [])
    src = str(src)
    dest = str(dest)
    trace_id = str(record.get("_id") or record.get("id") or "")
    if not trace_id:
        trace_id = hashlib.sha256(
            (str(timestamp) + "|" + src + "|" + dest + "|" + "|".join(hops)).encode("utf-8")
        ).hexdigest()

    canonical = canonical_route_id(src, dest, ttls, hops)
    ingested_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    common = {
        "@timestamp": str(timestamp),
        "event": {"ingested": ingested_at},
        "source_trace_id": trace_id,
        "src": src,
        "dest": dest,
        "route_sha1": str(record.get("route-sha1") or ""),
        "canonical_route_id": canonical,
        "destination_reached": bool(record.get("destination_reached")),
        "ipv6": _is_ipv6(src, record),
    }
    if include_endpoint_metadata:
        common.update(_endpoint_metadata(record))

    pairs = [(src, 0, None, hops[0], ttls[0], 0)]
    for idx in range(1, length):
        pairs.append((hops[idx - 1], ttls[idx - 1], idx - 1, hops[idx], ttls[idx], idx))

    for ordinal, (from_ip, from_ttl, from_idx, to_ip, to_ttl, to_idx) in enumerate(pairs):
        ttl_delta = int(to_ttl) - int(from_ttl)
        if ttl_delta == 1:
            adjacency = "observed"
        elif ttl_delta > 1:
            adjacency = "gap"
        else:
            adjacency = "anomalous"

        source: Dict[str, Any] = {
            **common,
            "from_ip": str(from_ip),
            "to_ip": str(to_ip),
            "from_ttl": int(from_ttl),
            "to_ttl": int(to_ttl),
            "ttl_delta": ttl_delta,
            "adjacency": adjacency,
            "missing_hops": max(0, ttl_delta - 1),
        }

        if from_idx is not None and from_idx < len(asns):
            from_asn = _as_int(asns[from_idx])
            if from_asn is not None:
                source["from_asn"] = from_asn
        if to_idx < len(asns):
            to_asn = _as_int(asns[to_idx])
            if to_asn is not None:
                source["to_asn"] = to_asn
        if to_idx < len(rtts):
            to_rtt = _as_float(rtts[to_idx])
            if to_rtt is not None:
                source["to_rtt_ms"] = to_rtt

        yield {
            "_id": _edge_id(trace_id, ordinal, str(from_ip), str(to_ip), int(from_ttl), int(to_ttl)),
            "_source": source,
        }


def iter_bulk_actions(
    records: Iterable[Dict[str, Any]],
    target: str,
    stats: Optional[Dict[str, Any]] = None,
    *,
    include_endpoint_metadata: bool = True,
) -> Iterator[Dict[str, Any]]:
    for record in records:
        for edge in iter_edge_observations(
            record,
            stats=stats,
            include_endpoint_metadata=include_endpoint_metadata,
        ):
            yield {
                "_op_type": "create",
                "_index": target,
                "_id": edge["_id"],
                "_source": edge["_source"],
            }


def endpoint_metadata_supported(es: Elasticsearch, target: str) -> bool:
    """Whether the current data-stream write index maps all endpoint fields."""
    try:
        response = es.indices.get_data_stream(name=target)
        streams = response.get("data_streams") or []
        if len(streams) != 1:
            return False
        indices = streams[0].get("indices") or []
        if not indices:
            return False
        write_index = str(indices[-1]["index_name"])
        mappings = es.indices.get_mapping(index=write_index)
        properties = (
            mappings.get(write_index, {})
            .get("mappings", {})
            .get("properties", {})
        )
    except Exception:
        return False

    required = set(ENDPOINT_METADATA_FIELDS) | {"measurement_agent"}
    return required.issubset(properties)


def write_edge_observations(
    es: Elasticsearch,
    records: Iterable[Dict[str, Any]],
    *,
    target: str,
    chunk_size: int = 1000,
) -> Dict[str, Any]:
    created = 0
    duplicates = 0
    errors = 0
    error_samples = []
    include_endpoint_metadata = endpoint_metadata_supported(es, target)
    extraction_stats: Dict[str, Any] = {
        "endpoint_metadata_enabled": include_endpoint_metadata,
        "records_seen": 0,
        "records_accepted": 0,
        "records_skipped": 0,
        "hop_observations_emitted": 0,
        "skipped_hops": 0,
        "skip_reasons": {},
    }

    for ok, item in streaming_bulk(
        es,
        iter_bulk_actions(
            records,
            target,
            stats=extraction_stats,
            include_endpoint_metadata=include_endpoint_metadata,
        ),
        chunk_size=chunk_size,
        raise_on_error=False,
        raise_on_exception=False,
        max_retries=3,
    ):
        if ok:
            created += 1
            continue

        detail = next(iter(item.values()))
        status = int(detail.get("status", 0))
        if status == 409:
            duplicates += 1
        else:
            errors += 1
            if len(error_samples) < 5:
                error = detail.get("error")
                if isinstance(error, dict):
                    error_samples.append({
                        "status": status,
                        "type": error.get("type"),
                        "reason": error.get("reason"),
                    })
                else:
                    error_samples.append({
                        "status": status,
                        "reason": str(error),
                    })

    return {
        **extraction_stats,
        "created": created,
        "duplicates": duplicates,
        "errors": errors,
        "error_samples": error_samples,
    }
