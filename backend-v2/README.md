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
```

The normal topology path queries `tracer-edges-1m`. If `src`, `dest`, or `include_gaps=true` is requested, the API automatically queries `tracer-edge-observations` because those dimensions are intentionally not retained by the compact rollup.

The response always has the same node/edge graph contract regardless of the selected Elasticsearch source.

Planned topology-to-route-to-trace drill-down contract: [API_DRILLDOWN_CONTRACT.md](API_DRILLDOWN_CONTRACT.md)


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
