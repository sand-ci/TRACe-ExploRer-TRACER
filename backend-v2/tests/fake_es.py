"""In-memory stand-in for the edge-observation stream.

Implements only the Elasticsearch query/aggregation subset used by the site,
corridor and route-ranking modules, so tests exercise real query construction
against realistic observation documents instead of hand-written responses.
"""

from __future__ import annotations

import fnmatch
from datetime import datetime, timezone
import hashlib
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


def _sort_key(value: Any) -> Tuple[int, Any]:
    if value is None:
        return (0, "")
    if isinstance(value, bool):
        return (1, int(value))
    return (2, value) if isinstance(value, (int, float)) else (3, str(value))


def _match_term(doc_value: Any, spec: Any) -> bool:
    if isinstance(spec, dict):
        value = spec.get("value")
        if spec.get("case_insensitive") and isinstance(doc_value, str) and isinstance(value, str):
            return doc_value.lower() == value.lower()
        return doc_value == value
    return doc_value == spec


def _as_instant(value: Any) -> Any:
    """Parse ISO timestamps so comparisons are chronological like Elasticsearch
    (string comparison would order "11:00:00.000Z" before "11:00:00Z")."""
    if not isinstance(value, str):
        return value
    text = value.replace("Z", "+00:00")
    if "." in text:
        head, _, rest = text.partition(".")
        digits = "".join(ch for ch in rest if ch.isdigit())
        tz = rest[len(digits):]
        text = f"{head}.{(digits + '000000')[:6]}{tz}"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return value
    # Elasticsearch treats timestamps without an offset as UTC.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _range_ok(doc_value: Any, spec: Dict[str, Any]) -> bool:
    # Date math ("now-1h") is treated as unbounded; ISO bounds are compared.
    for op, bound in spec.items():
        if not isinstance(bound, str) or bound.startswith("now") or doc_value is None:
            continue
        left, right = _as_instant(doc_value), _as_instant(bound)
        if op == "gte" and not left >= right:
            return False
        if op == "lt" and not left < right:
            return False
    return True


def matches(doc: Dict[str, Any], clause: Dict[str, Any]) -> bool:
    (kind, body), = clause.items()
    if kind == "bool":
        if not all(matches(doc, c) for c in body.get("filter", [])):
            return False
        should = body.get("should") or []
        if should:
            needed = body.get("minimum_should_match", 1)
            if sum(1 for c in should if matches(doc, c)) < needed:
                return False
        return True
    (field, spec), = body.items() if kind != "exists" else ((body["field"], None),)
    value = doc.get(field)
    if kind == "term":
        return _match_term(value, spec)
    if kind == "terms":
        return value in set(spec)
    if kind == "exists":
        return value is not None
    if kind == "range":
        return _range_ok(value, spec)
    if kind == "wildcard":
        pattern = spec["value"]
        if value is None:
            return False
        if spec.get("case_insensitive"):
            return fnmatch.fnmatchcase(str(value).lower(), pattern.lower())
        return fnmatch.fnmatchcase(str(value), pattern)
    raise NotImplementedError(kind)


