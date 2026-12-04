# TRACER API v2

FastAPI backend for topology-oriented TRACER queries.

## Configuration

The API shares the same Elasticsearch environment variables as the topology analyzer:

```bash
export TRACER_ES_URL='https://atlas-kibana.mwt2.org:9200'
export TRACER_ES_USER='...'
export TRACER_ES_PASSWORD='...'
export TRACER_ES_INDEX='ps_trace-*'
export TRACER_ES_EDGE_INDEX='tracer-edge-observations'
export TRACER_ES_ROLLUP_INDEX='tracer-edges-1m'
export TRACER_TOPOLOGY_COMPOSITE_PAGE_SIZE='10000'
export TRACER_ASN_COMPOSITE_PAGE_SIZE='1000'
export TRACER_ES_ASN_INDEX='ps_asns'   # optional; ASN -> holder name source
```

## Install and run

```bash
cd backend-v2
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
uvicorn tracer_api.main:app --host 127.0.0.1 --port 8000
```

## Endpoints

```text
GET /api/v2/status
GET /api/v2/health
GET /api/v2/sites?q=Michigan                      (recent directory, default start=now-2h)
GET /api/v2/corridors?start=now-24h&src_site=AGLT2&dest_site=BNL-ATLAS
GET /api/v2/corridor/summary?start=now-24h&src_site=AGLT2&dest_site=BNL-ATLAS
GET /api/v2/corridor/summary?start=now-24h&src_netsite=AGLT2_UM&dest_site=BNL-ATLAS
GET /api/v2/corridor/compare?src_site=..&dest_site=..&before_start=..&before_end=..&after_start=..&after_end=..
GET /api/v2/endpoints?start=now-1h&direction=source
GET /api/v2/topology?start=now-24h&end=now&coverage=90[&src_site=..&dest_site=..]
GET /api/v2/topology/asn?start=now-1h&coverage=90[&src_site=..&dest_site=..]
GET /api/v2/routes?start=now-1h&from_ip=192.0.2.1&to_ip=192.0.2.2[&sort=observations]
GET /api/v2/routes?start=now-24h&src_site=AGLT2&dest_site=BNL-ATLAS&sort=observations
GET /api/v2/traces?start=now-1h&route_id=<canonical-route-id>
GET /api/v2/traces/<trace-id>
GET /api/v2/asn/labels?asn=64500
```

`/api/v2/status` reports Elasticsearch reachability and whether the raw,
observation and rollup indices exist. The cluster name and version need the
cluster `monitor` privilege; without it (the least-privilege `tracer-api` role)
they are null and `elasticsearch.cluster_info` is `not_permitted`. An index that
could not be checked reports `exists: false` with an `error` (`not_permitted` or
the exception type), which the health check treats as missing.

## Site-to-site investigation

The site workflow is built on one invariant:

```text
site identity -> endpoint IP set for the requested window -> existing bounded
                 trace/topology/route machinery
```

Every site-aware endpoint uses the same resolver
(`tracer_api/site_resolution.py`), so one `site_id` means the same endpoints
everywhere for a given window.

### Site identity and provenance

Identity precedence is explicit and every result carries `identity_source`:

```text
cric_host     bundled CRIC perfSONAR host -> resource centre (authoritative)
override      reviewed explicit mapping (data/site_overrides.json)
raw_rcsite    producer rcsite
raw_netsite   producer netsite
raw_site      producer site
host          host/FQDN fallback (site_id = lowercased hostname)
ip            IP fallback (endpoint has no metadata at all)
```

Raw host, IP, site, netsite and rcsite evidence is always returned alongside the
assigned identity. A fallback is never presented as a CRIC match, and sites are
never inferred from reverse DNS or domain suffixes.

### Refreshing the CRIC snapshot

