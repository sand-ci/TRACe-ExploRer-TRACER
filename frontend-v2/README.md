# TRACER frontend v2

React/TypeScript frontend for the TRACER v2 topology API, including the first Sigma.js + Graphology WebGL topology renderer.

The first renderer implementation follows the project recommendation in `docs/branding/TRACER_V2_RENDERER_RECOMMENDATION.md`: Sigma.js v4 + Graphology with a ForceAtlas2 Web Worker.

## Requirements

Vite 8 requires Node.js 20.19+ or 22.12+.

## Install

```bash
cd frontend-v2
npm ci
```

`package-lock.json` is tracked, so `npm ci` installs exactly the versions CI,
the Docker image and production build with. Use `npm install <package>` only to
change dependencies, and commit the updated lockfile with `package.json`.

## Run locally

Start the FastAPI backend on port 8000, then:

```bash
npm run dev
```

The Vite development server proxies `/api` to:

```text
http://127.0.0.1:8000
```

To use a different API origin:

```bash
VITE_API_BASE_URL=https://example.org npm run dev
```

## Build

```bash
npm run build
```

## Current shell

The initial shell provides:

- start/end time inputs using Elasticsearch-compatible date math or ISO timestamps;
- 15m / 1h / 6h / 24h quick-range controls for common investigations;
- coverage choices of Auto (the default), 90%, 95%, 99%, and 100%. Coverage keeps the
  busiest links until they carry that share of observations. Auto uses 90% for the
  unscoped overview (the last 10% of observations add roughly two thirds of the links)
  and 100% once a site, netsite or IP is selected, where the graph is small and rare
  links such as a minority route are often the point;
- combined, IPv4-only, and IPv6-only views;
- typed `/api/v2/topology` requests;
- loading and error states;
- a compact analysis-oriented application header with bounded JSON export, an in-app topology-semantics help drawer, and a production system-health badge backed by `/api/v2/health`;
- a persistent left query/exploration rail with time, coverage, topology-level, address-family, gap, and path-context controls;
- responsive filter and context drawers below 1100px so the topology canvas remains the primary surface;
- a compact canvas status strip for coverage, resolution, graph size, observations, and semantics;
- Sigma.js WebGL topology rendering;
- Graphology graph construction from the typed API response;
- deterministic initial positions followed by a ForceAtlas2 Web Worker layout, with persistent-node coordinates reused across nearby topology updates;
- node hover and selection with neighborhood dimming;
- logarithmically clamped edge widths;
- native dashed rendering for gap relationships;
- an off-by-default gap overlay that requests `include_gaps=true` only when enabled;
- a persistent context inspector for overview, node, relationship, route, and trace selection states, including ranked one-hop connectivity for focused nodes and route-summary metadata for selected routes;
- edge selection that opens a bounded, collapsible route/trace evidence drawer directly below the topology graph, with ranked route variants, relative observation bars, and one optional muted alternate-route comparison overlay;
- cursor-paginated route and trace lists;
- authoritative raw trace detail with ordered TTL replies, explicit no-reply rows for missing TTLs, ASN values, source-to-hop RTTs, and explicit gap/anomalous relationships.

ASN overview/grouping, holder-name enrichment, and selected-route/trace overlay rendering are implemented. Future work may add richer site-aware grouping and navigation.

## Visual identity

The frontend shell uses the TRACER v2 identity defined in [`docs/branding/`](../docs/branding/):

- the routed-T app mark is served from `public/tracer-v2-app-icon.svg`;
- `src/brand.css` mirrors the canonical project brand tokens for runtime styling;
- solid links represent observed consecutive-hop adjacency;
- dashed links represent gap relationships across missing traceroute responses;
- cyan is used for active route/source emphasis and orange for destinations.

This branding layer does not choose or constrain the eventual topology-rendering library.


## Renderer validation

The renderer should be evaluated against the acceptance package in [`docs/branding/TRACER_V2_RENDERER_ACCEPTANCE.md`](../docs/branding/TRACER_V2_RENDERER_ACCEPTANCE.md).

Measured one-hour production reference sizes:

- 90% overview: 1,831 edges / 1,113 nodes
- 100% graph: 5,981 edges / 1,680 nodes
- engineering stress target: at least ~12K edges / ~3.4K nodes

The gap overlay intentionally changes the API source from the one-minute rollup to edge observations because the rollup does not contain gap identity. It remains disabled by default.


## Renderer validation lab

A browser-only validation harness is available without a live API:

