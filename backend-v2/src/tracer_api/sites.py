from __future__ import annotations

import ipaddress
import json
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .endpoints import scan_endpoint_profiles_detailed
from .ttl_cache import TTLCache


DATA_DIR = Path(__file__).resolve().parent / "data"
CRIC_BUNDLE = DATA_DIR / "cric_sites.json"
OVERRIDE_BUNDLE = DATA_DIR / "site_overrides.json"

# Higher rank wins when profiles for one site disagree on provenance.
IDENTITY_SOURCE_RANK = {
    "cric_host": 7,
    "override": 6,
    "raw_rcsite": 5,
    "raw_netsite": 4,
    "raw_site": 3,
    "host": 2,
    "ip": 1,
}
SITE_ID_PRECEDENCE = [
    "cric_host",
    "override",
    "raw_rcsite",
    "raw_netsite",
    "raw_site",
    "host",
    "ip",
]

DIRECTORY_DEFAULT_START = "now-2h"
DIRECTORY_SCAN_LIMIT = 5000
DIRECTORY_MAX_LIMIT = 500
DIRECTORY_CACHE = TTLCache(ttl_seconds=120, max_entries=32)

_OVERRIDE_REQUIRED_FIELDS = ("site_id", "reason", "reviewed_by", "reviewed_at")
_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class OverrideError(ValueError):
    """The reviewed override bundle is malformed."""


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


def canonical_ip(value: str) -> Optional[str]:
    try:
        return ipaddress.ip_address(str(value).strip()).compressed
    except ValueError:
        return None


def ip_spellings(value: str) -> List[str]:
    """Return plausible stored spellings of one IP address.

    Observation ``src``/``dest`` are keyword fields holding the producer's
    spelling (for example uncompressed IPv6 without zero padding), so exact
    term matching must try the common textual forms.
    """
    try:
        address = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return [str(value)]
    forms = {str(value).strip(), address.compressed, address.exploded}
    if address.version == 6:
        forms.add(":".join(format(int(group, 16), "x") for group in address.exploded.split(":")))
    return sorted(forms)


def validate_override_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise OverrideError("override bundle must be a JSON object")
    if payload.get("version") != 1:
        raise OverrideError("unsupported override bundle version")

    hosts: Dict[str, Dict[str, Any]] = {}
    ips: Dict[str, Dict[str, Any]] = {}

    def check_entry(kind: str, key: str, entry: Any) -> Dict[str, Any]:
        if not isinstance(entry, dict):
            raise OverrideError(f"{kind} override {key!r} must be an object")
        for field in _OVERRIDE_REQUIRED_FIELDS:
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise OverrideError(f"{kind} override {key!r} requires non-empty {field!r}")
        if not _DATE_RE.match(entry["reviewed_at"]):
            raise OverrideError(f"{kind} override {key!r} reviewed_at must be YYYY-MM-DD")
        return {
            "site_id": entry["site_id"].strip(),
            "site_name": (entry.get("site_name") or "").strip() or None,
            "reason": entry["reason"].strip(),
            "reviewed_by": entry["reviewed_by"].strip(),
            "reviewed_at": entry["reviewed_at"],
            "reference": (entry.get("reference") or "").strip() or None,
        }

    for key, entry in (payload.get("hosts") or {}).items():
        host = str(key).strip()
        # Exact hostnames only: no wildcards, leading dots, or suffix patterns.
        if host != host.lower() or not _HOSTNAME_RE.match(host):
            raise OverrideError(f"host override key {key!r} must be an exact lowercase hostname")
        hosts[host] = check_entry("host", host, entry)

    for key, entry in (payload.get("ips") or {}).items():
        canonical = canonical_ip(key)
        if canonical is None or "/" in str(key):
            raise OverrideError(f"ip override key {key!r} must be one exact IP address")
        if canonical in ips:
            raise OverrideError(f"ip override {key!r} duplicates another spelling of the same address")
        ips[canonical] = check_entry("ip", canonical, entry)

    return {"hosts": hosts, "ips": ips}


@lru_cache(maxsize=1)
def load_override_bundle() -> Dict[str, Any]:
    """Load reviewed overrides. A malformed bundle disables all overrides and
    is reported through ``status``/``error`` rather than partially applied."""
    try:
        payload = json.loads(OVERRIDE_BUNDLE.read_text(encoding="utf-8"))
    except OSError:
        return {"hosts": {}, "ips": {}, "status": "missing", "error": None}
    except ValueError as exc:
        return {"hosts": {}, "ips": {}, "status": "invalid", "error": f"invalid JSON: {exc}"}
    try:
        validated = validate_override_payload(payload)
    except OverrideError as exc:
        return {"hosts": {}, "ips": {}, "status": "invalid", "error": str(exc)}
    return {**validated, "status": "loaded", "error": None}


