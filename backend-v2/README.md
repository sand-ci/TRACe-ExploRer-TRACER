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
GET /api/v2/topology?start=now-24h&end=now&coverage=90
GET /api/v2/routes?start=now-1h&end=now&from_ip=192.0.2.1&to_ip=192.0.2.2
```

The normal topology path queries `tracer-edges-1m`. If `src`, `dest`, or `include_gaps=true` is requested, the API automatically queries `tracer-edge-observations` because those dimensions are intentionally not retained by the compact rollup.

The response always has the same node/edge graph contract regardless of the selected Elasticsearch source.

Topology-to-route-to-trace drill-down contract: [API_DRILLDOWN_CONTRACT.md](API_DRILLDOWN_CONTRACT.md)

The first drill-down stage, `/api/v2/routes`, is implemented against `tracer-edge-observations`. Route observation counts are distinct `source_trace_id` values rather than edge-document counts, and list pagination uses an opaque API cursor.

Relationship lookup requires `from_ip` and `to_ip` together. When those are supplied without `adjacency`, the endpoint defaults to `observed`.

The observation stream currently has 48-hour retention. Route responses therefore include explicit source/retention metadata; the longer-retention topology rollup remains independently usable beyond the route-drill-down window.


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