```text
http://localhost:5173/?renderer_lab=semantic
http://localhost:5173/?renderer_lab=overview
http://localhost:5173/?renderer_lab=full
http://localhost:5173/?renderer_lab=stress
```

Profiles:

- `semantic` — 10 nodes / 12 edges with observed, gap, anomalous, source, and destination states
- `overview` — 1,113 nodes / 1,831 edges, matching the measured 90% one-hour envelope
- `full` — 1,680 nodes / 5,981 edges, matching the measured 100% one-hour envelope
- `stress` — 3,400 nodes / 12,000 edges, the engineering-margin target

The lab records browser identity, logical CPU count, exposed device memory, graph-construction time, Sigma initialization time, and the configured worker-layout run duration. It is intended to support the evidence checklist in `docs/branding/TRACER_V2_RENDERER_ACCEPTANCE.md`; it does not claim synthetic results are equivalent to production topology performance.


## Automated renderer smoke tests

The renderer validation lab is also exercised in headless Chromium with Playwright:

```bash
npm run test:renderer
```

The smoke suite loads all four validation profiles, verifies that Sigma creates rendering canvases, waits for the renderer telemetry panel, checks the semantic fixture is using the gap-capable observation view, fails on uncaught page errors, and captures full-page screenshots.

GitHub Actions runs the browser smoke job after the normal frontend build and uploads the `frontend-v2/test-results` directory as a short-lived artifact. These headless results are correctness evidence, not a substitute for manual performance validation on representative desktop hardware.


## Live renderer benchmark

Run the renderer against a live TRACER v2 frontend/API with:

```bash
TRACER_BENCHMARK_URL=https://your-tracer-v2-frontend.example/ \
TRACER_BENCHMARK_START=2026-11-29T19:00:00Z \
TRACER_BENCHMARK_END=2026-11-29T20:00:00Z \
TRACER_BENCHMARK_REPETITIONS=3 \
npm run benchmark:renderer-live
```

The benchmark alternates 90% and 100% one-hour topology queries and records API-response wall time, click-to-renderer-ready time, Graphology graph-build time, Sigma initialization time, ForceAtlas2 worker-layout duration, node/edge counts, browser context, WebGL renderer identity, Chromium JS heap usage when available, screenshots, and console errors.

Output is written under `benchmark-results/` as JSON, Markdown, screenshots, and Playwright traces on failure.

Use fixed absolute timestamps for reproducible evidence. The benchmark intentionally does not impose a pass/fail performance threshold; representative measurements should be collected before establishing a renderer SLO.


## Route and trace drill-down

Click a rendered topology edge to open the evidence drawer directly below the graph. The drawer can be collapsed without clearing the selected relationship or route/trace overlay state.

The frontend follows the v2 API contract in three bounded stages:

```text
selected topology edge
    -> GET /api/v2/routes
selected canonical route
    -> GET /api/v2/traces
selected trace
    -> GET /api/v2/traces/{trace_id}
```

Route requests use the current topology window plus the selected edge's `source`, `target`, and adjacency semantics, and request `sort=observations`: the API ranks routes by distinct-trace count across the whole bounded result, so `#1` is genuinely the most-observed route. If the API reports `ranking.complete=false` (scan limit reached), the drawer says the ranking is incomplete. After selecting a primary route, one alternate route can be compared using its representative trace; comparison-only segments use muted blue while the primary selected route remains cyan. Selecting an authoritative raw trace clears the comparison overlay. The top 25 ranked routes are shown; trace pages request 50 summaries at a time using the API's opaque continuation cursor.

The raw-trace inspector preserves TRACER semantics:

- `observed` means consecutive TTL replies;
- `gap` means one or more missing TTL replies and is displayed explicitly, including one `No reply` row for each missing TTL;
- `anomalous` means a non-positive TTL delta and is never presented as physical adjacency;
- RTT values are labeled **Source RTT** because traceroute RTT is source-to-hop, not per-link latency;
- incomplete traces show an explicit warning and do not invent a final hop-to-destination relationship.

Loading a new topology clears any existing edge/route/trace selection so drill-down state cannot silently carry across time-window or coverage changes.

For production validation, use a recent fixed window inside the observation retention period, click a high-traffic edge, confirm route and trace cursor continuation, then select a trace and compare its raw detail against the API response.


## Drill-down browser validation

A mocked browser acceptance harness is available without a live API:

```text
http://localhost:5173/?drilldown_lab=1
```

Run its focused Playwright smoke test with:

```bash
npm run test:drilldown
```

The normal `npm run test:renderer` command runs the full Playwright test directory, so GitHub Actions also exercises this drill-down scenario on every frontend change.