def override_source_summary(overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    overrides = overrides if overrides is not None else load_override_bundle()
    return {
        "status": overrides.get("status"),
        "error": overrides.get("error"),
        "host_entries": len(overrides.get("hosts") or {}),
        "ip_entries": len(overrides.get("ips") or {}),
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
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cric = cric or load_cric_bundle()
    overrides = overrides if overrides is not None else load_override_bundle()
    hosts = cric.get("hosts") or {}
    sites = cric.get("sites") or {}

    ip = _clean(profile.get("ip"))
    host = _clean(profile.get("host"))
    raw_site = _clean(profile.get("site"))
    netsite = _clean(profile.get("netsite"))
    raw_rcsite = _clean(profile.get("rcsite"))

    cric_rcsite = hosts.get(host.lower()) if host else None

    override_entry: Optional[Dict[str, Any]] = None
    override_match: Optional[Tuple[str, str]] = None
    if host and host.lower() in (overrides.get("hosts") or {}):
        override_entry = overrides["hosts"][host.lower()]
        override_match = ("host", host.lower())
    elif ip and canonical_ip(ip) in (overrides.get("ips") or {}):
        override_entry = overrides["ips"][canonical_ip(ip)]
        override_match = ("ip", str(canonical_ip(ip)))

    if cric_rcsite:
        site_id = cric_rcsite
        identity_source = "cric_host"
    elif override_entry:
        site_id = override_entry["site_id"]
        identity_source = "override"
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
    site_name = _full_name(cric_record)
    if not site_name and identity_source == "override" and override_entry:
        site_name = override_entry.get("site_name")
    site_name = site_name or site_id

    override_public = None
    if override_entry and override_match:
        override_public = {
            "matched_on": override_match[0],
            "key": override_match[1],
            "site_id": override_entry["site_id"],
            "reason": override_entry["reason"],
            "reviewed_by": override_entry["reviewed_by"],
            "reviewed_at": override_entry["reviewed_at"],
            "reference": override_entry.get("reference"),
            "applied": identity_source == "override",
        }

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
        "override": override_public,
        # The assigned site disagrees with the producer's own rcsite.
        "identity_conflict": bool(raw_rcsite and site_id != raw_rcsite and identity_source in {"cric_host", "override"}),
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


def endpoint_public(identity: Dict[str, Any], profile: Dict[str, Any]) -> Dict[str, Any]:
    """Public per-endpoint evidence: assigned identity plus raw aliases."""
    ip = identity.get("ip")
    return {
        # ``ip`` keeps the stored spelling (usable as an exact src/dest filter);
        # ``ip_canonical`` matches topology node IDs, which Elasticsearch
        # returns in compressed form for ip-typed fields.
        "ip": ip,
        "ip_canonical": canonical_ip(ip) if ip else None,
        "host": identity.get("host"),
        "address_family": identity.get("address_family"),
        "site_id": identity["site_id"],
        "identity_source": identity["identity_source"],
        "cric_rcsite": identity.get("cric_rcsite"),
        "override": identity.get("override"),
        "raw": {
            "site": identity.get("raw_site"),
            "netsite": identity.get("netsite"),
            "rcsite": identity.get("raw_rcsite"),
        },
        "trace_count": int(profile.get("trace_count") or 0),
        "first_seen": profile.get("first_seen"),
        "last_seen": profile.get("last_seen"),
        "historical_null_metadata": bool(profile.get("historical_null_metadata")),
        "metadata_variants": int(profile.get("metadata_variants") or 0),
    }


def _scan_directions(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool],
    scan_limit: int,
) -> Dict[str, Tuple[List[Dict[str, Any]], Dict[str, Any]]]:
    def run(direction: str):
        return scan_endpoint_profiles_detailed(
            es,
            index=index,
            start=start,
            end=end,
            direction=direction,
            ipv6=ipv6,
            scan_limit=scan_limit,
        )

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="tracer-sites") as pool:
        futures = {direction: pool.submit(run, direction) for direction in ("source", "destination")}
        return {direction: future.result() for direction, future in futures.items()}