`src/tracer_api/data/cric_sites.json` is built by `tracer_api.cric_snapshot`
from CRIC's two public queries (perfSONAR services, resource centres), with the
same reduction ps-triage uses. `source.generated_at` and the counts record when
and from what it was built. CRIC's certificate chains to *CERN Root
Certification Authority 2* (from https://cafiles.cern.ch/), which most system
trust stores lack; pass it explicitly, never disable verification:

```bash
python -m tracer_api.cric_snapshot --fetch --cacert CERN-Root-2.pem --diff   # drift only
python -m tracer_api.cric_snapshot --fetch --cacert CERN-Root-2.pem          # rewrite, then commit
```

A refresh only helps hosts CRIC registers. Hosts it does not register stay
host/IP fallbacks until the site registers them in CRIC (the durable fix, which
also names them in ps-triage) or a reviewed override is added.

### Reviewed overrides

`src/tracer_api/data/site_overrides.json` maps **exact** hostnames or **exact**
IP addresses that CRIC does not map. Each entry requires `site_id`, `reason`,
`reviewed_by` and `reviewed_at` (YYYY-MM-DD); `site_name` and `reference` are
optional. Wildcards, suffixes, uppercase hostnames, CIDR ranges and duplicate IP
spellings are rejected. A malformed file disables all overrides and is reported
as `override_source.status = "invalid"` instead of being partially applied. CRIC
host mappings always win over overrides. Override-derived identities report
`identity_source: "override"` plus the override's reason and reviewer.

Add mappings only after the intended site identity has been verified. The
bundled file maps five AGLT2 perfSONAR hosts that CRIC does not register
(`psum02-100g`, `psum05`, `psumvm01`-`03` `.aglt2.org`), reviewed by the AGLT2
site lead. Hosts that CRIC later registers should be removed here, since CRIC
wins anyway.

### Endpoint merge rule

Endpoint profiles are merged by IP. Observations written before endpoint
metadata existed (IP only) fold into the most complete metadata-bearing identity
for the same IP. Downstream queries filter on the resolved IPs, so those older
observations remain part of the site's evidence.

`src`/`dest` keep the producer's stored spelling (for example uncompressed IPv6)
and are usable as exact filters. Topology node IDs come from ip-typed fields and
are canonical (compressed). Resolved endpoints therefore expose both `ip` and
`ip_canonical`, and corridor-summary path IPs are canonical.

### `/api/v2/sites` — recent site directory

Intended for an interactive site picker. `start` defaults to `now-2h`; results
are cached in-process for 120 s per window/address family (`cache.hit`,
`cache.age_seconds`). `q` filtering and `limit` (1-500) are applied after the
cache. Source and destination profile scans run concurrently and each scans at
most 5,000 profiles.

A site need not appear in the recent directory to be investigated: selected or
deep-linked `site_id` values are resolved against the actual investigation
window by every other endpoint.

Diagnostics report truncation rather than dropping results silently:

```text
source_scan_truncated / destination_scan_truncated / scan_truncated
matched_sites / limit_truncated
trace_count_method = first_relationship_documents
```

### Trace counting

Every accepted traceroute produces exactly one observation document for the
conceptual source (TTL 0) -> first reply relationship. Site, endpoint and
corridor scans filter `from_ttl == 0`, so one document is one trace. This
replaces the earlier per-bucket cardinality estimate (live counts agree within
~0.5%) and scans roughly 1/hop-count of the stream.

### Site filters on topology, ASN topology, routes and traces

`src_site` / `dest_site` are accepted by `/topology`, `/topology/asn`,
`/routes` and `/traces`. They are resolved to endpoint IP sets internally and
applied as `terms` filters on `src` / `dest`; resolved IP lists are not a public
parameter. The existing single-IP `src` / `dest` parameters remain for advanced
use. Supplying both a site and an IP for the same side returns **HTTP 400**.

Site-filtered responses add `site_resolution`:

```text
site_resolution.source / .destination
    site_id, site_name, identity_source, identity_sources_seen, cric
    hosts, ips, ips_canonical, address_families
    endpoints[]: ip, ip_canonical, host, identity_source, override, raw{...},
                 trace_count, historical_null_metadata, first/last seen
    diagnostics: candidate_ips, excluded_candidates, scan_truncated
site_resolution.retention: observation retention status for the window
```

(`/topology` keeps its existing top-level `resolution` field, which names the
data source: `rollup_1m`, `edge_observations` or `asn_observations`.)

A site that resolves to no endpoints in the window returns an empty result with
`resolved: false` instead of querying the topology.

### Netsite selectors (ps-triage corridor names)

Every site-aware endpoint (`/corridors`, `/corridor/summary`,
`/corridor/compare`, `/topology`, `/topology/asn`, `/routes`, `/traces`) also
accepts `src_netsite` / `dest_netsite`: the producer's raw network-site label,
which is how ps-triage names corridors (for example `AGLT2_UM`,
`CERN-PROD-LHCOPNE`). A netsite is narrower than a normalized site (AGLT2 has
`AGLT2_UM` and `AGLT2_MSU`) and never widens to it:

- the same resolver keeps exactly the endpoints whose merged-by-IP identity
  carries that netsite, matched case-insensitively as ps-triage does;
  historical metadata-less observations are recovered by IP as for sites;
- `site_resolution` adds `selector` (`site` or `netsite`), `netsite`,
  `netsites_matched` and `parent_site_ids`; each endpoint keeps its own
  `site_id`;
- `site_id`, `site_name`, `identity_source` and `cric` name the parent site only
  when it is unique, and are `null` when producers reuse one netsite across
  sites (seen live: `RO-NIPNE-LHCONE_1` spans `RO-02-NIPNE` and `RO-07-NIPNE`);
- a side takes at most one of `src` / `src_site` / `src_netsite` (likewise for
  `dest`), otherwise **HTTP 400**; corridor summary and compare need exactly one
  of site or netsite per side (missing: **HTTP 422**).

A normalized `site_id` is not accepted as a netsite (and vice versa); use the
matching parameter.

Resolution runs two bounded phases (candidate prefilter, then all profiles for
the candidate IPs) and is cached for 60 s per window/site/direction/family.

### `/api/v2/corridors`

Discovers measured ordered site pairs. Host pairs are scanned as
(`src`, `dest`, `ipv6`) over first-relationship documents (cap 5,000 host
pairs, exact `scan_truncated` via a probe), and every IP is identified with the
same merged-by-IP rule as `/sites`. Optional `src_site` / `dest_site` are
resolved to IP sets first. Traces with an empty destination have no destination
identity and are excluded and counted in `excluded_without_endpoint`.

### `/api/v2/corridor/summary`

One bounded request for a site pair:

```text
site pair -> resolved endpoints -> host pairs -> ranked route variants
          -> AS-path groups -> timeline -> recent traces -> raw evidence
```

Parameters: `src_site` or `src_netsite`, `dest_site` or `dest_netsite`,
`start` (required), `end`, `ipv6`, `route_limit` (1-25, default 10), `recent_traces` (0-20, default 5),
`buckets` (1-96, default 24).

Cost after cached resolution: one newest-first scan of first-relationship
documents (cap 20,000 traces) and one path fetch for the representative traces
of up to 1,000 ranked routes.

Response sections:

```text
site_resolution, retention, empty_reason
summary       traces, host_pairs, route_variants, as_path_variants,
              destination_reached fraction, first/last seen
ranking       basis=distinct_traces, complete, scan_truncated, oldest_scanned
host_pairs    per src/dest IP pair: hosts, family, traces, route_variants
routes        rank, share, traces, as_path, path{hops, relationships,
              gap/missing/anomalous counts}, representative_trace_id,
              recent_traces[]
as_path_groups traces, share, route_variants, router_level_variation
as_path_grouping coverage of traces with a reconstructed path
timeline      per bucket: traces, top-route counts, AS-path-group counts
```

Semantics:

- route variants are canonical routes ranked by distinct-trace count across the
  whole scanned corridor; when the scan cap is hit `ranking.complete` is false
  and the oldest traces are excluded;
- `as_path` is the sequence of distinct known reply ASNs of the representative
  trace; unknown ASNs are skipped and counted, never guessed;
- `router_level_variation=true` means several router-level variants share one
  AS path (for example ECMP inside a network) rather than an AS-path change;
- relationships come from the extractor's observation documents: TTL delta 1 is
  observed, >1 is a gap with `missing_hops`, <=0 is anomalous; no router is
  invented and no relationship to an unreached destination is added;
- `source_rtt_ms` is source -> hop RTT of the representative trace, not link
  latency;
- every `trace_id` resolves through `/api/v2/traces/{trace_id}`.

### `/api/v2/corridor/compare` — before/after comparison

Answers "did the route change between two periods, and was it an AS-path change
or only routers inside the same networks?" for one site corridor.

Parameters: `src_site` or `src_netsite`, `dest_site` or `dest_netsite`,
`before_start`, `before_end`, `after_start`, `after_end` (ISO-8601 or `now` / `now-<n>[smhd]`), `ipv6`,
`min_share` (default 0.05, range 0.01-0.5), `common_host_pairs` (default true).
The period parameter names match the ps-triage deep-link contract
(`docs/TRACER_DEEP_LINKS.md`).

How it works:

- sites are resolved **once** over the span of both periods, so endpoint churn
  cannot look like a route change;
- by default only **host pairs measured in both periods** are compared:
  different host pairs of one site pair often take different networks, so a
  change in which pairs were measured would otherwise look like a route change.
  Excluded pairs and the compared fraction of each period's traces are
  reported;
- canonical route IDs are **not** compared (missing-reply patterns make many
  traces unique). Each period instead gets the share of its traces that
  traverse every router, observed relationship, gap relationship, ASN and AS
  transition (distinct `source_trace_id`), so periods of different lengths
  compare fairly;
- each item gets a status with hysteresis (`absent_share = min_share / 5`):

```text
gained   share >= min_share after and < absent_share before
lost     share >= min_share before and < absent_share after
shifted  otherwise |share change| >= min_share
shared   otherwise present (>= min_share) in a period
minor    below min_share in both periods
```

  A single cut-off turned ordinary ECMP jitter (e.g. 5.5% -> 4.6%) into false
  changes on live data (15 of 45 corridors flagged between two 12 h halves);
  with hysteresis 4 remained, each a genuinely new router;
- verdict: `as_path_change` if any ASN or AS transition is gained/lost,
  otherwise `router_change` if any router or observed relationship is
  gained/lost, otherwise `share_shift`, otherwise `stable`, with caveats for
  partial host-pair coverage, low volume, scan truncation, overlapping periods,
  and (when `common_host_pairs=false`) a changed host-pair mix;
- gap relationships are reported separately and never count as links or AS
  transitions; nothing is inferred toward an unreached destination;
- routers carry `median_source_rtt_ms` per period (source -> hop RTT, not link
  latency);
- every gained item carries up to 3 recent trace IDs from the after period and
  every lost item from the before period (`/api/v2/traces/{trace_id}`).

Cost: two host-pair scans and a handful of bounded composite aggregations per
period, run in parallel; live 12 h vs 12 h comparisons took 0.2-0.7 s cold.

`python -m tracer_api.corridor_validation ... --compare-split <ISO>` validates
the comparison for `before=[start, split)` and `after=[split, end)`: status and
verdict rules, gap separation, inter-AS transitions, evidence periods, common
host pairs, and that a changed router's evidence trace really traverses that
router inside its period.

### Route ordering

`/api/v2/routes` has two explicit orderings, echoed in the response `ordering`
field:

```text
sort=route_id       (default) cursor-paginated in canonical route-ID order.
                    This is NOT a ranking; do not label its first row "top".
sort=observations   ranked by distinct-trace count across the bounded result
                    (cap 20,000 traces). Reports ranking.complete; no cursor.
                    Requires a bounded selector.
```

Without a relationship selector, ranked scans use first-relationship documents.

`/api/v2/traces` remains cursor-paginated in `source_trace_id` order (not
chronological). The corridor summary provides the most recent traces per route.

### Retention

Everything site-, route- and trace-related is served from the
`tracer-edge-observations` stream (retention target 10 days). The API reads the
**effective** retention from the data stream lifecycle
(`GET _data_stream/tracer-edge-observations/_lifecycle`, allowed by the API
role's `view_index_metadata`) and the oldest observation, cached for 10 minutes
(`tracer_api/window.py`). If either cannot be read it assumes 48 h, never more.

Responses include `retention` / `site_resolution.retention`:

```text
retention_hours, retention_label ("10 days"), retention_source
    (data_stream_lifecycle | default)
retention_horizon     now - retention
evidence_from         where evidence actually starts: the horizon, or the
                      oldest observation while a longer retention is filling
exceeds_retention     window starts before evidence_from
message               human explanation shown by the UI
```

`source.retention` keeps its compact form (`"240h"`).

### ASN holder names (`/api/v2/asn/labels`)

Holder names come from the `ps_asns` index on the same Elasticsearch cluster
(document ID = ASN, field `owner`), read with one batched `mget` (tens of
milliseconds for 100 ASNs). RIPEstat `as-overview` is only a fallback, for
public ASNs missing from `ps_asns` or when `ps_asns` cannot be read (the
`tracer-api` role must grant `read` on `ps_asns`). The fallback is limited to 10
lookups per request with a 2.5 s timeout each; IANA private, documentation and
reserved ASNs are never sent to RIPEstat.

Each label reports `source`: `ps_asns`, `ripestat`, or `unresolved`. Responses
include `diagnostics` (cache hits, `ps_asns` found/error, RIPEstat
attempted/resolved/deferred). Names are cached in-process for 24 h and failures
for 15 min; ASNs deferred by the per-request limit are not cached.

### Endpoint/site discovery (`/api/v2/endpoints`)

Returns raw endpoint profiles for one direction, collapsed by IP (fields `ip`,
`host`, `site`, `netsite`, `rcsite`, `trace_count`, `first_seen`, `last_seen`,
`metadata_variants`, `historical_null_metadata`). It does not assign a site;
use `/api/v2/sites` for normalized identities. Requests scan at most 1,000
profiles and return at most 100.

## Topology and drill-down

The normal topology path queries `tracer-edges-1m`. If `src`, `dest`, `src_site`, `dest_site`, or `include_gaps=true` is requested, the API automatically queries `tracer-edge-observations` because those dimensions are intentionally not retained by the compact rollup.

The response always has the same node/edge graph contract regardless of the selected Elasticsearch source.

Topology-to-route-to-trace drill-down contract: [API_DRILLDOWN_CONTRACT.md](API_DRILLDOWN_CONTRACT.md)

The first drill-down stage, `/api/v2/routes`, is implemented against `tracer-edge-observations`. Route observation counts are distinct `source_trace_id` values rather than edge-document counts, and list pagination uses an opaque API cursor.

Relationship lookup requires `from_ip` and `to_ip` together. When those are supplied without `adjacency`, the endpoint defaults to `observed`.

The observation stream has a bounded retention (target 10 days; see Retention). Route responses therefore include explicit source/retention metadata; the longer-retention topology rollup remains independently usable beyond the route-drill-down window.

The second drill-down stage, `/api/v2/traces`, returns bounded trace summaries from the same observation stream. It accepts `route_id`, a selected `from_ip`/`to_ip` relationship, `src`, `dest`, `src_site`, or `dest_site` as the required bounded selector and returns one summary per distinct `source_trace_id`.

The trace-detail stage, `/api/v2/traces/{trace_id}`, looks up the authoritative raw traceroute by exact Elasticsearch document ID in the configured raw index pattern. The response normalizes ordered TTL replies, ASNs, source-to-hop RTT values, and relationships. A TTL delta of 1 is observed adjacency, a positive delta greater than 1 is a gap, and a non-positive delta is anomalous. The API never fabricates missing routers and never invents a final last-hop-to-destination relationship for an incomplete trace.

The raw source remains authoritative, but its retention duration is not asserted by this API because raw `ps_trace-*` retention is managed outside the derived observation/rollup lifecycle.

## Live corridor validation

`tracer_api.corridor_validation` follows the operator workflow against a running
API (read-only): recent directory -> `/corridors` -> `/corridor/summary` ->
`/routes?sort=observations` -> site-filtered router and ASN topology -> raw trace
detail. It checks ranking monotonicity and agreement between the summary and
`/routes`, host-pair/AS-group/timeline accounting, relationship semantics,
absence of synthetic destination edges, that the summary's reconstructed path
matches the authoritative raw trace, and records per-stage cold/warm latency.

```bash
python -m tracer_api.corridor_validation \
  --base-url http://127.0.0.1:8000 \
  --src-site AGLT2 --dest-site BNL-ATLAS \
  --start 2026-11-30T17:00:00Z --end 2026-12-01T17:00:00Z \
  --output /tmp/tracer-corridor-validation.json
```

Use fixed ISO windows inside the observation retention so counts are comparable across
endpoints. Exit status: `0` passed, `2` semantic failure, `3` no measured
evidence for the corridor in the window (a data fact, e.g. a site that never
sources traceroutes).



## Benchmark the topology API

With the API running locally, benchmark one or more time windows without changing Elasticsearch data:

```bash
python -m tracer_api.benchmark \
  --base-url http://127.0.0.1:8000 \
  --windows 1m,1h,6h,24h \
  --coverage 90
```

The command records, for each window:

```text
HTTP status
elapsed request time
response bytes
selected resolution
requested and actual coverage
total and returned observations
total and returned edges
returned nodes
```

Use `--ipv4` or `--ipv6` to benchmark a single address family. The benchmark calls the public API and requires only whatever read access the running API already uses.


## Fully populated 24-hour production benchmark

After the one-minute rollup contains a complete 24-hour production window, run a fixed-end coverage matrix rather than a moving `now` window:

```bash
python -m tracer_api.benchmark \
  --base-url http://127.0.0.1:8000 \
  --windows 24h \
  --end 2026-11-30T20:00:00Z \
  --coverages 90,95,99,100 \
  --repetitions 3 \
  --fail-on-unstable \
  --output /tmp/tracer-topology-24h-production.json
```

Choose an `--end` timestamp whose preceding 24 hours are fully populated in `tracer-edges-1m`.

The matrix records each individual request plus a summary for every window/coverage pair. The summary includes:

```text
minimum / median / maximum request latency
minimum / median / maximum response size
resolution
actual coverage
total / returned observations
total / returned edges
returned nodes
whether all repeated requests returned the same topology shape
```

`--fail-on-unstable` returns exit status 2 if repeated requests for the same fixed window and coverage produce different topology summaries. This is useful for detecting that the selected benchmark window is still changing.

The 24-hour results should be compared with the one-hour production baseline before adding 15-minute or hourly rollup tiers. Coarser rollups should be added only if the fully populated 24-hour measurements show a real latency, response-size, or topology-size need.


## Benchmark composite aggregation page size

The topology API reports per-request aggregation diagnostics:

```text
composite_page_size
composite_pages
elasticsearch_took_ms
```

For controlled performance testing, both topology endpoints accept a bounded
`composite_page_size` request override from 100 through 10,000.

Measured production defaults are query-shape specific:

```text
router/observation topology   10000
ASN topology                   1000
```

Configure these with `TRACER_TOPOLOGY_COMPOSITE_PAGE_SIZE` and
`TRACER_ASN_COMPOSITE_PAGE_SIZE`. The older
`TRACER_COMPOSITE_PAGE_SIZE` remains a compatibility fallback when either
split setting is absent.

Use the fixed end from the 24-hour readiness check and compare 1k/2k/5k/10k
without restarting the API:

```bash
python -m tracer_api.composite_benchmark \
  --base-url http://127.0.0.1:8000 \
  --end "$BENCHMARK_END" \
  --window 24h \
  --page-sizes 1000,2000,5000,10000 \
  --rounds 3 \
  --output /tmp/tracer-composite-page-benchmark.json
```

The benchmark rotates router-90, ASN-90, gaps-90, and gaps-100 between rounds
to reduce simple cache-order bias. It records end-to-end request latency,
Elasticsearch-reported cumulative `took`, and composite page count.

The 2026-11-30 fixed-window production run selected 10,000 for router/gap
topology and retained 1,000 for ASN. The result also showed that cold-query
variance remains an Elasticsearch concern even after reducing page count, so
the larger topology page size is an optimization rather than a cache/cluster
variance fix.

## Benchmark route drill-down

Before adding raw-trace drill-down, benchmark the implemented `/api/v2/routes` aggregation against a representative topology relationship from a fixed window:

```bash
python -m tracer_api.route_benchmark \
  --base-url http://127.0.0.1:8000 \
  --start 2026-11-29T19:00:00Z \
  --end 2026-11-29T20:00:00Z \
  --from-ip 192.0.2.1 \
  --to-ip 192.0.2.2 \
  --adjacency observed \
  --limits 10,25,50 \
  --repetitions 3 \
  --pages 2 \
  --output /tmp/tracer-routes-production.json
```

Use an actual selected relationship from a representative production topology rather than the documentation IPs above.

The benchmark intentionally requires at least one bounded selector:

```text
from_ip + to_ip
src
dest
route_id
```

This prevents an accidental unfiltered route aggregation across the full observation stream.

For each page-size/page combination the summary records:

```text
minimum / median / maximum request latency
minimum / median / maximum response bytes
minimum / median / maximum returned route count
whether a continuation cursor was observed
```

The raw rows also retain returned route observation counts and the route source/retention metadata.

The normal UI-oriented validation should use a one-hour fixed window inside the current edge-observation retention period. If route aggregation is comfortably interactive at `limit=25` and pagination remains bounded, proceed to the `/api/v2/traces` implementation. Do not treat this benchmark as a reason to extend observation retention without separately measuring storage and operational impact.


## Validate raw trace detail

After deploying a backend version that includes the trace-detail endpoint, choose a recent trace ID returned by `/api/v2/traces` and request:

```bash
curl -fsS \
  'http://127.0.0.1:8000/api/v2/traces/<trace-id>' \
  | python -m json.tool
```

Verify that:

```text
trace_id matches the selected trace
route_id is the canonical v2 route identity
hops preserve TTL order from the raw record
rtt_ms is source-to-hop traceroute RTT
gap relationships remain explicit and dashed-capable
anomalous TTL ordering is not presented as observed adjacency
destination_reached=false does not add a synthetic edge to dest
source.name is raw_ps_trace and source.authoritative is true
```

A missing raw trace returns HTTP 404. A duplicated raw document ID across the configured wildcard returns HTTP 409 rather than choosing one arbitrarily.


## Live end-to-end drill-down validation

Use the live validator after deploying a backend version that includes the route, trace-list, and raw trace-detail endpoints.

The validator follows the same bounded path as the UI:

```text
/api/v2/topology
    -> selected high-observation edge
/api/v2/routes
    -> highest-observation canonical route
/api/v2/traces
    -> most recent trace
/api/v2/traces/{trace_id}
    -> authoritative raw trace detail
```

Recommended production run on `capsrv3.aglt2.org` (the `umansb` deployment is historical validation only):

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER/backend-v2
source .venv/bin/activate

python -m tracer_api.drilldown_validation \
  --base-url http://127.0.0.1:8000 \
  --start now-1h \
  --end now \
  --coverage 90 \
  --edge-rank 1 \
  --output /tmp/tracer-live-drilldown-validation.json
```

For reproducible evidence, prefer fixed ISO timestamps inside the current observation retention window:

```bash
python -m tracer_api.drilldown_validation \
  --base-url http://127.0.0.1:8000 \
  --start 2026-11-29T19:00:00Z \
  --end 2026-11-29T20:00:00Z \
  --coverage 90 \
  --edge-rank 1 \
  --output /tmp/tracer-live-drilldown-validation.json
```

`--edge-rank` is 1-based after sorting returned topology edges by observation count. This makes it possible to validate the busiest edge or another representative edge without editing the validator.

The JSON evidence records per-stage latency and response size for topology, routes, traces, and raw detail. It also verifies:

- selected trace ID is identical between trace-list and detail responses;
- canonical route ID is identical between route and detail responses;
- raw trace source is marked authoritative;
- every relationship obeys the TRACER TTL semantics:
  - `ttl_delta == 1` -> `observed`
  - `ttl_delta > 1` -> `gap`
  - `ttl_delta <= 0` -> `anomalous`
- `missing_hops == max(0, ttl_delta - 1)`;
- returned RTT values are finite or null;
- incomplete traces do not acquire a synthetic destination relationship when the destination is not one of the observed replies.

Exit status is:

```text
0  all validation checks passed
2  one or more semantic consistency checks failed
```

The command deliberately does not define latency pass/fail thresholds. Record the measured stage latencies as production evidence and compare them with the established route benchmark and topology targets.


## Live ASN overview validation

After deploying the ASN overview endpoint, validate the production hierarchy and drill-down chain:

```bash
python -m tracer_api.asn_validation \
  --base-url http://127.0.0.1:8000 \
  --start now-1h \
  --end now \
  --coverage 90 \
  --edge-rank 1 \
  --output /tmp/tracer-live-asn-validation.json
```

For reproducible evidence, prefer fixed ISO timestamps inside the edge-observation retention window.

The validator:

- queries router topology and ASN topology for the same window;
- verifies the ASN graph is smaller in both nodes and edges;
- selects the requested ranked observed inter-AS transition;
- verifies the selected edge is a real `ASx -> ASy` transition;
- drills into `/api/v2/routes` with `from_asn/to_asn`;
- selects a canonical route and recent trace;
- loads authoritative raw trace detail;
- reuses the raw relationship, RTT, route-ID, trace-ID, and incomplete-destination semantic checks from the normal live drill-down validator.

The output records node/edge reduction percentages and per-stage request latency/response size.

Exit status is `0` when every validation check passes and `2` when a semantic check fails.

## Profile endpoint/site identity metadata

Before choosing a canonical site identifier, profile both the authoritative raw
traceroute fields and the derived edge-observation fields:

```bash
cd /opt/tracer/TRACe-ExploRer-TRACER/backend-v2

set -a
source /etc/tracer/api.env
set +a

.venv/bin/python -m tracer_api.endpoint_identity_profile \
  --start now-24h \
  --end now \
  --profile-limit 5000 \
  --output /tmp/tracer-endpoint-identity-profile.json
```

The report measures, separately for source and destination:

- whether each raw identity field is mapped;
- document coverage for IP, host/FQDN, site, netsite, rcsite, and source MA;
- approximate unique values for each field;
- up to the requested number of distinct endpoint profiles;
- IP-to-alias collisions;
- host/site/netsite/rcsite many-to-many relationships;
- representative high-volume profiles;
- whether the derived observation stream has the corresponding endpoint fields;
- approximate trace coverage of each derived field.

Use this report to distinguish:

1. raw source metadata that is genuinely absent;
2. metadata present in `ps_trace-*` but not yet available in the derived stream;
3. aliases that are one-to-one versus many-to-many;
4. whether `site`, `netsite`, or `rcsite` is suitable as a stable site key.

The command is analysis-only. It does not write Elasticsearch data and does not
select a canonical site ID.