The mocked scenario validates desktop drill-down behavior plus narrow-workspace filter/context disclosure behavior.

It validates:

- selected-edge route loading;
- route cursor continuation;
- canonical-route trace loading;
- trace cursor continuation;
- authoritative raw trace detail;
- explicit gap/missing-hop display;
- source-to-hop RTT labeling;
- incomplete-trace warning with no inferred destination relationship;
- absence of uncaught browser page errors.

This is correctness evidence only. Production validation against the managed TRACER API remains required for real query/data behavior.


## Same-origin production validation

The managed FastAPI service can optionally serve a built `frontend-v2/dist` directory when `TRACER_FRONTEND_DIST` is configured in `/etc/tracer/api.env`.

This provides a temporary deployment-validation path with the frontend and `/api/v2/*` on the same origin. The canonical public service URL is `https://tracer.aglt2.org/`; `capsrv3.aglt2.org` remains the runtime host identity. The API remains bound to localhost; use an SSH local port forward to validate it from a browser rather than exposing port 8000 publicly.

See `deploy/systemd/README.md` for the build, enablement, restart, and browser-validation procedure.


## Live browser drill-down validation

After the built frontend is enabled through the same-origin FastAPI mount, validate the real browser flow with Playwright.

From a workstation, create an SSH tunnel to the managed localhost-only service:

```bash
ssh -L 8000:127.0.0.1:8000 capsrv3.aglt2.org
```

Then, in a local checkout with Chromium installed for Playwright:

```bash
cd frontend-v2

TRACER_BENCHMARK_URL=http://127.0.0.1:8000/ \
TRACER_BENCHMARK_START=now-1h \
TRACER_BENCHMARK_END=now \
TRACER_BENCHMARK_OUTPUT=benchmark-results \
npm run validate:drilldown-live
```

For reproducible production evidence, use fixed absolute timestamps inside the current observation-retention window.

The live test loads the real application with:

```text
?validation_edge_rank=1
```

That query parameter is an explicit validation hook. After the requested topology loads, it opens the returned topology edge with the highest observation count. Normal application behavior is unchanged when the parameter is absent.

The test then drives the real UI through:

```text
topology render
  -> selected edge drill-down
  -> first returned route
  -> first returned trace
  -> authoritative raw trace detail
```

It verifies:

- topology API success;
- Sigma renderer reaches ready state;
- route API success;
- at least one route is rendered;
- trace-list API success;
- at least one trace is rendered;
- raw trace-detail API success;
- authoritative raw-source indicator is visible;
- source-to-hop RTT is displayed;
- at least one raw hop reply is rendered;
- no uncaught page errors;
- no browser console errors.

Evidence is written under `benchmark-results/`:

```text
live-drilldown-validation.json
live-drilldown-validation.md
screenshots/live-drilldown-validation.png
```

This is live browser correctness evidence. Use `npm run benchmark:renderer-live` separately for repeated renderer timing, memory, and WebGL evidence.


## Live ASN browser validation

After deploying the merged ASN overview frontend and backend, validate the real browser flow:

```bash
TRACER_BENCHMARK_URL=http://127.0.0.1:8000/ \
TRACER_BENCHMARK_START=now-1h \
TRACER_BENCHMARK_END=now \
TRACER_BENCHMARK_OUTPUT=benchmark-results \
npm run validate:asn-live
```

The test switches the real application to **ASN overview**, loads the requested topology window, auto-selects the highest-observation returned inter-AS transition through the explicit validation hook, and drives:

```text
ASN topology
  -> selected observed AS transition
  -> canonical route
  -> trace
  -> authoritative raw detail
```

It verifies that the route request uses `from_asn/to_asn` rather than router IP filters, the ASN graph renders, the same-origin `/api/v2/asn/labels` endpoint resolves at least one registered holder name, holder-name search works, enriched Sigma label state is present, route and trace lists populate, raw detail loads, and the browser reports no uncaught page or console errors.

Evidence is written to:

```text
benchmark-results/live-asn-drilldown-validation.json
benchmark-results/live-asn-drilldown-validation.md
benchmark-results/screenshots/live-asn-drilldown-validation.png
```

## Topology snapshot export

After a topology query is loaded, **Export JSON** downloads a bounded investigation snapshot containing:

- export format/version and timestamp;
- active query controls;
- current node/edge/route/trace selection identifiers;
- the returned topology API response.

The export intentionally does not embed raw trace-detail payloads. Raw traceroutes remain authoritative drill-down data rather than part of every topology snapshot.