class FakeObservationES:
    def __init__(self, docs: Iterable[Dict[str, Any]]):
        self.docs = list(docs)
        self.calls: List[Dict[str, Any]] = []

    def _filtered(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [doc for doc in self.docs if matches(doc, query)]

    def search(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(kwargs)
        docs = self._filtered(kwargs.get("query") or {"bool": {}})
        aggs = kwargs.get("aggs")
        if aggs:
            (name, spec), = aggs.items()
            if "min" in spec:
                values = [d.get(spec["min"]["field"]) for d in docs if d.get(spec["min"]["field"]) is not None]
                oldest = min(values, key=_as_instant) if values else None
                return {"took": 1, "aggregations": {name: {"value": oldest, "value_as_string": oldest}}}
            if "filters" in spec:
                return {"took": 1, "aggregations": {name: self._filters(docs, spec)}}
            return {"took": 1, "aggregations": {name: self._composite(docs, spec)}}
        return {"took": 1, "hits": {"hits": self._hits(docs, kwargs)}}

    def _composite(self, docs: List[Dict[str, Any]], spec: Dict[str, Any]) -> Dict[str, Any]:
        composite = spec["composite"]
        names: List[str] = []
        fields: List[Tuple[str, bool]] = []
        for source in composite["sources"]:
            (name, body), = source.items()
            names.append(name)
            fields.append((body["terms"]["field"], bool(body["terms"].get("missing_bucket"))))

        groups: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
        for doc in docs:
            key = []
            skip = False
            for field, missing in fields:
                value = doc.get(field)
                if value is None and not missing:
                    skip = True
                    break
                key.append(value)
            if not skip:
                groups.setdefault(tuple(key), []).append(doc)

        ordered = sorted(groups, key=lambda key: tuple(_sort_key(v) for v in key))
        after = composite.get("after")
        if after is not None:
            after_key = tuple(_sort_key(after.get(name)) for name in names)
            ordered = [k for k in ordered if tuple(_sort_key(v) for v in k) > after_key]
        page = ordered[: composite["size"]]

        buckets = []
        for key in page:
            members = groups[key]
            bucket: Dict[str, Any] = {"key": dict(zip(names, key)), "doc_count": len(members)}
            for sub_name, sub in (spec.get("aggs") or {}).items():
                (kind, body), = sub.items()
                if kind == "top_hits":
                    source = body.get("_source") or {}
                    bucket[sub_name] = {
                        "hits": {
                            "hits": self._hits(
                                members,
                                {"sort": body.get("sort"), "size": body.get("size", 3),
                                 "_source": source.get("includes") if isinstance(source, dict) else source},
                            )
                        }
                    }
                    continue
                values = [d.get(body["field"]) for d in members if d.get(body["field"]) is not None]
                if kind in ("min", "max"):
                    picked = (min if kind == "min" else max)(values) if values else None
                    bucket[sub_name] = {"value": picked, "value_as_string": picked}
                elif kind == "cardinality":
                    bucket[sub_name] = {"value": len(set(values))}
                elif kind == "percentiles":
                    ordered = sorted(values)
                    out = {}
                    for pct in body.get("percents", [50]):
                        if not ordered:
                            out[f"{float(pct)}"] = None
                            continue
                        rank = (len(ordered) - 1) * float(pct) / 100.0
                        low, high = int(rank), min(int(rank) + 1, len(ordered) - 1)
                        out[f"{float(pct)}"] = ordered[low] + (ordered[high] - ordered[low]) * (rank - low)
                    bucket[sub_name] = {"values": out}
                elif kind in ("value_count",):
                    bucket[sub_name] = {"value": len(values)}
                elif kind == "sum":
                    bucket[sub_name] = {"value": sum(values)}
                else:
                    raise NotImplementedError(kind)
            buckets.append(bucket)

        result: Dict[str, Any] = {"buckets": buckets}
        if buckets:
            result["after_key"] = dict(buckets[-1]["key"])
        return result

    def _filters(self, docs: List[Dict[str, Any]], spec: Dict[str, Any]) -> Dict[str, Any]:
        buckets: Dict[str, Any] = {}
        for key, query in spec["filters"]["filters"].items():
            members = [d for d in docs if matches(d, query)]
            bucket: Dict[str, Any] = {"doc_count": len(members)}
            for sub_name, sub in (spec.get("aggs") or {}).items():
                (kind, body), = sub.items()
                if kind != "top_hits":
                    raise NotImplementedError(kind)
                source = body.get("_source") or {}
                bucket[sub_name] = {"hits": {"hits": self._hits(members, {
                    "sort": body.get("sort"), "size": body.get("size", 3),
                    "_source": source.get("includes") if isinstance(source, dict) else source,
                })}}
            buckets[key] = bucket
        return {"buckets": buckets}

    def _hits(self, docs: List[Dict[str, Any]], kwargs: Dict[str, Any]) -> List[Dict[str, Any]]:
        sort_spec = kwargs.get("sort") or []
        fields = [(next(iter(s)), next(iter(s.values()))["order"]) for s in sort_spec]

        def key(doc: Dict[str, Any]) -> Tuple:
            parts = []
            for field, order in fields:
                value = _sort_key(doc.get(field))
                if order == "desc":
                    value = (-value[0], _Reverse(value[1]))
                parts.append(value)
            return tuple(parts)

        ordered = sorted(docs, key=key)
        search_after = kwargs.get("search_after")
        if search_after is not None:
            boundary = key({field: value for (field, _), value in zip(fields, search_after)})
            ordered = [d for d in ordered if key(d) > boundary]
        size = kwargs.get("size", 10)
        include = kwargs.get("_source")
        hits = []
        for doc in ordered[:size]:
            source = {k: doc.get(k) for k in include if k in doc} if include else dict(doc)
            hits.append({"_source": source, "sort": [doc.get(field) for field, _ in fields]})
        return hits


class _Reverse:
    def __init__(self, value: Any):
        self.value = value

    def __lt__(self, other: "_Reverse") -> bool:
        return self.value > other.value

    def __gt__(self, other: "_Reverse") -> bool:
        return self.value < other.value

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Reverse) and self.value == other.value


def canonical_route_id(src: str, dest: str, ttls: Sequence[int], hops: Sequence[str]) -> str:
    payload = src + "|" + dest + "|" + "|".join(f"{t}:{h}" for t, h in zip(ttls, hops))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def trace_docs(
    trace_id: str,
    timestamp: str,
    src: str,
    dest: str,
    hops: Sequence[Tuple[int, str, Optional[int], Optional[float]]],
    *,
    destination_reached: bool = True,
    ipv6: Optional[bool] = None,
    meta: Optional[Dict[str, str]] = None,
    route_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Build observation docs exactly as the extractor does for one trace."""
    ttls = [h[0] for h in hops]
    ips = [h[1] for h in hops]
    common = {
        "@timestamp": timestamp,
        "source_trace_id": trace_id,
        "src": src,
        "dest": dest,
        "route_sha1": "legacy-" + trace_id,
        "canonical_route_id": route_id or canonical_route_id(src, dest, ttls, ips),
        "destination_reached": destination_reached,
        "ipv6": (":" in src) if ipv6 is None else ipv6,
    }
    common.update(meta or {})
    pairs = [(src, 0, None, hops[0])]
    for i in range(1, len(hops)):
        pairs.append((hops[i - 1][1], hops[i - 1][0], hops[i - 1], hops[i]))
    docs = []
    for from_ip, from_ttl, from_hop, to_hop in pairs:
        delta = to_hop[0] - from_ttl
        doc = dict(common)
        doc.update(
            {
                "from_ip": from_ip,
                "to_ip": to_hop[1],
                "from_ttl": from_ttl,
                "to_ttl": to_hop[0],
                "ttl_delta": delta,
                "adjacency": "observed" if delta == 1 else ("gap" if delta > 1 else "anomalous"),
                "missing_hops": max(0, delta - 1),
            }
        )
        if from_hop is not None and from_hop[2] is not None:
            doc["from_asn"] = from_hop[2]
        if to_hop[2] is not None:
            doc["to_asn"] = to_hop[2]
        if to_hop[3] is not None:
            doc["to_rtt_ms"] = to_hop[3]
        docs.append(doc)
    return docs
