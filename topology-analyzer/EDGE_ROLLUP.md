# One-minute edge rollup

This stage assumes PR 55's `tracer-edge-observations` data stream exists.

Elasticsearch continuous transforms support pivot grouping by date histogram and terms, with cardinality and metric aggregations. The transform in this directory aggregates only `adjacency=observed` records into one-minute edge summaries.

## Install the destination template

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/_index_template/tracer-edges-1m" \
  --data-binary @elasticsearch/tracer-edges-1m-template.json
```

## Create and start the transform

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/_transform/tracer-edges-1m" \
  --data-binary @elasticsearch/tracer-edges-1m-transform.json

curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -X POST "$TRACER_ES_URL/_transform/tracer-edges-1m/_start"
```

For an initial backfill, create the transform after loading edge observations. It will process existing records and then continue with a one-minute frequency and 60-second synchronization delay.

## Benchmark

```bash
python -m tracer_topology.rollup_benchmark --start now-24h --end now
```

Compare `unique_observed_edges`, `rolled_observations`, and edge coverage with the raw topology analyzer. The rollup benchmark uses a composite aggregation over edge identity, so it does not require loading every minute bucket into Python.
