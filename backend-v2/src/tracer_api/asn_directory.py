from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from typing import Dict, Iterable, Optional, Tuple
from urllib.parse import urlencode
from urllib.request import Request, urlopen


RIPESTAT_AS_OVERVIEW_URL = "https://stat.ripe.net/data/as-overview/data.json"
ASN_LABEL_CACHE_TTL_SECONDS = 24 * 60 * 60
ASN_LABEL_FAILURE_TTL_SECONDS = 15 * 60
ASN_LABEL_TIMEOUT_SECONDS = 2.5
ASN_LABEL_MAX_WORKERS = 8

_cache: Dict[int, Tuple[float, Optional[str]]] = {}
_cache_lock = Lock()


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

    holder = (payload.get("data") or {}).get("holder")
    if holder is None:
        return None

    normalized = str(holder).strip()
    return normalized or None


def lookup_asn_holders(asns: Iterable[int]) -> Dict[int, Optional[str]]:
    unique = list(dict.fromkeys(int(asn) for asn in asns))
    if not unique:
        return {}

    now = time.monotonic()
    result: Dict[int, Optional[str]] = {}
    missing = []

    with _cache_lock:
        for asn in unique:
            cached = _cache.get(asn)
            if cached is not None and cached[0] > now:
                result[asn] = cached[1]
            else:
                missing.append(asn)

    if missing:
        workers = min(ASN_LABEL_MAX_WORKERS, len(missing))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(_fetch_holder, asn): asn for asn in missing}
            for future in as_completed(futures):
                asn = futures[future]
                try:
                    holder = future.result()
                except Exception:
                    holder = None

                ttl = (
                    ASN_LABEL_CACHE_TTL_SECONDS
                    if holder is not None
                    else ASN_LABEL_FAILURE_TTL_SECONDS
                )
                expiry = time.monotonic() + ttl
                with _cache_lock:
                    _cache[asn] = (expiry, holder)
                result[asn] = holder

    return {asn: result.get(asn) for asn in unique}


def clear_asn_holder_cache() -> None:
    with _cache_lock:
        _cache.clear()