## In-app help

The header **Help** action opens an accessible semantics drawer without leaving the topology workspace. It summarizes coverage behavior, observed-vs-gap relationships, route/trace investigation flow, RTT interpretation, incomplete-trace rules, ASN direction semantics, and the bounded JSON export model.

The drawer supports explicit close controls, Escape-to-close behavior, and conventional keyboard focus styling.


## Operational health

The header **System health** badge reads the authoritative production snapshot from
`/api/v2/health`. It refreshes on initial load, every five minutes, and on demand.

The badge always includes text plus a status shape; color is supplementary. Selecting
it opens the operations drawer with snapshot freshness and the ordered production
pipeline checks from `tracer-health-check`: worker timer, worker watermark,
one-minute transform, API status, and representative topology latency.

A stale or unavailable snapshot is shown as **Unknown**, never silently as healthy.
The frontend does not re-evaluate health thresholds; it presents the backend snapshot.


## Graph hover context

Pointer hover is intentionally transient and never replaces persistent selection.

- hovering a router/ASN reveals a compact evidence card and briefly emphasizes directly connected observed relationships;
- hovering a relationship shows endpoints, adjacency semantics, observation count, and router-view source-to-target RTT range when available;
- gap relationships keep their dashed semantics;
- selected node/edge/route/trace state always takes precedence over hover styling.

Essential values remain available through the textual context inspector after selection; hover is an acceleration aid, not the only access path.


## Site-to-site corridor workflow

The rail's **Site corridor** section is the primary entry point:

1. **Source site / Destination site** pickers search the recent site directory
   (`GET /api/v2/sites`, last 2 h, cached server-side) by site ID, institution,
   host, IP, netsite or country. Any site ID can also be typed: selected sites are
   resolved by the API against the chosen investigation window, so a site absent from
   the recent directory is still investigable.
2. After a source is chosen, the destination list is narrowed to destinations measured
   from it in the window (`GET /api/v2/corridors?src_site=...`), with trace and host-pair
   counts. "Only destinations measured from the source" can be turned off.
3. **Load corridor** requests `GET /api/v2/corridor/summary` and the site-filtered
   topology (`src_site`/`dest_site`) in parallel.

The corridor panel leads with **AS paths** (traces grouped by networks crossed;
"N router-level variants on this AS path" marks variation inside the same networks),
then a timeline of when each AS path was observed, then **router-level route variants**
ranked by distinct traces (labelled incomplete when the scan cap was hit). Selecting a
variant highlights its representative path on the topology and lists its recent traces;
selecting a trace loads the authoritative raw trace. Host pairs and how each site was
resolved (CRIC, reviewed override, producer metadata, or host/IP fallback) are available
in collapsible sections.

**Collapse summary** shrinks the panel to its header (sites, provenance, headline
metrics) so the topology stays in view. While collapsed, a strip names the route
variant and raw trace currently highlighted on the topology and offers **Clear
highlight**. The collapsed body keeps its AS-path filter and chart/table choice.

Identity provenance is always labelled. Host-name-only and IP-only sites are flagged as
fallbacks because they may be one endpoint of a larger institution. Empty results
explain themselves (for example a site that never sources traceroutes), and windows
starting before the observation evidence are flagged with the API's retention message
(the effective retention is read from Elasticsearch; the rail and Help show it).

Exact endpoint IPs remain available under **Advanced: endpoint IPs**. A site and an IP
cannot be combined on the same side.

### Netsite scope (ps-triage links)

ps-triage names corridors by the producers' raw netsite (for example `AGLT2_UM`),
which is narrower than TRACER's normalized site (`AGLT2`). A link with
`src_netsite` / `dest_netsite` loads exactly those endpoints: the corridor header
shows the netsite with a **Netsite** badge and "within" its parent site(s), the
active-path banner reads "AGLT2_UM (netsite of ...)", and every request (topology,
corridor summary, comparison, edge drill-down, measured destinations) carries the
netsite rather than the site. Under the site picker, a **Source/Destination netsite
scope** box offers **Use whole site AGLT2** (only when the netsite has a single parent
site) and **Clear netsite**; choosing a site in the picker also replaces the netsite.

### Before/after comparison

**Compare periods** in the corridor header answers "did the route change?" using
`GET /api/v2/corridor/compare`. It opens split at the midpoint of the loaded window;
presets offer "last 6 h vs previous 6 h" and "last 1 h vs previous 1 h", the four
period bounds can be edited, and while the comparison is open clicking a timeline
column (or pressing Enter/Space on it) splits the window at that column.

The panel shows:

