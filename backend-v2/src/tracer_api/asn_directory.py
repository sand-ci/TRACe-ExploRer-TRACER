"""ASN -> registered holder name lookup.

Primary source: the ``ps_asns`` index on the same Elasticsearch cluster
(document ID = ASN, field ``owner``), read with one batched ``mget``. It is
local to the data platform and answers in tens of milliseconds.

Fallback: RIPEstat ``as-overview`` for public ASNs that ``ps_asns`` does not
contain, or for every ASN when ``ps_asns`` cannot be read (for example an
identity without read access). The fallback is bounded per request because
RIPEstat can take many seconds to answer.

Results are cached in-process: holder names for 24 h, failures for 15 min.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ASN_INDEX_DEFAULT = "ps_asns"
RIPESTAT_AS_OVERVIEW_URL = "https://stat.ripe.net/data/as-overview/data.json"
ASN_LABEL_CACHE_TTL_SECONDS = 24 * 60 * 60
ASN_LABEL_FAILURE_TTL_SECONDS = 15 * 60
ASN_LABEL_TIMEOUT_SECONDS = 2.5
ASN_LABEL_MAX_WORKERS = 8
RIPESTAT_FALLBACK_LIMIT = 10
ES_MGET_TIMEOUT_SECONDS = 5.0

# IANA special-purpose ASNs: never sent to RIPEstat.
_RESERVED_RANGES: Tuple[Tuple[int, int], ...] = (
    (0, 0),
    (23456, 23456),            # AS_TRANS
    (64496, 64511),            # documentation
    (64512, 65534),            # private use
    (65535, 65535),
    (65536, 65551),            # documentation
    (65552, 131071),           # reserved
    (4200000000, 4294967294),  # private use
    (4294967295, 4294967295),
)


class AsnLabel(NamedTuple):
    holder: Optional[str]
    source: str  # "ps_asns" | "ripestat" | "unresolved"


_cache: Dict[int, Tuple[float, AsnLabel]] = {}
_cache_lock = Lock()


def is_special_purpose_asn(asn: int) -> bool:
    return any(low <= asn <= high for low, high in _RESERVED_RANGES)


def _normalize(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _fetch_holder(asn: int) -> Optional[str]:
    query = urlencode({"resource": f"AS{asn}", "sourceapp": "TRACER-v2"})
    request = Request(
        f"{RIPESTAT_AS_OVERVIEW_URL}?{query}",
        headers={"User-Agent": "TRACER-v2/0.1"},
    )
    with urlopen(request, timeout=ASN_LABEL_TIMEOUT_SECONDS) as response:
        payload = json.load(response)

    if payload.get("status") != "ok":
        return None
    return _normalize((payload.get("data") or {}).get("holder"))


def _from_ps_asns(es, index: str, asns: List[int]) -> Tuple[Dict[int, str], Optional[str]]:
    """Return ({asn: owner} for found documents, error name or None)."""
    try:
        response = es.options(request_timeout=ES_MGET_TIMEOUT_SECONDS).mget(
            index=index,
            ids=[str(asn) for asn in asns],
            source=["owner"],
        )
    except Exception as exc:  # unavailable, unauthorized, timeout: fall back
        return {}, type(exc).__name__
    found: Dict[int, str] = {}
    for doc in response.get("docs") or []:
        if not doc.get("found"):
            continue
        try:
            asn = int(doc.get("_id"))
        except (TypeError, ValueError):
            continue
        owner = _normalize((doc.get("_source") or {}).get("owner"))
        if owner:
            found[asn] = owner
    return found, None


def _store(asn: int, label: AsnLabel) -> None:
    ttl = ASN_LABEL_CACHE_TTL_SECONDS if label.holder is not None else ASN_LABEL_FAILURE_TTL_SECONDS
    with _cache_lock:
        _cache[asn] = (time.monotonic() + ttl, label)


def lookup_asn_labels(
    asns: Iterable[int],
    *,
    es=None,
    index: str = ASN_INDEX_DEFAULT,
) -> Tuple[Dict[int, AsnLabel], Dict[str, Any]]:
    """Resolve ASNs to holder names. Returns (labels, diagnostics)."""
    unique = list(dict.fromkeys(int(asn) for asn in asns))
    diagnostics: Dict[str, Any] = {
        "cache_hits": 0,
        "ps_asns": {"index": index, "requested": 0, "found": 0, "error": None},
        "ripestat": {"attempted": 0, "resolved": 0, "skipped_special_purpose": 0, "deferred": 0},
    }
    if not unique:
        return {}, diagnostics

    now = time.monotonic()
    result: Dict[int, AsnLabel] = {}
    missing: List[int] = []
    with _cache_lock:
        for asn in unique:
            cached = _cache.get(asn)
            if cached is not None and cached[0] > now:
                result[asn] = cached[1]
            else:
                missing.append(asn)
    diagnostics["cache_hits"] = len(unique) - len(missing)

    if missing and es is not None:
        found, error = _from_ps_asns(es, index, missing)
        diagnostics["ps_asns"].update({"requested": len(missing), "found": len(found), "error": error})
        for asn, owner in found.items():
            label = AsnLabel(owner, "ps_asns")
            _store(asn, label)
            result[asn] = label
        missing = [asn for asn in missing if asn not in found]

    fallback = [asn for asn in missing if not is_special_purpose_asn(asn)]
    diagnostics["ripestat"]["skipped_special_purpose"] = len(missing) - len(fallback)
    for asn in missing:
        if is_special_purpose_asn(asn):
            label = AsnLabel(None, "unresolved")
            _store(asn, label)
            result[asn] = label

    attempt, deferred = fallback[:RIPESTAT_FALLBACK_LIMIT], fallback[RIPESTAT_FALLBACK_LIMIT:]
    diagnostics["ripestat"]["deferred"] = len(deferred)
    for asn in deferred:
        # Not cached: a later request may resolve them within its own budget.
        result[asn] = AsnLabel(None, "unresolved")

    if attempt:
        diagnostics["ripestat"]["attempted"] = len(attempt)
        workers = min(ASN_LABEL_MAX_WORKERS, len(attempt))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(_fetch_holder, asn): asn for asn in attempt}
            for future in as_completed(futures):
                asn = futures[future]
                try:
                    holder = future.result()
                except Exception:
                    holder = None
                label = AsnLabel(holder, "ripestat" if holder is not None else "unresolved")
                if holder is not None:
                    diagnostics["ripestat"]["resolved"] += 1
                _store(asn, label)
                result[asn] = label

    return {asn: result[asn] for asn in unique}, diagnostics


def lookup_asn_holders(asns: Iterable[int], *, es=None, index: str = ASN_INDEX_DEFAULT) -> Dict[int, Optional[str]]:
    """Holder names only (compatibility wrapper around lookup_asn_labels)."""
    labels, _ = lookup_asn_labels(asns, es=es, index=index)
    return {asn: label.holder for asn, label in labels.items()}


def clear_asn_holder_cache() -> None:
    with _cache_lock:
        _cache.clear()
