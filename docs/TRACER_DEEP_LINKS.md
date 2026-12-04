# Linking into TRACER (deep-link contract)

This is the stable URL contract for tools that open TRACER on a corridor and
time window, primarily ps-triage / `sand-ci/triage_dashboard`. TRACER records
the same parameters in its own address bar, so any loaded investigation can be
shared the same way.

```text
https://tracer.aglt2.org/?src_netsite=AGLT2_UM&dest_netsite=BNL-ATLAS-LHCOPNE&start=2026-12-01T06:00:00Z&end=2026-12-01T18:00:00Z&view=router
```

Production is `https://tracer.aglt2.org/`; the river-dev deployment is
`https://tracer.atlas-ml.org/`. A link loads immediately when it selects at
least one side (a site, netsite or IP); otherwise it only pre-fills the form.

## Parameters

| Parameter | Meaning |
| --- | --- |
| `src_netsite`, `dest_netsite` | Producer's raw network-site label (`src_netsite`/`dest_netsite` in `ps_trace`), matched case-insensitively. **Use these from ps-triage**: they are how triage names corridors. |
| `src_site`, `dest_site` | TRACER's normalized `site_id`, as shown in TRACER's site picker: the CRIC resource centre where CRIC knows the host (e.g. `AGLT2`), otherwise a reviewed override or a labelled fallback. |
| `start`, `end` | Window. ISO 8601 UTC (`2026-12-01T06:00:00Z`) or `now` / `now-<n>[smhd]` (`now-24h`). Defaults: `start=now-1h`, `end=now`. |
| `before_start`, `before_end`, `after_start`, `after_end` | Optional. All four, with both sides set, open the before/after comparison and run it once the corridor loads. Same time formats. |
| `view` | `router` (router-level topology, recommended for route questions) or `asn` (the default when omitted). Links from ps-triage should always pass `view=router`. |
| `family` | Optional `ipv4` or `ipv6` (default: both). ps-triage's routing detector is IPv6-only, so pass `family=ipv6` to match it. |
| `coverage` | Optional: `90`, `95`, `99` or `100`. Omit it for Auto, which shows every observed link (100%) when a site, netsite or IP is selected, and 90% for the unscoped overview. |
| `gaps` | Optional `gaps=1`: also draw TTL-gap relationships (router view only). |
| `src`, `dest` | Optional exact endpoint IPs (advanced), used only on a side with no site or netsite. |

Each side takes one selector. If a link gives several, `*_site` wins over
`*_netsite`, which wins over the exact IP.

## Netsite semantics

A netsite is narrower than the normalized site that contains it: AGLT2 has the
netsites `AGLT2_UM` and `AGLT2_MSU`, GRIF has four. TRACER resolves a netsite to
exactly the endpoints that report it in the window (never the whole parent
site), so the corridor TRACER shows is the corridor triage measured. The page
shows the netsite with its parent site(s) and offers **Use whole site** to widen.

- Matching is case-insensitive, like triage's site filters.
- Producers occasionally reuse one netsite across two sites (seen:
  `RO-NIPNE-LHCONE_1`); TRACER then includes all its endpoints and names no
  single parent.
- A netsite with no measured endpoint in the window opens an explained empty
  corridor ("No measured traceroute in this window has netsite X as its
  source").

## Time windows and retention

TRACER's site, route and trace evidence comes from an observation stream with
a bounded retention: **10 days** since 2026-12-01 (it was 48 hours), read from
Elasticsearch at runtime. Ten days cover a triage finding's 7-day baseline plus
its 48-hour analysis window. The page flags windows that reach back further than
the evidence.

The API reports it as follows: `/sites`, `/corridors` and `/corridor/summary`
return a full `retention` object (`retention_label`, `retention_horizon`,
`evidence_from`, `exceeds_retention`, `message`); `/corridor/compare` returns
one per period (`retention.before`, `retention.after`); site-scoped `/topology`
returns it as `site_resolution.retention`; `/routes`, `/traces`, `/endpoints`
and the ASN topology report only the compact `source.retention` (e.g. `240h`).

While the 10-day retention is still filling, evidence starts at `evidence_from`
(the oldest observation, 2026-11-29T17:20Z) rather than ten days back, so older
windows are flagged until about 2026-12-09.

Recommended recipe for a triage finding:

1. `start` / `end`: the finding's analysis window, clamped to an hour inside
   the retention, so a link is not flagged moments after it is made.
2. If the finding has a change time, optionally add a comparison split at it:
   `before_start = start`, `before_end = after_start = change time`,
   `after_end = end`. Without a change time, link the corridor only.
3. `src_netsite` / `dest_netsite` from the finding's corridor (`SRC -> DEST`).

```python
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

TRACER_URL = "https://tracer.aglt2.org/"
USABLE = timedelta(days=10) - timedelta(hours=1)  # inside the retention


def tracer_link(src_netsite, dest_netsite, start, end, change=None, ipv6_only=True):
    """start/end/change: timezone-aware datetimes from the finding."""
    def iso(t):
        return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    start = max(start, datetime.now(timezone.utc) - USABLE)
    params = {"src_netsite": src_netsite, "dest_netsite": dest_netsite,
              "start": iso(start), "end": iso(end), "view": "router"}
    if ipv6_only:
        params["family"] = "ipv6"
    if change is not None and start < change < end:
        params.update(before_start=iso(start), before_end=iso(change),
                      after_start=iso(change), after_end=iso(end))
    return f"{TRACER_URL}?{urlencode(params)}"
```

## API equivalents

Every parameter above maps to the API (`/api/v2/corridor/summary`,
`/corridor/compare`, `/topology` (`view=router`), `/topology/asn` (`view=asn`),
`/routes`, `/traces`, `/corridors`); `family` becomes `ipv6=true|false` and
`gaps=1` becomes `include_gaps=true`. See `backend-v2/README.md`. The browser
never needs the resolved IP lists.

Other URL parameters the page reads (`validation_edge_rank`, `renderer_lab`)
are internal test hooks, not part of this contract.