def build_site_directory(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool] = None,
    scan_limit: int = DIRECTORY_SCAN_LIMIT,
) -> Dict[str, Any]:
    """Build the uncached, unfiltered normalized site directory."""
    cric = load_cric_bundle()
    overrides = load_override_bundle()
    grouped: Dict[str, Dict[str, Any]] = {}
    scans = _scan_directions(es, index=index, start=start, end=end, ipv6=ipv6, scan_limit=scan_limit)

    for direction in ("source", "destination"):
        profiles, _ = scans[direction]
        for profile in profiles:
            identity = normalize_endpoint_site(profile, cric=cric, overrides=overrides)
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
                    "_overrides": 0,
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
            if identity["identity_source"] == "override":
                row["_overrides"] += 1
            if identity.get("cric"):
                row["_countries"].add(identity["cric"].get("country"))
                row["_institutes"].add(identity["cric"].get("institute"))

    public: List[Dict[str, Any]] = []
    for row in grouped.values():
        public.append(
            {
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
                "override_endpoints": row["_overrides"],
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
            }
        )

    public.sort(
        key=lambda row: (
            -int(row["trace_count"]),
            -IDENTITY_SOURCE_RANK.get(str(row["identity_source"]), 0),
            str(row["site_name"]).lower(),
            str(row["site_id"]).lower(),
        )
    )

    source_diag = scans["source"][1]
    destination_diag = scans["destination"][1]
    return {
        "sites": public,
        "diagnostics": {
            "source_profiles_scanned": source_diag["profiles_scanned"],
            "destination_profiles_scanned": destination_diag["profiles_scanned"],
            "profile_scan_limit": scan_limit,
            "source_scan_truncated": source_diag["scan_truncated"],
            "destination_scan_truncated": destination_diag["scan_truncated"],
            "scan_truncated": bool(source_diag["scan_truncated"] or destination_diag["scan_truncated"]),
            "elasticsearch_took_ms": {
                "source": source_diag["elasticsearch_took_ms"],
                "destination": destination_diag["elasticsearch_took_ms"],
            },
            "trace_count_method": source_diag.get("trace_count_method"),
            "normalized_sites": len(grouped),
            "cric_host_mappings": len(cric.get("hosts") or {}),
            "cric_site_records": len(cric.get("sites") or {}),
        },
        "cric_source": cric.get("source") or {},
        "override_source": override_source_summary(overrides),
    }


def query_sites(
    es,
    *,
    index: str,
    start: str,
    end: str,
    ipv6: Optional[bool] = None,
    q: Optional[str] = None,
    limit: int = 50,
    use_cache: bool = True,
) -> Dict[str, Any]:
    if limit < 1 or limit > DIRECTORY_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {DIRECTORY_MAX_LIMIT}")
    if q is not None and not q.strip():
        raise ValueError("q must contain at least one non-whitespace character")

    def compute() -> Dict[str, Any]:
        return build_site_directory(es, index=index, start=start, end=end, ipv6=ipv6)

    if use_cache:
        directory, cache_info = DIRECTORY_CACHE.get_or_compute((index, start, end, ipv6), compute)
    else:
        directory, cache_info = compute(), {"hit": False, "age_seconds": 0.0, "ttl_seconds": None}

    matched = [row for row in directory["sites"] if _matches(row, q)]
    diagnostics = dict(directory["diagnostics"])
    diagnostics.update(
        {
            "matched_sites": len(matched),
            "limit_truncated": len(matched) > limit,
        }
    )
    return {
        "sites": matched[:limit],
        "diagnostics": diagnostics,
        "cric_source": directory["cric_source"],
        "override_source": directory["override_source"],
        "cache": cache_info,
    }


def hosts_for_site_id(site_id: str) -> List[str]:
    """Exact hostnames that CRIC or reviewed overrides assign to ``site_id``."""
    cric = load_cric_bundle()
    overrides = load_override_bundle()
    hosts = {host for host, rcsite in (cric.get("hosts") or {}).items() if rcsite == site_id}
    hosts.update(host for host, entry in (overrides.get("hosts") or {}).items() if entry["site_id"] == site_id)
    return sorted(hosts)


def override_ips_for_site_id(site_id: str) -> List[str]:
    overrides = load_override_bundle()
    return sorted(ip for ip, entry in (overrides.get("ips") or {}).items() if entry["site_id"] == site_id)


def site_candidate_filter(direction: str, site_id: str) -> Dict[str, Any]:
    """Elasticsearch prefilter matching every endpoint that *could* normalize
    to ``site_id`` under any identity source (CRIC host, override, raw
    rcsite/netsite/site, host fallback, IP fallback). It is a superset: the
    resolver re-normalizes candidates and keeps exact matches only."""
    prefix = "src" if direction == "source" else "dest"
    ip_field = prefix
    should: List[Dict[str, Any]] = [
        {"term": {f"{prefix}_rcsite": site_id}},
        {"term": {f"{prefix}_netsite": site_id}},
        {"term": {f"{prefix}_site": site_id}},
        # Host fallback identities use the lowercased hostname as site_id.
        {"term": {f"{prefix}_host": {"value": site_id, "case_insensitive": True}}},
    ]
    for host in hosts_for_site_id(site_id):
        should.append({"term": {f"{prefix}_host": {"value": host, "case_insensitive": True}}})

    ip_values: List[str] = []
    if canonical_ip(site_id) is not None:
        ip_values.extend(ip_spellings(site_id))
    for ip in override_ips_for_site_id(site_id):
        ip_values.extend(ip_spellings(ip))
    if ip_values:
        should.append({"terms": {ip_field: sorted(set(ip_values))}})

    return {"bool": {"should": should, "minimum_should_match": 1}}
