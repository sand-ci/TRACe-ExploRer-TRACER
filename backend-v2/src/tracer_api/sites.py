from __future__ import annotations

import ipaddress
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .endpoints import scan_endpoint_profiles


CRIC_BUNDLE = Path(__file__).resolve().parent / "data" / "cric_sites.json"
IDENTITY_SOURCE_RANK = {
    "cric_host": 6,
    "raw_rcsite": 5,
    "raw_netsite": 4,
    "raw_site": 3,
    "host": 2,
    "ip": 1,
}


@lru_cache(maxsize=1)
def load_cric_bundle() -> Dict[str, Any]:
    try:
        payload = json.loads(CRIC_BUNDLE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"hosts": {}, "sites": {}, "source": {}}
    return {
        "hosts": {
            str(host).lower(): str(rcsite)
            for host, rcsite in (payload.get("hosts") or {}).items()
            if host and rcsite
        },
        "sites": dict(payload.get("sites") or {}),
        "source": dict(payload.get("source") or {}),
    }


def _clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"unknown", "none", "null"}:
        return None
    return text


def _full_name(record: Dict[str, Any]) -> Optional[str]:
    institute = _clean(record.get("institute"))
    description = _clean(record.get("description"))
    if description == "(No resource group description)":
        description = None
    name = institute or description
    if not name:
        return None
    country = _clean(record.get("country"))
    return ", ".join(part for part in (name, country) if part)


def _address_family(ip: Optional[str]) -> Optional[str]:
    if not ip:
        return None
    try:
        return "ipv6" if ipaddress.ip_address(ip).version == 6 else "ipv4"
    except ValueError:
        return None


