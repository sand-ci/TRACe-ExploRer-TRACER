from __future__ import annotations

from typing import Any, Dict, List, Optional


def endpoint_filters(
    *,
    src: Optional[str] = None,
    dest: Optional[str] = None,
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Endpoint filters for the observation stream.

    ``src``/``dest`` are the public single-IP selectors and keep their
    ``term`` form. ``src_ips``/``dest_ips`` are internal resolved site
    endpoint sets and become ``terms`` filters on the raw keyword values.
    Supplying both forms for one side is a programming error; the API layer
    rejects the equivalent public combination with HTTP 400.
    """
    if src is not None and src_ips is not None:
        raise ValueError("src and src_ips are mutually exclusive")
    if dest is not None and dest_ips is not None:
        raise ValueError("dest and dest_ips are mutually exclusive")

    filters: List[Dict[str, Any]] = []
    if src is not None:
        filters.append({"term": {"src": src}})
    elif src_ips is not None:
        filters.append({"terms": {"src": sorted(set(src_ips))}})
    if dest is not None:
        filters.append({"term": {"dest": dest}})
    elif dest_ips is not None:
        filters.append({"terms": {"dest": sorted(set(dest_ips))}})
    return filters


def empty_endpoint_selection(
    src_ips: Optional[List[str]] = None,
    dest_ips: Optional[List[str]] = None,
) -> bool:
    """True when a resolved endpoint set is present but empty (no matches)."""
    return (src_ips is not None and not src_ips) or (dest_ips is not None and not dest_ips)
