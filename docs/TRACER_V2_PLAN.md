# TRACER v2 Plan

Status: active design and implementation plan  
Last updated: 2026-12-04

This document is the authoritative high-level plan for TRACER v2. It records the architecture, data semantics, performance evidence, completed work, and remaining milestones. Component-specific operator instructions live in the linked documents.

## 1. Goal

TRACER v2 will support site-to-site routing investigation over useful time ranges without loading raw Elasticsearch traceroute documents into the browser. Router/IP topology remains the evidence layer, but the primary user workflow should start from recognizable sites, hosts, and ordered site corridors rather than requiring literal endpoint IP addresses.

The primary design shift is:

```text
TRACER v1
raw traceroutes -> browser -> route-specific graph construction

TRACER v2
raw traceroutes -> normalized edges -> time rollups -> topology API -> browser graph
```

The raw `ps_trace-*` indices remain the authoritative source data.

## 2. Why v2 is needed

The original application was designed around comparatively small query windows. Its architecture makes larger windows expensive because it returns large Elasticsearch responses to the browser and constructs graph links from individual traceroutes.

Important v1 limitations identified during the v2 investigation:

- Elasticsearch queries return raw trace documents to the application/browser.
- Route diversity causes graph size to grow with the number of traces rather than with the much smaller underlying network topology.
- The old graph logic can create misleading links across missing TTLs.
- Incomplete traceroutes can appear to connect the last responding hop directly to the destination.
- The historical RTT transformation subtracts adjacent cumulative RTT values. That quantity may be useful diagnostically, but it is not a measured per-link latency and can be negative.
- The legacy `route-sha1` hashes only the hop-IP sequence after special handling of the destination. It does not encode source, destination, TTL positions, ASN, RTT, or missing-hop positions.

TRACER v2 therefore treats topology as the primary interactive evidence representation and raw traces/routes as drill-down data. The primary investigation object is now an ordered site corridor (source site -> destination site), with host pairs, route variants, router topology, and raw traceroutes beneath it.

## 3. Performance evidence

The standalone streaming topology analyzer was built first to determine whether topology aggregation would materially reduce the data size.

### One-hour raw analyzer result

```text
traces                         37,274
hop observations              366,079
legacy route hashes            18,097
canonical routes               23,345
unique nodes                    1,809
observed edges                  5,900
gap relationships               4,436
ASN transitions                   436
topology compression            62.05x
```

Observed-edge coverage:

```text
50%       319 edges
75%       851
90%     1,820
95%     2,663
99%     4,339
```

### Twenty-four-hour timed raw analyzer result

```text
traces                        882,121
hop observations            8,690,510
legacy route hashes           247,172
canonical routes              298,434
unique nodes                    2,059
observed edges                  7,188
gap relationships              11,645
ASN transitions                   536
topology compression         1,209.03x
wall time                       177.14 s
maximum RSS                  ~315 MiB
```

Observed-edge coverage:

```text
50%       317 edges
75%       845
90%     1,824
95%     2,707
99%     4,508
```

These measurements are the central architectural result: trace/hop volume grows roughly with the requested time interval, while the underlying topology grows slowly and quickly approaches a stable set of nodes and edges.

![TRACER v2 topology compression](branding/tracer-v2-topology-compression.svg)

The 24-hour raw aggregation is acceptable as an offline analysis job but is too slow for an interactive API request. Long-window interactive queries therefore need precomputed edge summaries.

### FastAPI topology benchmark

The read-only API benchmark was run against the populated one-minute rollup with a fixed historical end time:

```text
end = 2026-11-29T14:37:00Z
```

One-hour coverage sweep:

```text
coverage   latency    response bytes   returned edges   returned nodes   actual coverage
90%        0.407 s       308,645           1,808            1,107          90.001%
95%        0.406 s       435,047           2,647            1,310          95.002%
99%        0.323 s       674,862           4,315            1,513          99.001%
100%       0.310 s       896,615           5,864            1,655         100.000%
```

The 90% overview reduces the graph from 5,864 to 1,808 edges, approximately a 69% reduction in edge count, while retaining 90.001% of observations. The response is approximately 309 KB of uncompressed JSON.

A fixed-end 90% sweep over multiple requested windows produced:

```text
window   latency    response bytes   observations   returned edges   returned nodes
1m       0.105 s       199,632           5,046          1,154              819
1h       0.304 s       308,645         312,783          1,808            1,107
6h       0.402 s       308,645         312,783          1,808            1,107
24h      0.421 s       308,646         312,783          1,808            1,107
```

The identical 1h/6h/24h topology reflects the bounded historical rollup currently loaded for validation; it does not imply that fully populated 6-hour and 24-hour production windows will have identical cost.

These single-run measurements are not intended as a latency distribution or cache study. They do demonstrate that the current topology API meets the initial sub-second interactive target for the validated rollup and graph sizes, including the full 5,864-edge one-hour graph.

### Steady-state one-hour production baseline

![TRACER v2 one-hour production baseline](branding/tracer-v2-operational-baseline.svg)

After enabling the managed worker, a one-hour production baseline on 2026-11-29 measured approximately 8.98M edge-observation documents/day. The active observation backing index used about 271 primary bytes/document and 543 replicated bytes/document, projecting to approximately 2.27 GiB/day primary and 4.54 GiB/day replicated.

The one-minute rollup used about 164 primary bytes/document and 322 replicated bytes/document. At the observed rollup growth rate, this projects to approximately 0.37 GiB/day primary and 0.72 GiB/day replicated.

