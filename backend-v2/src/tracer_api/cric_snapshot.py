"""Build the bundled CRIC perfSONAR snapshot (``data/cric_sites.json``).

The snapshot is a reduced copy of CRIC's two public queries, the same reduction
ps-triage uses (``dash_app/site_names.py`` in sand-ci/triage_dashboard):

    perfSONAR host (lower case) -> resource centre        (services of type PerfSonar)
    resource centre -> institute, description, country    (only centres with a perfSONAR host)

Nothing is fetched at request time; refresh the file and commit it::

    python -m tracer_api.cric_snapshot --fetch --cacert CERN-Root-2.pem   # download, then write
    python -m tracer_api.cric_snapshot --services s.json --rcsite r.json  # from saved queries
    python -m tracer_api.cric_snapshot --fetch --cacert ... --diff        # report drift only

CRIC's certificate chains to "CERN Root Certification Authority 2", which is not
in most system trust stores. Pass it with ``--cacert`` (published at
https://cafiles.cern.ch/); verification is never disabled.

CRIC is the only automatic identity source. Hosts CRIC does not register are
never mapped by domain or reverse DNS here: they need a reviewed entry in
``data/site_overrides.json``.
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

QUERIES = {
    "rcsite": "https://wlcg-cric.cern.ch/api/core/rcsite/query/?json",
    "services": "https://wlcg-cric.cern.ch/api/core/service/query/?json",
}
SITE_FIELDS = ("institute", "description", "country")
BUNDLE = Path(__file__).resolve().parent / "data" / "cric_sites.json"


def reduce_cric(services: Dict[str, Any], rcsites: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]]]:
    """perfSONAR host (lower case) -> resource centre, and the name fields of those centres."""
    hosts: Dict[str, str] = {}
    for service in services.values():
        if not isinstance(service, dict) or service.get("type") != "PerfSonar" or not service.get("rcsite"):
            continue
        host = str(service.get("endpoint") or "").split(":")[0].strip().lower()
        if host:
            hosts[host] = str(service["rcsite"])
    used = set(hosts.values())
    sites = {
        name: {field: record.get(field) for field in SITE_FIELDS}
        for name, record in rcsites.items()
        if isinstance(record, dict) and name in used
    }
    return dict(sorted(hosts.items())), dict(sorted(sites.items()))


def build_snapshot(services: Dict[str, Any], rcsites: Dict[str, Any], *, generated_at: datetime) -> Dict[str, Any]:
    hosts, sites = reduce_cric(services, rcsites)
    perfsonar = sum(1 for s in services.values() if isinstance(s, dict) and s.get("type") == "PerfSonar")
    return {
        "source": {
            **QUERIES,
            "generated_at": generated_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "perfsonar_services": perfsonar,
            "hosts": len(hosts),
            "sites": len(sites),
        },
        "hosts": hosts,
        "sites": sites,
    }


def render(snapshot: Dict[str, Any]) -> str:
    """The committed layout: one entry per line, keys in order, stable diffs."""
    return json.dumps(snapshot, indent=0, ensure_ascii=False) + "\n"


def snapshot_diff(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """Hosts added, removed or moved to another centre, and centres whose name fields changed."""
    oh, nh = old.get("hosts") or {}, new.get("hosts") or {}
    os_, ns = old.get("sites") or {}, new.get("sites") or {}
    return {
        "hosts_added": {h: nh[h] for h in sorted(nh.keys() - oh.keys())},
        "hosts_removed": {h: oh[h] for h in sorted(oh.keys() - nh.keys())},
        "hosts_moved": {h: [oh[h], nh[h]] for h in sorted(oh.keys() & nh.keys()) if oh[h] != nh[h]},
        "sites_added": sorted(ns.keys() - os_.keys()),
        "sites_removed": sorted(os_.keys() - ns.keys()),
        "sites_changed": sorted(k for k in os_.keys() & ns.keys() if os_[k] != ns[k]),
    }


def fetch(url: str, cacert: Optional[str], timeout: float = 300.0) -> Dict[str, Any]:
    context = ssl.create_default_context(cafile=cacert) if cacert else ssl.create_default_context()
    with urllib.request.urlopen(url, context=context, timeout=timeout) as response:  # noqa: S310 - fixed https URLs
        return json.load(response)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fetch", action="store_true", help="download CRIC's two queries")
    source.add_argument("--services", type=Path, help="saved CRIC service query (JSON)")
    parser.add_argument("--rcsite", type=Path, help="saved CRIC rcsite query (JSON), with --services")
    parser.add_argument("--cacert", help="CA file for CRIC's chain (CERN Root Certification Authority 2)")
    parser.add_argument("--output", type=Path, default=BUNDLE, help=f"snapshot to write (default {BUNDLE})")
    parser.add_argument("--diff", action="store_true", help="only report the drift from --output; write nothing")
    args = parser.parse_args(argv)

    if args.fetch:
        services, rcsites = fetch(QUERIES["services"], args.cacert), fetch(QUERIES["rcsite"], args.cacert)
    else:
        if args.rcsite is None:
            parser.error("--services needs --rcsite")
        services = json.loads(args.services.read_text(encoding="utf-8"))
        rcsites = json.loads(args.rcsite.read_text(encoding="utf-8"))
    if not isinstance(services, dict) or not isinstance(rcsites, dict) or not services or not rcsites:
        print("CRIC returned no data; snapshot unchanged", file=sys.stderr)
        return 2

    snapshot = build_snapshot(services, rcsites, generated_at=datetime.now(timezone.utc))
    try:
        current = json.loads(args.output.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = {}
    drift = snapshot_diff(current, snapshot)
    print(json.dumps({"counts": {k: snapshot["source"][k] for k in ("perfsonar_services", "hosts", "sites")},
                      "drift": drift}, indent=1))
    if not args.diff:
        args.output.write_text(render(snapshot), encoding="utf-8")
        print(f"wrote {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