def normalize_endpoint_site(
    profile: Dict[str, Any],
    *,
    cric: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cric = cric or load_cric_bundle()
    hosts = cric.get("hosts") or {}
    sites = cric.get("sites") or {}

    ip = _clean(profile.get("ip"))
    host = _clean(profile.get("host"))
    raw_site = _clean(profile.get("site"))
    netsite = _clean(profile.get("netsite"))
    raw_rcsite = _clean(profile.get("rcsite"))

    cric_rcsite = hosts.get(host.lower()) if host else None

    if cric_rcsite:
        site_id = cric_rcsite
        identity_source = "cric_host"
    elif raw_rcsite:
        site_id = raw_rcsite
        identity_source = "raw_rcsite"
    elif netsite:
        site_id = netsite
        identity_source = "raw_netsite"
    elif raw_site:
        site_id = raw_site
        identity_source = "raw_site"
    elif host:
        site_id = host.lower()
        identity_source = "host"
    elif ip:
        site_id = ip
        identity_source = "ip"
    else:
        raise ValueError("endpoint profile has no usable identity")

    cric_record = sites.get(site_id) or {}
    site_name = _full_name(cric_record) or site_id

    return {
        "site_id": site_id,
        "site_name": site_name,
        "identity_source": identity_source,
        "identity_rank": IDENTITY_SOURCE_RANK[identity_source],
        "cric_rcsite": cric_rcsite,
        "raw_rcsite": raw_rcsite,
        "netsite": netsite,
        "raw_site": raw_site,
        "host": host,
        "ip": ip,
        "address_family": _address_family(ip),
        "cric": {
            "institute": cric_record.get("institute"),
            "description": cric_record.get("description"),
            "country": cric_record.get("country"),
        } if cric_record else None,
        "identity_conflict": bool(
            cric_rcsite and raw_rcsite and cric_rcsite != raw_rcsite
        ),
    }


def _earlier(current: Optional[str], candidate: Optional[str]) -> Optional[str]:
    if candidate is None:
        return current
    if current is None or candidate < current:
        return candidate
    return current


def _later(current: Optional[str], candidate: Optional[str]) -> Optional[str]:
    if candidate is None:
        return current
    if current is None or candidate > current:
        return candidate
    return current


def _sorted(values: Iterable[Optional[str]]) -> List[str]:
    return sorted({str(value) for value in values if value})


def _matches(site: Dict[str, Any], q: Optional[str]) -> bool:
    if q is None:
        return True
    needle = q.strip().lower()
    if not needle:
        raise ValueError("q must contain at least one non-whitespace character")

    candidates: List[str] = [
        str(site.get("site_id") or ""),
        str(site.get("site_name") or ""),
    ]
    for key in (
        "hosts",
        "ips",
        "netsites",
        "raw_sites",
        "raw_rcsites",
        "countries",
        "institutes",
    ):
        candidates.extend(str(value) for value in site.get(key) or [])

    return any(needle in value.lower() for value in candidates)


def query_sites(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool] = None,
    q: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    cric = load_cric_bundle()
    grouped: Dict[str, Dict[str, Any]] = {}
    profile_counts = {"source": 0, "destination": 0}

    for direction in ("source", "destination"):
        profiles = scan_endpoint_profiles(
            es,
            index=index,
            start=start,
            end=end,
            direction=direction,
            ipv6=ipv6,
        )
        profile_counts[direction] = len(profiles)

        for profile in profiles:
            identity = normalize_endpoint_site(profile, cric=cric)
            site_id = identity["site_id"]
            row = grouped.get(site_id)

            if row is None:
                row = {
                    "site_id": site_id,
                    "site_name": identity["site_name"],
                    "identity_source": identity["identity_source"],
                    "identity_rank": identity["identity_rank"],
                    "cric": identity["cric"],
                    "source_trace_count": 0,
                    "destination_trace_count": 0,
                    "source_endpoints": 0,
                    "destination_endpoints": 0,
                    "first_seen": None,
                    "last_seen": None,
                    "_hosts": set(),
                    "_ips": set(),
                    "_netsites": set(),
                    "_raw_sites": set(),
                    "_raw_rcsites": set(),
                    "_countries": set(),
                    "_institutes": set(),
                    "_address_families": set(),
                    "_identity_sources": set(),
                    "_identity_conflicts": 0,
                }
                grouped[site_id] = row

            if identity["identity_rank"] > row["identity_rank"]:
                row["identity_source"] = identity["identity_source"]
                row["identity_rank"] = identity["identity_rank"]
                row["site_name"] = identity["site_name"]
                row["cric"] = identity["cric"]

            trace_count = int(profile.get("trace_count") or 0)
            row[f"{direction}_trace_count"] += trace_count
            row[f"{direction}_endpoints"] += 1
            row["first_seen"] = _earlier(row["first_seen"], profile.get("first_seen"))
            row["last_seen"] = _later(row["last_seen"], profile.get("last_seen"))
            row["_hosts"].add(identity.get("host"))
            row["_ips"].add(identity.get("ip"))
            row["_netsites"].add(identity.get("netsite"))
            row["_raw_sites"].add(identity.get("raw_site"))
            row["_raw_rcsites"].add(identity.get("raw_rcsite"))
            row["_address_families"].add(identity.get("address_family"))
            row["_identity_sources"].add(identity.get("identity_source"))
            if identity["identity_conflict"]:
                row["_identity_conflicts"] += 1
            if identity.get("cric"):
                row["_countries"].add(identity["cric"].get("country"))
                row["_institutes"].add(identity["cric"].get("institute"))

    public: List[Dict[str, Any]] = []
    for row in grouped.values():
        item = {
            "site_id": row["site_id"],
            "site_name": row["site_name"],
            "identity_source": row["identity_source"],
            "identity_sources_seen": _sorted(row["_identity_sources"]),
            "cric": row["cric"],
            "source_trace_count": row["source_trace_count"],
            "destination_trace_count": row["destination_trace_count"],
            "trace_count": row["source_trace_count"] + row["destination_trace_count"],
            "source_endpoints": row["source_endpoints"],
            "destination_endpoints": row["destination_endpoints"],
            "hosts": _sorted(row["_hosts"]),
            "ips": _sorted(row["_ips"]),
            "netsites": _sorted(row["_netsites"]),
            "raw_sites": _sorted(row["_raw_sites"]),
            "raw_rcsites": _sorted(row["_raw_rcsites"]),
            "countries": _sorted(row["_countries"]),
            "institutes": _sorted(row["_institutes"]),
            "address_families": _sorted(row["_address_families"]),
            "identity_conflicts": row["_identity_conflicts"],
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
        }
        if _matches(item, q):
            public.append(item)

    public.sort(
        key=lambda row: (
            -int(row["trace_count"]),
            -IDENTITY_SOURCE_RANK.get(str(row["identity_source"]), 0),
            str(row["site_name"]).lower(),
            str(row["site_id"]).lower(),
        )
    )

    return {
        "sites": public[:limit],
        "diagnostics": {
            "source_profiles_scanned": profile_counts["source"],
            "destination_profiles_scanned": profile_counts["destination"],
            "normalized_sites": len(grouped),
            "cric_host_mappings": len(cric.get("hosts") or {}),
            "cric_site_records": len(cric.get("sites") or {}),
        },
        "cric_source": cric.get("source") or {},
    }


def hosts_for_site_id(site_id: str) -> List[str]:
    cric = load_cric_bundle()
    return sorted(
        host
        for host, rcsite in (cric.get("hosts") or {}).items()
        if rcsite == site_id
    )


def site_selector_filter(prefix: str, site_id: str) -> Dict[str, Any]:
    hosts = hosts_for_site_id(site_id)
    should: List[Dict[str, Any]] = [
        {"term": {f"{prefix}_rcsite": site_id}},
        {"term": {f"{prefix}_netsite": site_id}},
        {"term": {f"{prefix}_site": site_id}},
    ]
    if hosts:
        should.append({"terms": {f"{prefix}_host": hosts}})

    return {
        "bool": {
            "should": should,
            "minimum_should_match": 1,
        }
    }