At that rate the 10-day observation retention (#175) and seven-day one-minute-rollup retention give a combined steady-state derived-data estimate of approximately 25 GiB primary, about 50 GiB replicated (the measured 48-hour configuration was approximately 14 GiB replicated). The current estimate is kept in [Edge observation data stream](../topology-analyzer/EDGE_OBSERVATIONS.md#retention); the 10-day size has not yet been measured at steady state.

The managed worker stayed caught up at approximately the configured 120-second safety delay plus normal timer overhead, with zero reported worker errors during the sampled hour. The transform remained green with zero index/search failures.

A fixed-end one-hour API sweep over the continuously populated rollup returned:

```text
coverage   latency    response bytes   returned edges   returned nodes
90%        0.423 s       312,377           1,831            1,113
95%        0.391 s       439,697           2,677            1,311
99%        0.315 s       685,992           4,390            1,530
100%       0.329 s       913,582           5,981            1,680
```

The 90% overview reduced the edge set by about 69% while retaining 90.001% of observations. These are individual requests rather than a latency distribution; differences among the four timings should not be interpreted as inherent coverage-level performance.

Detailed evidence: [TRACER v2 one-hour production operational baseline](TRACER_V2_OPERATIONAL_BASELINE_2026-11-29.md).

### Fully populated 24-hour production topology benchmark

On 2026-11-30, the fixed-end production readiness check covered
`2026-11-29T18:59:00Z` through `2026-11-30T18:59:00Z` with all 1,440
one-minute buckets present, zero empty buckets, and zero unusually thin
minutes.

The rollup-backed router topology contained 7,171 total edges and 7,486,966
observations. Coverage results were stable across three repetitions:

```text
coverage   returned edges   returned nodes   response bytes   latency range
90%             1,842           1,116          317,843        0.350-4.971 s
95%             2,726           1,341          452,010        0.347-0.371 s
99%             4,512           1,539          711,496        0.520-0.568 s
100%            7,171           1,819        1,095,556        0.503-0.654 s
```

The 90% view retained 90.001% of observations with 1,842 edges. The repeated
fixed-window topology shape was stable.

Observation-backed measurements exposed a separate cold/warm-query issue:

```text
ASN 90%     86 edges       1.016-3.135 s
ASN 100%   273 edges       0.048-0.280 s
gaps 90%  2,618 edges      0.640-28.088 s
gaps 100% 13,090 edges     0.922-3.454 s
```

These timings do not support adding 15-minute/hourly router rollups for
latency. The next performance gate is composite-aggregation behavior and
cache/order effects, especially for observation-backed gap topology. Before
adding another time tier, benchmark composite page sizes 1k/2k/5k/10k using
the same fixed window and record both end-to-end latency and
Elasticsearch-reported aggregation time/page count.

Architecture decisions from this gate:

- keep `tracer-edges-1m` as the router topology layer;
- do not add 15-minute/hourly router rollups for latency yet;
- keep 90% as the default overview coverage;
- optimize observation-backed gap topology before treating it as reliably interactive;
- proceed with a compact historical ASN summary for retention/functionality rather than graph-size performance;
- continue 3-day and 7-day rollup benchmarks as retention fills.

### Composite page-size production tuning

A follow-up fixed-window benchmark compared composite page sizes 1,000, 2,000,
5,000, and 10,000 while rotating router-90, ASN-90, gaps-90, and gaps-100
between rounds.

Median end-to-end results:

```text
case        1k       2k       5k       10k
router-90   4.965s   2.089s   2.386s   1.984s
gaps-90     3.387s   4.400s   0.505s   0.472s
gaps-100    1.313s   1.779s   1.158s   0.754s
asn-90      0.187s   2.029s   2.919s   0.841s
```

The cumulative Elasticsearch `took` values tracked end-to-end latency closely,
showing that the dominant variance is inside Elasticsearch rather than FastAPI
serialization.

Decision:

```text
router/observation topology   composite page size 10000
ASN topology                  composite page size 1000
```

This reduces router pagination from 9 to 2 composite pages and gap pagination
from 15 to 3 pages for the measured 24-hour topology. It does not eliminate
cold-query variance: occasional multi-second Elasticsearch outliers remain,
so the new defaults are a measured pagination optimization rather than a cure
for cache/cluster contention.

### Independent validation of expected derived-document rate

The current edge extractor emits one normalized edge-observation document for each observed traceroute hop after truncating to the common `hops`/`ttls` length. The standalone analyzer counts hop observations using the same truncation rule. Therefore, for valid records:

```text
expected tracer-edge-observations documents ~= hop_observations
```

Measured rates:

```text
1-hour analyzer:      366,079 hop observations
24-hour extrapolation: ~8.79M documents/day

24-hour analyzer:   8,690,510 hop observations
expected output:      ~8.69M documents/day
```

The cluster administrator independently estimated approximately 9-10M edge-observation documents/day. The analyzer and extractor therefore corroborate the document-count estimate to within normal traffic variation.

The administrator also estimated approximately 3-5 GB/day for `tracer-edge-observations`, with `tracer-edges-1m` at roughly one-half to one-third of the document volume. The document count is now independently validated; the storage estimate still requires an empirical Elasticsearch measurement because Lucene compression, shard count, replicas, segment overhead, and field cardinality materially affect on-disk size.

## 4. Target architecture

The canonical production application host is `capsrv3.aglt2.org`, keeping TRACER v2 under AGLT2 operational control. UChicago Elasticsearch remains the authoritative data service, and the Elasticsearch transform remains in-cluster. The TRACER worker, FastAPI service, frontend, persistent enrichment/cache layer, TLS termination, and AGLT2 monitoring run on `capsrv3.aglt2.org`.

```text
capsrv3.aglt2.org (AGLT2)
  edge worker -----------------------------+
  FastAPI v2 <--------------------------+  |
  React/TypeScript UI                   |  |
  enrichment/cache                     |  |
  reverse proxy + TLS                  |  |
  CheckMK / health checks              |  |
                                       |  |
                         WAN           |  |
                                       |  |
UChicago Elasticsearch                 |  |
  raw ps_trace-* traceroutes ----------+--+
  tracer-edge-observations  <-------------+
  tracer-edges-1m
  future historical summaries
  ps_asns
  Elasticsearch transform
```

The WAN boundary is intentional. Production acceptance must measure its consequences rather than assume them: fixed-window API latency, worker throughput and lag, transform health, restart behavior, and recovery from temporary Elasticsearch/network interruption.

Implemented today:

- standalone streaming topology analyzer
- normalized edge-observation extractor
- Elasticsearch edge-observation data-stream template
- one-minute continuous edge transform
- checkpointed continuous edge worker with managed systemd scheduling
- measured observation/rollup storage and one-hour production performance
- rollup and API benchmark utilities
- FastAPI v2 `/status`, `/topology`, `/routes`, `/traces`, and raw trace-detail endpoints
- React/TypeScript Sigma.js + Graphology topology renderer
- topology edge -> route -> trace -> raw-trace drill-down UI
- managed FastAPI and health-check systemd deployment
- canonical production runtime on `capsrv3.aglt2.org`
- canonical public service at `https://tracer.aglt2.org/` with nginx/TLS
- managed edge-worker checkpoint handoff from `umansb` to `capsrv3`
- CheckMK integration through the AGLT2-managed local check
- same-origin production frontend serving through FastAPI/nginx
- router and ASN production browser validation
- fixed-window capsrv3-to-UChicago Elasticsearch performance validation
- production health snapshot API and frontend health drawer
- automated renderer and drill-down browser smoke tests
- site-to-site investigation ([TRACER v2 Site-to-Site Investigation](TRACER_V2_SITE_TO_SITE_INVESTIGATION.md)): endpoint metadata through the pipeline and API, CRIC-backed site identity with reviewed overrides, site/corridor discovery, site- and netsite-aware filtering, corridor summary with AS-path-first route ranking and timeline, before/after corridor comparison, and ps-triage deep links (#156-#178)
- 10-day observation retention, read by the API from the data stream lifecycle at runtime (#175)
- Python 3.12 runtime (2026-12-01) and the legacy v1 application removed (`bbd9fed`)

Remaining:

- automatic stable route-period / change-point detection for a corridor (the comparison split is chosen by the user or supplied by a ps-triage link)
- ps-triage "Open in TRACER" links: implemented in `sand-ci/triage_dashboard#1`, awaiting review and deployment there
- complete the least-privilege production Elasticsearch identity cutover (not started on capsrv3 as of 2026-12-04; see §14)
- investigate remaining Elasticsearch cold-query outliers if they remain operationally significant
- 3-day, 7-day and 10-day benchmarks as retention fills (the observation stream is full from about 2026-12-09)
- optional coarser summary layers only if those later measurements demonstrate a need

### Architecture decision gate after storage validation

The 9-10M documents/day estimate by itself is not sufficient reason to abandon the normalized-observation -> Elasticsearch-transform design. The target cluster is a large NVMe-backed Elasticsearch deployment, so the operational cost must be measured on that cluster rather than inferred from document count alone.

Before committing to either the current two-stage design or a direct raw-trace -> minute-summary worker, benchmark both the storage cost and query/transform behavior.

Keep the current architecture through the bounded validation phase:

```text
ps_trace-* -> tracer-edge-observations -> tracer-edges-1m
```

Then choose between:

```text
A. Keep two-stage design
   if storage, transform load, and filtered-query value are acceptable.

B. Direct aggregation
   ps_trace-* -> Python minute aggregation -> tracer-edges-1m
   if the observation stream adds unacceptable storage/indexing cost relative to its diagnostic and filtering value.
```

This is an evidence-based decision gate, not a predetermined migration to direct aggregation.

## 5. Topology semantics

![TRACER v2 observed-link and gap semantics](branding/tracer-v2-network-semantics.svg)

### 5.1 TTL sequence is authoritative

Traceroute hop arrays are interpreted together with their TTL arrays.

A responding hop at TTL N followed by a responding hop at TTL N+1 is an observed adjacency.

```text
ttl_delta == 1 -> observed adjacency
ttl_delta >  1 -> gap relationship
ttl_delta <= 0 -> anomalous relationship
```

TRACER v2 must never fabricate routers for missing TTLs.

### 5.2 Gaps are not edges

If the trace contains:

```text
TTL 3: A
TTL 6: B
```

TRACER knows that A preceded B in the trace, but it does not know the routers at TTLs 4 and 5. Therefore:

```text
A -- B
```

must not be rendered as a normal observed adjacency.

Instead the relationship is retained separately with:

```text
ttl_delta = 3
missing_hops = 2
adjacency = gap
```

Gap relationships are intended as an optional diagnostic overlay, visually distinct from normal edges.

### 5.3 Source to first responding hop

The source is treated as conceptual TTL 0.

If the first response is TTL 1, source -> first hop is an observed adjacency. If the first response occurs at a later TTL, source -> first response is a gap relationship.

### 5.4 Incomplete traces

An incomplete traceroute stops at its last observed hop. TRACER v2 must not invent a last-hop -> destination edge.

Destination identity can still be shown as trace metadata.

### 5.5 Loops and repeated hops

Repeated responding IPs are preserved. Loops are real traceroute observations and should not be normalized away.

### 5.6 RTT meaning

`to_rtt_ms` is the traceroute RTT measured from the source to the responding hop.

It must not be labeled as physical link latency.

A derived difference between successive cumulative RTT values may be calculated for diagnostics, but it is not a direct link-delay measurement.

## 6. Route identity

### Legacy route ID

The producer's historical `route-sha1` represents only the hop-IP sequence after legacy destination handling.

It remains useful for compatibility and source-data correlation, but it is not a complete route identity.

### Canonical v2 route ID

The standalone analyzer introduced a canonical route identifier that includes:

```text
source
destination
ordered (TTL, hop IP) observations
```

Conceptually:

```text
(src, dest, [(ttl1, hop1), (ttl2, hop2), ...])
```

This distinguishes routes with the same responding hop list but different TTL placement or gaps.

Both identifiers should be retained where useful.

## 7. Edge-observation data model

The current extractor writes normalized relationships to:

```text
tracer-edge-observations
```

Important fields include:

```text
@timestamp
source_trace_id

src
dest
ipv6

route_sha1
canonical_route_id

from_ip
to_ip
from_ttl
to_ttl
ttl_delta
adjacency
missing_hops

from_asn
to_asn
to_rtt_ms

destination_reached

event.ingested            (time TRACER created the observation; transform sync field)

src_host, dest_host       (endpoint metadata copied from the raw trace when present)
src_site, dest_site
src_netsite, dest_netsite
src_rcsite, dest_rcsite
measurement_agent
```

Endpoint metadata fields are keywords and case-sensitive. Older observations
without them are folded into the newer metadata-bearing identity of the same IP
by the API.

Document IDs are deterministic and writes use the Elasticsearch `create` operation so repeated backfills are idempotent: existing documents become duplicate conflicts rather than silent replacements.

Operator details: [Edge observation data stream](../topology-analyzer/EDGE_OBSERVATIONS.md)

### Retention intent

Edge observations are an intermediate representation, not a replacement for raw `ps_trace-*` data. Their retention should be kept only as long as needed for recent filtered queries, troubleshooting, and rollup generation.

The production retention is **10 days** (data stream lifecycle `data_retention: 10d`, #175; it was 48 hours until 2026-12-01). Ten days covers a ps-triage finding's 7-day baseline plus its 48-hour analysis window. The API reads the effective retention from the lifecycle at runtime, falls back to 48 hours if it cannot, and reports `evidence_from` while a longer retention is still filling. Changing the lifecycle needs `manage_data_stream_lifecycle`, which no TRACER runtime role has.

Operator details and the storage estimate: [Edge observation data stream](../topology-analyzer/EDGE_OBSERVATIONS.md#retention)

## 8. One-minute topology rollup

The first summary layer is:

```text
tracer-edges-1m
```

The current continuous Elasticsearch transform includes only `adjacency=observed` relationships and groups by:

```text
minute
from_ip
to_ip
ipv6
```

Metrics include:

```text
observations
unique_routes
unique_sources
unique_destinations
rtt_to_min
rtt_to_avg
rtt_to_max
```

Operator details: [One-minute edge rollup](../topology-analyzer/EDGE_ROLLUP.md)

Production migration procedure: [TRACER v2 production cutover runbook](TRACER_V2_PRODUCTION_CUTOVER.md)

### Cardinality caveat

Per-minute cardinalities are useful within an individual minute bucket. They must not be summed across minutes and presented as exact multi-minute unique counts.

For topology rendering, observation counts and topology identity are the primary rollup metrics. Exact long-window route/source/destination cardinalities should use an appropriate dedicated query or future mergeable sketch strategy rather than naïve summation.

### Rollup retention

The transform keeps 7 days (`retention_policy.time.max_age: 7d` in `topology-analyzer/elasticsearch/tracer-edges-1m-transform.json`). Measured rollup storage is about 0.37 GiB/day primary (§3).

### Continuous-transform late-arrival semantics

A bounded late-arrival test exposed an important synchronization requirement. A previously unloaded historical minute (`2026-11-29T13:30:00Z` to `13:31:00Z`) was extracted after the continuous transform had already advanced beyond that measurement time.

Measured source truth:

```text
raw traces                    721
hop observations            7,262
observed relationships      6,431
unique observed edges       1,924
```

The extractor created all 7,262 edge-observation documents with zero duplicates and zero errors. However, with the transform synchronized on traceroute `@timestamp`, repeated transform triggers did not create a new checkpoint and the historical minute remained absent from `tracer-edges-1m`.

Therefore TRACER v2 separates measurement time from ingestion time:

```text
@timestamp      when the traceroute measurement occurred
event.ingested  when TRACER created the edge-observation document
```

Continuous transforms synchronize on `event.ingested`, while the rollup date histogram continues to group on `@timestamp`. This allows late-arriving and backfilled observations to be detected at ingestion time while updating the correct historical topology bucket. Deterministic edge IDs remain independent of ingestion time.


Validation of the corrected design used an isolated test data stream and test transform.

Normal continuous-arrival minute (`2026-11-29T13:32:00Z` to `13:33:00Z`):

```text
raw unique observed edges      1,465
observation documents          4,218
rollup unique observed edges   1,465
rollup observations            4,218
coverage 50/75/90/95/99        210 / 557 / 1,044 / 1,255 / 1,423
```

Late-arrival minute (`2026-11-29T13:29:00Z` to `13:30:00Z`) was inserted only after the corrected transform had already checkpointed later ingestion times:

```text
raw hop observations           8,484
raw unique observed edges      1,961
observation documents          7,538
rollup unique observed edges   1,961
rollup observations            7,538
coverage 50/75/90/95/99        211 / 595 / 1,208 / 1,585 / 1,886
```

The corrected transform advanced to checkpoint 3, remained green, and reproduced the historical late-arrival minute exactly. This validates `event.ingested` as the continuous-transform synchronization field while retaining `@timestamp` for topology bucketing.

## 9. Time-resolution strategy

Only the one-minute rollup is implemented today.

A tentative long-term policy is:

```text
0-15 minutes     recent/raw edge observations where useful
15 min-6 hours   1-minute summaries
6 hours-7 days   15-minute summaries
>7 days          1-hour summaries
```

This is a design target, not a fixed requirement. The actual thresholds and whether 15-minute/hourly indices are necessary should be decided from measured query latency and storage cost.

The API, not the browser, should choose the appropriate source.

## 10. FastAPI v2 contract

The first API is under:

```text
backend-v2/
```

Current endpoints (full parameters in [TRACER API v2](../backend-v2/README.md)):

```text
GET /api/v2/status              Elasticsearch reachability and index presence
GET /api/v2/health              persisted production health snapshot
GET /api/v2/sites               recent site directory (CRIC, overrides, fallbacks)
GET /api/v2/corridors           measured site corridors
GET /api/v2/corridor/summary    one corridor: host pairs, AS paths, routes, timeline
GET /api/v2/corridor/compare    before/after comparison of one corridor
GET /api/v2/endpoints           endpoint profiles (IP, host, site metadata)
GET /api/v2/topology            router topology
GET /api/v2/topology/asn        ASN topology
GET /api/v2/routes              canonical route summaries
GET /api/v2/traces              trace summaries
GET /api/v2/traces/{trace_id}   authoritative raw trace detail
GET /api/v2/asn/labels          ASN holder names (ps_asns first, then RIPEstat)
```

Site-aware endpoints take `src_site`/`dest_site` or `src_netsite`/`dest_netsite` (one selector per side; site wins over netsite, netsite over IP).

The normal topology path queries `tracer-edges-1m`.

Requests needing dimensions intentionally omitted from that rollup fall back to `tracer-edge-observations`, including:

- source or destination filter (IP, site or netsite)
- gap relationships

The response contract remains normalized regardless of the Elasticsearch source:

```json
{
  "window": {
    "start": "now-24h",
    "end": "now"
  },
  "resolution": "rollup_1m",
  "coverage_requested": 90,
  "coverage_actual": 90.0,
  "summary": {},
  "nodes": [],
  "edges": []
}
```

API details: [TRACER API v2](../backend-v2/README.md)

### Drill-down contract

The route, trace and raw-detail request/response semantics are defined in [TRACER API v2 drill-down contract](../backend-v2/API_DRILLDOWN_CONTRACT.md).

The topology endpoint should remain optimized for graph construction. Raw Elasticsearch responses should not become the public API contract.

## 11. Coverage-driven graph sizing

A fixed arbitrary edge limit is less useful than a traffic-observation coverage threshold.

The analyzer results show a remarkably stable relationship:

```text
24h topology:
90% coverage  ~1,824 edges
95% coverage  ~2,707 edges
99% coverage  ~4,508 edges
full topology  7,188 edges
```
Recommended UI defaults:

```text
Overview        90% coverage
Detailed        95% coverage
Near-complete   99% coverage
Full            explicit user choice
Gaps            hidden by default
```

This keeps browser graph size approximately stable even when the time window grows dramatically.

The frontend default is **Auto** (#178): 90% for the unscoped overview, and 100% once a source or destination site, netsite or IP is selected, where the graph is small and rare links (a minority route, a reroute) are often the point. A fixed 90/95/99/100% choice overrides it.

## 12. Visualization hierarchy

The v2 UI should support progressive exploration rather than rendering every raw route at once.

![TRACER v2 visualization hierarchy](branding/tracer-v2-topology-hierarchy.svg)

### Level 1: ASN/network topology

A compact high-level view of network-to-network transitions.

The raw analyzer found only about 536 ASN transitions over the timed 24-hour sample.

Before this becomes authoritative in the UI, ASN aggregation must distinguish observed adjacency from relationships spanning TTL gaps.

### Level 2: router topology

The primary visualization:

- responding IPs as nodes
- observed TTL-adjacent relationships as edges
- edge weight from observation count
- optional RTT statistics
- optional gap overlay
- source/destination context

### Level 3: route variants

Selecting routers/edges/source-destination pairs should expose canonical route variants and their frequency.

### Level 4: individual traces

Individual raw traceroutes are drill-down evidence, not the default graph substrate.

## 13. UI direction

The new frontend should be React + TypeScript.

The initial visualization should favor a scalable 2D topology view. A 3D view may remain available later, but 3D should not dictate the data architecture.

Initial controls should include:

```text
time range
source
destination
IPv4 / IPv6
coverage threshold
ASN / router level
show gaps
```

Selecting a node or edge should expose useful metrics and route/trace drill-down without requiring a new full raw-data load.

## 14. Security and configuration

Credentials must come from environment/configuration, never source code.

Production still uses one shared, broad Elasticsearch user for the API, the edge worker and the health check (verified 2026-12-04; it is not one of the `tracer-*` identities). The intended split is four least-privilege identities, with role descriptors and verify/cutover/handoff tooling in [`deploy/capsrv3/elasticsearch-roles/`](../deploy/capsrv3/elasticsearch-roles/README.md) and [`deploy/capsrv3/DEVOPS.md`](../deploy/capsrv3/DEVOPS.md#elasticsearch-least-privilege):

```text
tracer-worker           ps_trace-* read; tracer-edge-observations* create_doc, view_index_metadata
tracer-api              read + view_index_metadata on ps_trace-*, observations, rollup; ps_asns read
tracer-health           cluster monitor_transform only
tracer-transform-owner  manage_transform; rollup write/manage/delete
```

None of them has cluster `monitor`; `/api/v2/status` reports the cluster name and version as null under `tracer-api` (#181). River-dev already runs on its own scoped API key.

The sections below record the privileges verified during the original pipeline bring-up.

Required resource families currently include:

```text
raw read:
  ps_trace-*

derived write/read:
  tracer-edge-observations*

rollup write/read:
  tracer-edges-1m*

cluster:
  transform management where the transform worker requires it
  index-template management where templates are installed/updated
```

For the current development workflow, the effective privileges should be verified explicitly rather than inferred from a role assignment. The pipeline-critical checks are:

```text
cluster:
  manage_transform
  manage_index_templates

ps_trace-*:
  read
  view_index_metadata

tracer-edge-observations*:
  create_doc
  create_index
  read
  view_index_metadata

tracer-edges-1m*:
  create_index
  index
  read
  view_index_metadata
  manage
  delete
```

Additional privileges useful for validation/operations:

```text
tracer-edge-observations*:
  monitor
  manage_data_stream_lifecycle

tracer-edges-1m*:
  monitor
```

`monitor` permits index store statistics needed for empirical storage sizing. `manage_data_stream_lifecycle` permits configuring retention directly on the edge-observation data stream. These are useful for validation and operations but are distinct from the minimum transform write path.

The service identity should receive only the privileges required by its component.

### Privilege verification command

Before any further ingestion, verify the effective privileges rather than relying on the role-assignment confirmation:

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X POST "$TRACER_ES_URL/_security/user/_has_privileges?pretty" \
  -d '{
    "cluster": [
      "manage_transform",
      "manage_index_templates"
    ],
    "index": [
      {
        "names": ["ps_trace-*"],
        "privileges": ["read","view_index_metadata"]
      },
      {
        "names": ["tracer-edge-observations*"],
        "privileges": [
          "create_doc",
          "create_index",
          "read",
          "view_index_metadata",
          "monitor",
          "manage_data_stream_lifecycle"
        ]
      },
      {
        "names": ["tracer-edges-1m*"],
        "privileges": [
          "create_index",
          "index",
          "read",
          "view_index_metadata",
          "manage",
          "delete",
          "monitor"
        ]
      }
    ]
  }'
```

Interpret the result in two tiers:

```text
pipeline minimum:
  manage_transform
  ps_trace-* read + view_index_metadata
  tracer-edge-observations* create_doc/create_index/read/view_index_metadata
  tracer-edges-1m* create_index/index/read/view_index_metadata/manage/delete

validation/lifecycle additions:
  manage_index_templates
  monitor on derived indices
  manage_data_stream_lifecycle on tracer-edge-observations*
```

If the pipeline minimum is true but one of the validation/lifecycle additions is false, bounded extraction can still be tested, but template updates, empirical store-size measurements, or lifecycle configuration may require an additional grant.

The per-component separation is now defined by the role descriptors above; the cutover is still pending.

## 15. Deployment model
TRACER v2 is the only application in the repository; the legacy Django/React v1 application was removed in `bbd9fed`.

Target operational components:

```text
edge extractor worker
Elasticsearch continuous transform(s)
FastAPI service
React/TypeScript frontend
reverse proxy / TLS
monitoring and health checks
```

Deployment targets: `capsrv3.aglt2.org` (canonical production, [`deploy/capsrv3/`](../deploy/capsrv3/README.md)) and river-dev (`https://tracer.atlas-ml.org/`, Kubernetes, rolled out automatically from master by the image workflow, [`deploy/river-dev/`](../deploy/river-dev/)).

## 16. Completed milestones

### Investigation and analyzer

- inspected the legacy Django/React/Elasticsearch architecture
- documented problematic route/gap/RTT semantics
- established canonical route identity
- built PIT + `search_after` streaming analyzer
- measured 1-hour and 24-hour topology compression
- demonstrated that topology saturates while raw trace volume continues to grow

### Data pipeline

- PR #55: normalized edge observation data stream and extractor
- PR #56: one-minute edge rollup transform and benchmark
- PR #58: sample Elasticsearch bulk-error reporting

### API

- PR #57: FastAPI v2 `/status` and `/topology`

### Compatibility / CI

- Python 3.12 only since the 2026-12-01 production migration ([PYTHON312_MIGRATION.md](../deploy/capsrv3/PYTHON312_MIGRATION.md)); Python 3.9 support (PR #59) was dropped
- frontend `package-lock.json` tracked and installed with `npm ci` (#179)
- obsolete branch runs are cancelled by workflow concurrency

### Site-to-site investigation

- endpoint metadata, site directory and corridor APIs; CRIC snapshot builder with provenance (#176) and reviewed overrides (#177)
- corridor summary, AS-path-first ranking, timeline; before/after comparison API and UI (#170, #172)
- netsite selectors and the ps-triage deep-link contract (#173, [TRACER_DEEP_LINKS.md](TRACER_DEEP_LINKS.md))
- Auto topology coverage (#178)

## 17. Current operational status

The production PR #63 timestamp migration completed successfully on 2026-11-29. The production observation stream now writes `event.ingested`, and the `tracer-edges-1m` continuous transform synchronizes on `event.ingested` while continuing to group topology by measurement `@timestamp`.

Production validation proved both the normal post-cutover path and a deliberate late-arrival historical minute. The transform remained green with zero index/search failures, and the FastAPI topology response matched the rollup benchmark exactly.

Important data-stream idempotency rule: deterministic document IDs make overlapping writes idempotent only when the conflicting ID is checked against the same concrete backing index. After a data-stream rollover, do not assume a repeated ID in the new write backing index will deduplicate against an older backing index. Historical reconciliation must therefore use an explicit cross-generation strategy or a window known to be absent from the stream.

Detailed cutover evidence is recorded in `docs/TRACER_V2_PRODUCTION_CUTOVER.md`.

The first edge-observation backfill reached the extraction stage successfully and attempted roughly the expected number of writes for a one-hour window, but Elasticsearch rejected the writes because the development user did not yet have privileges on the new TRACER v2 resource families.

The Elasticsearch administrator reports that the requested rights have now been granted. Effective privileges were subsequently verified with `_security/user/_has_privileges`.

Verified development-account result:

```text
cluster:
  manage_transform              true
  manage_index_templates        true

ps_trace-*:
  read                          true
  view_index_metadata           true

tracer-edge-observations*:
  create_doc                    true
  create_index                  true
  read                          true
  view_index_metadata           true
  monitor                       true
  manage_data_stream_lifecycle  true
  manage                        true
  delete                        true

tracer-edges-*:
  create_index                  true
  index                         true
  read                          true
  view_index_metadata           true
  manage                        true
  delete                        true
  monitor                       true
```

Conclusion: all requested development privileges are present, including observation-stream `manage` and `delete`. The PR #63 production migration is no longer blocked and has been completed successfully.

The production lifecycle, checkpointed continuous extractor, managed systemd timer, end-to-end worker validation, managed FastAPI service, steady-state storage/load baselines, route/trace drill-down backend, frontend browser validation, nginx/TLS public service, CheckMK integration, and worker cutover to `capsrv3` are complete. The two-stage observation-to-rollup design is retained based on measured storage and performance. Production health thresholds are implemented by `tracer-health-check`, persisted as a read-only health snapshot, and surfaced in both CheckMK and the frontend operations drawer.

Site-to-site investigation is now the primary workflow: CRIC-backed site identity, corridor selection, host pairs, AS-path-first route ranking, before/after comparison and ps-triage deep links. It aligns with `sand-ci/triage_dashboard` concepts (CRIC site names, ordered corridors, host-pair drill-down, before/after paths).

Remaining production hardening is the least-privilege Elasticsearch identity cutover and longer-window benchmarks once the 10-day retention has filled (about 2026-12-09).

The historical bring-up validation sequence was:

```text
1. Effective Elasticsearch privileges verified: bounded validation privileges are satisfied; production cutover is waiting only on observation-stream `manage` and `delete`.
2. Verify or explicitly create tracer-edge-observations.
3. Run a fixed 1-minute extraction smoke test.
4. Run a fixed 1-hour extraction backfill.
5. Verify created document count against analyzer hop_observation_count.
6. Measure primary and total store size, document count, shard count, and replicas.
7. Extrapolate bytes/document and bytes/day from the fixed window.
8. If healthy, extend to a 6-hour sample for a less noisy storage estimate.
9. Start the tracer-edges-1m transform on the bounded sample.
10. Measure rollup document count, primary/replica store size, checkpoint time, and query latency.
11. Compare the two-stage pipeline with a direct-aggregation alternative before choosing the production ingestion design.
12. Exercise FastAPI /api/v2/status and /api/v2/topology against the measured rollup.
```

No raw `ps_trace-*` data is modified by these steps.

### First fixed-window validation result

A one-minute fixed-window validation was completed for:

```text
2026-11-29T14:34:38Z -> 2026-11-29T14:35:38Z
```

Standalone analyzer:

```text
trace_count                   546
hop_observations            5,130
unique_observed_edges       1,565
unique_gap_relationships      372
```

Edge extractor over the exact same timestamps:

```text
created                     5,130
duplicates                      0
errors                          0
```

This is an exact one-to-one match between analyzer hop observations and emitted edge-observation documents for the sampled window. It validates the extractor document-rate model and confirms that the granted development privileges are sufficient for successful writes.

The next validation step is a fixed one-hour window using the same analyzer/extractor timestamp pair, followed by document-count and storage measurements where permitted.

### Fixed one-hour validation result

A one-hour fixed-window validation was completed for:

```text
2026-11-29T13:37:38Z -> 2026-11-29T14:37:38Z
```

Standalone analyzer:

```text
trace_count                  36,593
hop_observations            359,411
unique_observed_edges         5,869
unique_gap_relationships      4,377
```

Edge extractor over the same timestamps:

```text
created                     354,122
duplicates                    5,130
errors                            0
created + duplicates        359,252
```

The 5,130 duplicates exactly match the previously loaded one-minute validation sample, confirming deterministic/idempotent document IDs across overlapping backfills.

The extractor total is 159 documents below the analyzer hop count:

```text
359,411 - 359,252 = 159
difference = 0.044%
```

The discrepancy was fully diagnosed with a record-by-record comparison over the same fixed window:

```text
skipped_records                 36
skipped_hops                   159
reason                 missing_or_empty_dest
```

All 159 missing observations came from 36 traceroute records whose `dest` field was present but the empty string. The sampled records still had valid source, timestamp, hop, and TTL data.

Design decision: an empty destination is incomplete metadata, but it does not invalidate the observed source-to-hop or hop-to-hop topology. TRACER v2 therefore preserves those relationships and retains `dest=""` in the derived observation metadata. A genuinely missing/null destination remains invalid for canonical route metadata and is still rejected by the extractor.

This was an extractor filtering difference, not an Elasticsearch indexing failure.

The one-hour document rate extrapolates to approximately 8.62M edge-observation documents/day, independently reinforcing the earlier 8.69M/day 24-hour analyzer measurement and the administrator's 9-10M/day planning estimate.

No raw `ps_trace-*` data is modified by these steps.

## 18. Performance targets

Initial targets:

```text
24-hour overview topology API       < 1 second preferred
browser overview graph              ~90% coverage by default
raw-data queries                     bounded and paginated
browser raw trace materialization    never required for overview topology
```

The sub-second API target is validated for the overview topology on a fully populated 24-hour production rollup (2026-11-30, §3).

## 19. Near-term milestones

### Milestone A: validate the derived pipeline

Completed:

- verified the administrator-granted Elasticsearch privileges
- completed fixed 1-minute and 1-hour edge-observation backfills
- verified edge-observation document count against analyzer hop observations
- measured bounded storage/query behavior
- validated the one-minute transform
- validated `event.ingested` continuous synchronization in production
- validated deliberate late-arrival handling in production
- validated FastAPI topology output against the production rollup

Completed architecture decisions:

- measured steady-state primary/replica bytes per document and daily storage under continuous ingestion
- retained the two-stage observation stream based on modest measured storage cost and its filtering/debugging value
- retained 90% coverage as the default overview based on a continuously populated one-hour benchmark

Additional production evidence completed:

- representative high-traffic-edge `/api/v2/routes` benchmark passed the interactive gate on `umansb`: at `limit=25`, page-1 median was 0.068 s, page-2 median was 0.087 s, maximum observed latency was 0.126 s, and responses were about 10.3 KB/page with cursor continuation; `limit=50` remained about 0.07 s median and about 20 KB/page
- the production route benchmark cleared bounded trace drill-down to proceed

Completed: the fully populated 24-hour production topology benchmark (2026-11-30, §3).

Remaining architecture-decision measurement:

- benchmark 3-day to 10-day windows once retention has filled before deciding whether 15-minute/hourly rollup tiers are necessary

### Milestone B: harden ingestion

Completed:

- one-shot continuous extraction command suitable for systemd/cron scheduling
- durable raw-ingest watermark using `ingest_timestamp`
- bounded safety-delayed processing windows
- atomic checkpoint persistence and single-instance locking
- incomplete-window retry protection across observation-stream rollovers
- data stream lifecycle on `tracer-edge-observations` (48 hours, raised to 10 days on 2026-12-01, #175)
- 7-day retention on `tracer-edges-1m`
- two-run production worker validation from raw ingest through FastAPI
- managed systemd service/timer deployment files prepared
- managed systemd service/timer installed and validated on the production host
- steady-state worker operation validated for approximately one hour with zero reported errors
- worker observability counters, skip reasons, runtime, and watermark lag added

Completed:

- measurement-driven worker, transform, and API health thresholds
- structured `tracer-health-check` command with monitoring-friendly exit codes
- managed five-minute systemd health-check service/timer

- CheckMK integration of the health check (Ansible/SVN r1832)
- a running oneshot worker (`activating`) is treated as running (#180)

Remaining:

- decide between dedicated service users and API keys for the least-privilege identities (§14)

### Milestone C: harden topology API

Completed:

- validated coverage selection against the production one-minute rollup
- explicit topology resolution metadata
- bounded canonical route drill-down
- bounded trace-summary drill-down
- authoritative raw trace-detail endpoint
- opaque API cursors for route and trace continuation
- production route-query benchmark demonstrating interactive selected-edge drill-down

Completed production validation:

- live topology -> route -> trace -> raw-detail validation passed on `umansb` after deploying PR #107
- selected real incomplete IPv6 trace preserved one explicit TTL-gap relationship
- trace ID and canonical route ID matched across list/detail responses
- raw `ps_trace-*` source was marked authoritative
- all returned RTT values were finite or null
- no synthetic destination relationship was created for the incomplete trace
- measured stage latencies were approximately 0.401 s topology, 0.222 s routes, 0.102 s trace list, and 0.406 s raw detail

Remaining:

- add limits/timeouts for any expensive filtered observation-query cases that production testing exposes
- cache stable topology queries only if production evidence shows a useful benefit

### Milestone D: build the new UI

Renderer direction: Sigma.js v4 + Graphology + a ForceAtlas2 Web Worker is the implemented first renderer, with Cytoscape.js retained only as a fallback if real TRACER data exposes a performance or interaction mismatch. See `docs/branding/TRACER_V2_RENDERER_RECOMMENDATION.md`.

Completed:

- React + TypeScript application
- Sigma.js v4 + Graphology WebGL renderer
- ForceAtlas2 worker layout
- 2D router topology
- ASN overview for observed inter-AS transitions with holder enrichment
- Auto/90/95/99/100 coverage control (Auto: 100% when scoped, 90% overview; #178)
- off-by-default gap overlay
- IPv4/IPv6 filtering
- source/destination workspace controls
- node selection/details and ranked connected relationships
- topology-edge selection
- route and trace drill-down
- selected-route and raw-trace graph overlays
- one bounded alternate-route comparison overlay
- authoritative raw-trace inspector with explicit missing-TTL rows
- source/destination non-color node markers
- transient hover context
- positional continuity across nearby topology updates
- bounded topology JSON export
- responsive filter/context drawers
- in-app semantics help
- production health badge and operations drawer
- mocked end-to-end Playwright drill-down smoke
- synthetic renderer acceptance profiles and live-renderer benchmark tooling
- production browser validation for router and ASN drill-down flows

Completed — primary functional phase (#156-#178):

- first-class site identity from CRIC host mappings, reviewed overrides and labelled fallbacks, with site, host/FQDN, institution and country
- site autocomplete and measured-destination discovery
- ordered site corridors as the primary investigation object, with host pairs
- site- and netsite-filtered topology, route, trace and raw-trace workflows
- corridor route-state timeline (fixed buckets, route and AS-path counts)
- before/after comparison with shared/gained/lost routers, links, ASNs and gaps, an AS-path-change vs router-only verdict, per-period shares and median source-to-hop RTT, and a diff graph
- stable deep-link parameters for ps-triage (`src_netsite`/`dest_netsite`, windows, comparison periods)
- mocked Playwright tests for the site-to-site scenarios (corridor, compare, netsite, coverage)

Remaining — functional:

- automatic stable route-period / change-point detection (the split is manual or comes from ps-triage)
- live end-to-end test of the ps-triage → TRACER round trip once `triage_dashboard#1` is deployed

Secondary:

- collect additional real renderer benchmark evidence on representative desktop hardware if needed for future performance SLOs
- continue accessibility/interaction hardening as real user feedback identifies gaps

Detailed design: [TRACER v2 Site-to-Site Investigation](TRACER_V2_SITE_TO_SITE_INVESTIGATION.md).

### Milestone E: production migration

Production/DevOps target decision (2026-11-30): `capsrv3.aglt2.org` is the canonical TRACER v2 DevOps and runtime platform. GitHub is the source of truth; builds, tests, deployments, application runtime, edge-worker runtime, monitoring, and future production validation execute from `capsrv3`. The previous `umansb` deployment is historical validation evidence only and is retired from TRACER v2 operations after the one-time checkpoint handoff. UChicago Elasticsearch remains remote; its transform continues to execute in Elasticsearch.

Completed:

- managed continuous extractor worker/timer
- production Elasticsearch transform and derived-data lifecycle
- managed FastAPI service
- managed five-minute health check and persisted health snapshot
- checked-in `deploy/capsrv3/` workflow as the canonical DevOps/deployment path
- API/frontend WAN-path validation from `capsrv3`
- controlled worker checkpoint handoff from `umansb` to `capsrv3` with no overlapping workers
- TRACER v2 services disabled on `umansb`
- public nginx/TLS deployment for `https://tracer.aglt2.org/`
- AGLT2 nftables integration
- AGLT2 CheckMK integration
- IPv4 and IPv6 public HTTPS validation
- router/ASN browser validation on the managed production stack
- remote Elasticsearch benchmark coverage for router, ASN, and gap topology
- operations/deployment runbooks

- legacy v1 application removed (`bbd9fed`)
- Python 3.12 production runtime (2026-12-01)

Remaining:

- replace the shared broad credential with the least-privilege `tracer-worker`, `tracer-api`, `tracer-health` and transform-owner identities (§14); `/status` already works without cluster `monitor` (#181)
- continue restart/network-interruption drills if operational evidence indicates a need

## 20. Open questions

The following should be decided from measurements rather than assumption:

1. Is `tracer-edges-1m` alone sufficient for week-long queries, or are 15-minute/hourly rollups needed? (The 24-hour benchmark passed; 3- to 10-day windows are measured once retention has filled.)
2. How should exact cross-window unique route/source/destination counts be exposed, if at all?
3. How much filtered-query traffic can be served directly from edge observations before another summary dimension is needed?
4. What is the best ASN topology representation when a traceroute contains TTL gaps?
5. Should 3D remain a supported alternate view or be treated as a legacy visualization mode?
6. *(Resolved)* Durable site identifier: `site_id` precedence CRIC host → reviewed override → raw rcsite → raw netsite → raw site → host → IP, with `identity_source` exposed (`backend-v2/src/tracer_api/sites.py`).
7. *(Resolved for now)* Corridor summaries are served from the edge observations; no summary index is needed at current volumes.
8. What late-arrival window is appropriate for continuously extracted traceroutes?

## 21. Design principles

When extending TRACER v2, preserve these invariants:

- Raw traceroutes remain authoritative.
- Missing TTLs are never converted into fake routers or ordinary links.
- Incomplete traces never imply destination adjacency.
- RTT-to-hop is not labeled link latency.
- Legacy route hashes remain compatibility identifiers, not canonical route identity.
- The browser receives topology-oriented responses, not unrestricted raw Elasticsearch results.
- Long-window interactive queries should use summaries rather than rebuilding topology from millions of hop observations.
- Graph size should be controlled by meaningful coverage/resolution choices.
- New derived data should be restartable/idempotent where practical.
- Credentials and deployment-specific secrets stay out of source control.