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
GET /api/v2/sites?start=now-1h&q=Michigan
GET /api/v2/corridors?start=now-1h&src_site=MWT2&dest_site=BNL-ATLAS
GET /api/v2/endpoints?start=now-1h&direction=source
GET /api/v2/topology?start=now-24h&end=now&coverage=90
GET /api/v2/routes?start=now-1h&end=now&from_ip=192.0.2.1&to_ip=192.0.2.2
GET /api/v2/traces?start=now-1h&end=now&route_id=<canonical-route-id>
GET /api/v2/traces/<trace-id>
```

### Normalized site directory

`/api/v2/sites` groups measured endpoint profiles into operator-facing site
identities. It uses the same bundled CRIC perfSONAR host -> resource-centre data
model as `sand-ci/triage_dashboard`.

Identity precedence is explicit:

```text
CRIC host -> resource centre
raw rcsite
raw netsite
raw site
host/FQDN
IP
```

Every result includes `identity_source`, so a fallback is never presented as if
it were an authoritative CRIC/resource-centre match.

A site row includes:

```text
site_id
site_name
identity_source / identity_sources_seen
CRIC institute / description / country when available
source/destination trace counts
source/destination endpoint counts
hosts
IPs
netsites
raw sites / rcsites
IPv4/IPv6 availability
first/last seen
identity conflict count
```

Search `q` matches normalized IDs/names plus host, IP, netsite, raw site,
resource-centre, institution, and country values.

### Ordered site corridors

`/api/v2/corridors` discovers measured ordered site pairs:

```text
source site_id -> destination site_id
```

Use exact `site_id` values returned by `/api/v2/sites`:

```text
GET /api/v2/corridors?start=now-1h&src_site=MWT2&dest_site=BNL-ATLAS
```

Each corridor reports:

```text
normalized source/destination identity
approximate distinct trace count
distinct host-pair count
sample host pairs
IPv4/IPv6 availability
first/last seen
```

The aggregation scans at most 5,000 endpoint-pair profiles per request and reports
`scan_truncated` in diagnostics.

During the endpoint-metadata rollout, observations written before metadata was
enabled contain only IP identities. Those historical records may appear as
IP-fallback corridors and exact site filters cannot recover their missing site
metadata. This is temporary under the 48-hour observation retention and is
reported through identity provenance rather than silently assigning old IP-only
records to a site.

### Endpoint/site discovery

`/api/v2/endpoints` is the first site-to-site investigation API. It queries the
48-hour edge-observation stream and returns bounded endpoint profiles for either
the source or destination side.

Example:

```text
GET /api/v2/endpoints?start=now-1h&end=now&direction=source&q=Michigan&limit=25
```

Each returned profile is one endpoint IP. During metadata migrations, older
observations may contain only the IP while newer observations contain the
host/site aliases. The API collapses those historical variants by IP and prefers
the most complete metadata-bearing identity.

```text
ip
host
site
netsite
rcsite
trace_count
first_seen
last_seen
metadata_variants
historical_null_metadata
```

`historical_null_metadata=true` means the requested time range still includes
older observations written before endpoint metadata was available.
`metadata_variants` reports how many non-null identity combinations were seen
for that IP. These fields make rolling migrations visible without allowing an
older high-volume null bucket to hide newly available endpoint metadata.

The API deliberately reports `canonical_site_id: null`. Historical `site`,
newer `netsite`, and resource-centre identifiers are not collapsed yet. This
endpoint exists so production values can be compared before choosing the durable
site identity and frontend autocomplete model.

Search `q` matches IP, hostname, site, netsite, and rcsite fields. Requests scan
at most 1,000 distinct profiles and return at most 100. Results are ordered by
approximate distinct `source_trace_id` count, then stable identity fields.

Because the observation stream repeats endpoint metadata on each hop,
`trace_count` uses Elasticsearch cardinality and is explicitly approximate. It
is suitable for discovery/ranking, not accounting.

The normal topology path queries `tracer-edges-1m`. If `src`, `dest`, or `include_gaps=true` is requested, the API automatically queries `tracer-edge-observations` because those dimensions are intentionally not retained by the compact rollup.

The response always has the same node/edge graph contract regardless of the selected Elasticsearch source.

Topology-to-route-to-trace drill-down contract: [API_DRILLDOWN_CONTRACT.md](API_DRILLDOWN_CONTRACT.md)

The first drill-down stage, `/api/v2/routes`, is implemented against `tracer-edge-observations`. Route observation counts are distinct `source_trace_id` values rather than edge-document counts, and list pagination uses an opaque API cursor.

Relationship lookup requires `from_ip` and `to_ip` together. When those are supplied without `adjacency`, the endpoint defaults to `observed`.

The observation stream currently has 48-hour retention. Route responses therefore include explicit source/retention metadata; the longer-retention topology rollup remains independently usable beyond the route-drill-down window.

The second drill-down stage, `/api/v2/traces`, returns bounded trace summaries from the same observation stream. It accepts `route_id`, a selected `from_ip`/`to_ip` relationship, `src`, or `dest` as the required bounded selector and returns one summary per distinct `source_trace_id`.

The trace-detail stage, `/api/v2/traces/{trace_id}`, looks up the authoritative raw traceroute by exact Elasticsearch document ID in the configured raw index pattern. The response normalizes ordered TTL replies, ASNs, source-to-hop RTT values, and relationships. A TTL delta of 1 is observed adjacency, a positive delta greater than 1 is a gap, and a non-positive delta is anomalous. The API never fabricates missing routers and never invents a final last-hop-to-destination relationship for an incomplete trace.

The raw source remains authoritative, but its retention duration is not asserted by this API because raw `ps_trace-*` retention is managed outside the derived observation/rollup lifecycle.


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

The normal UI-oriented validation should use a one-hour fixed window inside the current 48-hour edge-observation retention period. If route aggregation is comfortably interactive at `limit=25` and pagination remains bounded, proceed to the `/api/v2/traces` implementation. Do not treat this benchmark as a reason to extend observation retention without separately measuring storage and operational impact.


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

For reproducible evidence, prefer fixed ISO timestamps inside the current 48-hour observation retention window:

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

For reproducible evidence, prefer fixed ISO timestamps inside the 48-hour edge-observation retention window.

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