- a **verdict**: AS-path change, router-level change inside the same networks,
  share shift only, or stable, with the counts behind it;
- caveats (for example when only part of a period's traces come from host pairs
  measured in both periods) and a table of the compared periods, including excluded
  host pairs;
- **Networks (ASNs)**, **AS transitions**, **Routers** (with median source RTT per
  period), **Links (observed)** and **Gaps (missing replies)**, each listing changed
  rows first with a "Show unchanged" toggle;
- raw-evidence buttons per gained/lost item that open the authoritative raw trace and
  overlay it on the graph.

An item is *gained*/*lost* only when it carries at least 5% of one period's traces and
under 1% of the other's (hysteresis, so load-balancing jitter around the threshold is
not reported as a change); otherwise a change of at least 5 points is *shifted*.

While comparing, the topology graph draws exactly the compared evidence: every
relationship and gap seen in either period, coloured green (gained, after only),
magenta (lost, before only), blue (share shifted) or grey (unchanged). Gained and lost
links are also wider, and gained/lost routers are drawn larger, so status never relies
on colour alone; gaps stay dashed. The green/magenta pair was validated with the
dataviz palette validator against the canvas (`#06152f`) and panel (`#0a214b`)
surfaces (worst CVD dE 10.1). **Close comparison** restores the corridor topology.

### Deep links

The loaded investigation is recorded in the address bar (without adding history
entries) and links with these parameters load automatically:

```text
src_site, dest_site, src_netsite, dest_netsite, start, end,
family (all|ipv4|ipv6), view (asn|router), coverage (90|95|99|100; omit for Auto), gaps (1),
src, dest, before_start, before_end, after_start, after_end
```

Each side takes one selector; if a link gives several, site wins over netsite and
netsite over IP. The full contract for external tools is in
`docs/TRACER_DEEP_LINKS.md`.

Example: `/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router`.

When all four `before_*`/`after_*` bounds are present with both sites, the comparison
opens and runs once the corridor has loaded (ISO 8601 UTC, for example
`before_start=2026-12-01T10:00:00Z`).

### Timeline colours

AS-path series use blue, magenta and yellow (`--as-path-1..3`) plus a neutral
"Other". The trio was validated against the panel surface (`#0a214b`) with the dataviz
palette validator (worst all-pairs CVD dE 14.6, normal-vision dE 22.0, contrast >= 3:1).
Orange and aqua are deliberately unused: TRACER reserves them for destination and
active-path emphasis. The timeline has a legend, per-column hover/focus tooltips, and a
table view.

## Source and destination markers

When a router topology query includes source/destination context, the renderer uses
non-color shape cues in addition to the canonical palette:

- **source** — cyan circular node with concentric ring treatment;
- **destination** — orange diamond/terminal node with a contrasting inner border.

For site filters every resolved endpoint of the site is marked. Endpoint addresses keep
the producer's spelling (for example uncompressed IPv6) while topology node IDs are
canonical, so markers and route/trace overlays compare canonical IPs (`src/ip.ts`,
matching Python's `ipaddress` compressed form).

The semantic renderer fixture exercises both roles, and the renderer smoke suite records
the expected marker grammar alongside the visual screenshot evidence. Selection and
route overlays may increase prominence, but they do not change the source/destination
role meaning.


## Gap interaction semantics

Gap relationships preserve their semantic treatment through every interaction state.

- default gap: dashed blue-gray;
- selected route gap: stronger dashed blue-gray, never cyan;
- directly selected gap: stronger dashed blue-gray;
- focused-neighborhood gap: dashed blue-gray;
- hovered gap: stronger dashed blue-gray;
- dimmed background gap: low-opacity dashed blue-gray.

Selection and hover use width/opacity for emphasis rather than changing a gap into the
cyan observed-link treatment. This keeps a missing-TTL relationship visually distinct
from physical adjacency at all times.


## Positional continuity

When a new topology response replaces the current graph, TRACER snapshots the current
Graphology coordinates before teardown and reuses them for node IDs that remain present
in the next response. New nodes still receive deterministic seed positions, after which
ForceAtlas2 relaxes the combined graph.

This reduces unnecessary full-graph rotation/scrambling when changing coverage or
moving between nearby time windows with substantial node overlap. It does not pin nodes
permanently and does not reuse positions across an explicit renderer remount/reset.

The renderer lab verifies this behavior by switching from the 10-node semantic fixture
to the 1,113-node overview fixture: the ten shared router IDs must reuse their previous
coordinates, while **Recreate graph** intentionally resets continuity state.
