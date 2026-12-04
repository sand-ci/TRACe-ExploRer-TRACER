# TRACER v2 Site-to-Site Investigation

Status: primary product workflow, implemented and deployed (#156-#178). Open:
automatic stable route-period detection, and the ps-triage side of the links
(see "Implementation status"). Last reviewed 2026-12-04.

## Implementation status

| Capability | State |
| --- | --- |
| Endpoint metadata retained in edge observations | done (#156) |
| Endpoint profile discovery (`/endpoints`) | done (#157, #159) |
| CRIC-backed normalized site directory (`/sites`) | done (#160); recent-window cached directory |
| Reviewed site overrides with `identity_source=override` | done (#177): five AGLT2 perfSONAR hosts; FNAL identity still to be verified |
| CRIC snapshot with provenance (`python -m tracer_api.cric_snapshot`) | done (#176) |
| Shared site -> endpoint-IP resolver | done |
| Host / IP fallback sites selectable | done |
| Ordered corridor discovery (`/corridors`) | done; merged-by-IP identity shared with `/sites` |
| Site-filtered topology / ASN topology / routes / traces | done (`src_site` / `dest_site`, or `src_netsite` / `dest_netsite`) |
| Distinct-trace route ranking | done (`/routes?sort=observations`, corridor summary) |
| Corridor summary: host pairs, ranked variants, AS-path groups, timeline, recent traces | done (`/corridor/summary`; the timeline is fixed buckets with route and AS-path counts) |
| Automatic stable route-period / change-point detection | **open**: the comparison split is chosen by the user (timeline click or presets) or supplied by a ps-triage link |
| Auto topology coverage (100% when scoped, 90% overview) | done (#178) |
| Before/after period comparison | API done (`/corridor/compare`: common host pairs, router/relationship/gap/ASN/AS-transition shares with hysteresis, AS-path vs router-only verdict, raw evidence) and frontend done (Compare periods: presets, timeline split, verdict, change tables, diff graph, raw evidence, `before_*`/`after_*` deep links) |
| Frontend site pickers, measured-destination narrowing, corridor panel (AS paths, timeline, ranked variants, recent and raw traces), provenance labels, deep links | done (frontend corridor workflow) |
| triage_dashboard deep links | TRACER side done: netsite selectors (`src_netsite`/`dest_netsite`, exact scope, case-insensitive) on every site-aware endpoint and in the UI; contract in `docs/TRACER_DEEP_LINKS.md`. triage_dashboard side: "Open in TRACER" links implemented in `sand-ci/triage_dashboard#1` (finding cards and corridor pages, before/after from a detected route move), awaiting review and deployment |

Live observations from the first API validation (2026-12-01, 24 h windows):

- canonical route variants fragment heavily under ECMP (e.g. CERN-PROD ->
  BNL-ATLAS: ~217 variants on one AS path, top variant ~1% of traces), so the
  UI should lead with AS-path groups and treat router-level variants as
  drill-down detail;
- several corridors report `destination_reached` 0% because traces end inside
  the path (for example at private LHCOPN hops), consistent with raw traces;
- some sites (e.g. BNL-ATLAS) never source traceroutes, so reverse corridors
  have no evidence;
- ~1/3 of directory sites were host-name fallbacks; after the CRIC refresh
  (#176) and AGLT2 overrides (#177) it is 32 of about 105 (2026-12-04), none
  registered in CRIC.

## Motivation

Before this workflow, TRACER v2 had a capable topology engine, route/trace
drill-down and production deployment, but its user-facing endpoint model was
IP-centric. Most real perfSONAR troubleshooting starts with questions such as:

- What happened between Site A and Site B?
- Did the route between those sites change when throughput/loss/latency degraded?
- Are multiple perfSONAR host pairs between the same sites using different paths?
- Did a site begin entering or leaving through a different network?
- Which routers/ASNs were gained or lost when the path changed?
- Is an apparent route change only router-level churn inside the same AS path?
- Which site pairs started changing during the same incident window?

The primary interactive object should therefore be a **site corridor**, not a bare
source/destination IP pair.

## Reuse from sand-ci/triage_dashboard

The private `sand-ci/triage_dashboard` project already implements several useful
concepts that TRACER should align with rather than reinvent:

### Site identity

`dash_app/site_names.py` maps perfSONAR hosts to CRIC resource centres and then
to institution/country display names. The mapping is bundled/cached and is not
fetched synchronously during a web request.

TRACER should reuse the same model:

```text
perfSONAR host/FQDN
    -> mesh/network site identifier
    -> CRIC resource centre
    -> institution / description / country
```

An endpoint should therefore expose both stable machine identifiers and
human-oriented labels.

### Corridor

`triage_dashboard` treats an ordered site pair as a corridor:

```text
source site -> destination site
```

Host pairs remain visible underneath the corridor. TRACER should use the same
hierarchy:

```text
site corridor
  -> host pair(s)
    -> route variant(s)
      -> individual traceroutes
```

### Site discovery

`incident_analysis_utils/site_discovery.py` discovers measured site pairs from
the traceroute dataset, supports source/destination matching, handles historical
`src_site`/`dest_site` vs newer `src_netsite`/`dest_netsite` fields, and
keeps pair counts.

TRACER should expose a bounded endpoint/site discovery API instead of requiring
users to know IP addresses in advance.

### Route-change semantics

`incident_analysis_utils/host_paths.py` distinguishes:

- different AS/network paths;
- the same AS path through different routers.

That distinction is operationally important and should be retained in TRACER.

`incident_analysis_utils/path_periods.py` constructs a before/after path graph
where nodes and links carry the share of traceroutes in each period. It reports
what is shared, gained, or lost and keeps per-period RTT-to-hop summaries.

TRACER's route-change view should adopt those semantics while preserving the
TRACER v2 gap/incomplete-trace invariants.

### Time-aligned investigation

The triage dashboard aligns routing changes with throughput, delay, and loss.
TRACER does not need to duplicate all perfSONAR performance analytics, but its
site-pair timeline and APIs should be designed so external triage/performance
signals can select the same corridor and time range.

## Proposed endpoint metadata model

TRACER should introduce a normalized endpoint/site representation such as:

```json
{
  "site_id": "AGLT2",
  "site_name": "University of Michigan, United States",
  "rcsite": "AGLT2",
  "host": "perfsonar.example.edu",
  "ip": "192.0.2.10",
  "address_family": "ipv4"
}
```

Fields should be populated from authoritative source data where available and
enriched from the same CRIC host/resource-centre data model used by
`triage_dashboard`.

Do not infer a site solely from reverse DNS.

## Derived-data requirements

The current v2 edge-observation model preserves `src` and `dest`, but site
investigation needs the endpoint metadata retained through the derived pipeline.

Add, where present in the raw traceroute document:

```text
src_host
dest_host
src_site
dest_site
src_netsite
dest_netsite
src_rcsite
dest_rcsite
```

Not every historical record will have every field. The API should normalize the
best available site identity without fabricating missing metadata.

The rollup layer remains topology-oriented. Site/corridor filtering and the
corridor summary (`/corridor/summary`) are served from the edge observations;
no separate summary index has been needed.

## API milestones

### 1. Site/endpoint discovery

Add a bounded endpoint such as:

```text
GET /api/v2/sites?start=...&end=...&q=...
```

Return:

- site ID / mesh name;
- human display name;
- CRIC/resource-centre name;
- known hosts;
- known IP addresses;
- source observation count;
- destination observation count;
- address-family availability.

Search should match site IDs, institution names, hostnames, and IP addresses.

### 2. Corridor discovery

Add:

```text
GET /api/v2/corridors?start=...&end=...&src_site=...&dest_site=...
```

Return ordered site pairs with:

- trace/observation volume;
- host-pair count;
- route-variant count where practical;
- first/last seen;
- IPv4/IPv6 availability.

### 3. Site-filtered topology/routes/traces

Extend existing v2 filters so site IDs and hostnames can be used instead of only
literal `src`/`dest` IPs.

The UI should show the resolved endpoint identity clearly while preserving the
actual host/IP used by each trace.

### 4. Route-change timeline

For one corridor over a requested interval, return time-bucketed route state:

- dominant canonical route and share;
- dominant AS path and share;
- number of route variants;
- destination-reached fraction;
- gap/incomplete-trace fraction;
- first/last occurrence of each stable route period.

Implemented: fixed time buckets with per-bucket counts for the top routes and AS
paths, plus destination-reached counts. Not yet implemented: the explicit
gap/incomplete fraction per bucket and stable route periods (change-point
detection).

This should support a visualization where a user immediately sees when the path
changed.

### 5. Before/after comparison

Given two periods, return a bounded comparison:

- routers present in both / only before / only after;
- ASNs present in both / only before / only after;
- observed relationships shared/gained/lost;
- per-period traversal share;
- median source-to-hop RTT per period where available;
- dominant host pairs;
- whether the AS path changed or only router-level detail changed.

The existing TRACER visual grammar can render:

- shared path: quiet neutral;
- gained path: green;
- lost path: red;
- selected route: cyan;
- gaps: always dashed blue-gray.

## Primary UI workflow

The landing workflow should become:

1. **Choose source site**
   - type site name, institution, host, or IP;
   - autocomplete with site metadata.

2. **Choose destination site**
   - same identity/search model;
   - show only measured destinations when appropriate.

3. **Choose time range**
   - recent presets plus arbitrary range.

4. **Show corridor summary first**
   - site names prominently;
   - underlying host pairs/IPs secondarily;
   - route variant count;
   - dominant path;
   - route-change markers over time.

5. **Explore a change**
   - click a change point or select before/after periods;
   - render gained/lost/shared route topology;
   - show AS-path change separately from router-only change.

6. **Drill down**
   - corridor -> host pair -> route variant -> raw traceroute.

Raw IP topology remains available, but it becomes the evidence layer rather than
the starting abstraction.

## Integration with triage_dashboard / ps-triage

TRACER should not duplicate the performance-anomaly detector.

Instead, define stable URL/API parameters so triage can deep-link into TRACER:

```text
src_site | src_netsite
dest_site | dest_netsite
start
end
before_start
before_end
after_start
after_end
```

ps-triage names corridors by raw netsite, so its links use `src_netsite` /
`dest_netsite`. The implemented contract, including retention limits, is in
`docs/TRACER_DEEP_LINKS.md`. (Host pairs remain reachable through the exact
endpoint `src` / `dest` parameters.)

A triage finding such as "Site A -> Site B rerouted at 14:30 UTC" should be able
to open TRACER directly on that corridor and comparison window.

Likewise, TRACER may later link back to the triage dashboard's performance
timeline for the same corridor.

## Delivery order

Phases 1, 2 and 4 (TRACER side) are done; Phase 3 is done except stable
route-period detection.

### Phase 1: identity and discovery (done)

- retain host/site metadata in edge observations;
- add CRIC-backed site-name enrichment;
- add site/endpoint discovery API;
- add site-aware source/destination selectors;
- show FQDN/site labels throughout route/trace context.

### Phase 2: corridor workflow (done)

- add corridor discovery API;
- make site pair the primary investigation object;
- show host pairs beneath the corridor;
- add site-filtered topology/routes/traces.

### Phase 3: route change analysis (done except stable periods)

- add route-state timeline;
- detect stable route periods; **(open)**
- compare before vs after;
- distinguish AS-path change from router-only change;
- render gained/lost/shared topology.

### Phase 4: cross-tool integration (TRACER side done)

- support deep links from `triage_dashboard`; (TRACER contract done; links in `triage_dashboard#1`, not yet merged)
- optionally consume triage-selected windows/incident metadata;
- preserve TRACER as the authoritative interactive path-evidence viewer.

## Acceptance scenarios

The next frontend/API work should be judged against concrete operator workflows,
not only renderer semantics:

1. "Show me routing from AGLT2 to BNL for the last 24 hours."
2. "Which perfSONAR host pairs were measured between these sites?"
3. "The transfer problem started at 14:30; what route changed around then?"
4. "Did the AS path change, or only routers inside the same networks?"
5. "Which routers/links disappeared and which appeared?"
6. "Show the raw traceroutes supporting the before and after paths."
7. "Open this exact corridor/time range from a ps-triage finding."

Scenarios 1-7 are covered by mocked-API Playwright specs
(`frontend-v2/tests/corridor.spec.ts`, `compare.spec.ts`, `netsite.spec.ts`,
`coverage.spec.ts`) and by the live read-only validator
`python -m tracer_api.corridor_validation` (with `--compare-split`). There is no
live browser end-to-end test; the ps-triage round trip (scenario 7 from the
triage side) awaits `triage_dashboard#1`.
