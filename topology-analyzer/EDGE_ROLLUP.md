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

The transform synchronizes on `event.ingested`, not the traceroute measurement `@timestamp`. The one-minute topology bucket still groups on `@timestamp`. This separation is required so a late-arriving or backfilled observation can be detected when it is indexed while still updating the historical minute in which the traceroute was measured.

The earlier `@timestamp` synchronization design was tested with a deliberately late minute. 6,431 newly inserted observed relationships with old measurement timestamps were present in `tracer-edge-observations`, but repeated transform triggers left the checkpoint unchanged and produced zero rollup documents for that minute.

## Benchmark

```bash
python -m tracer_topology.rollup_benchmark --start now-24h --end now
```

Compare `unique_observed_edges`, `rolled_observations`, and edge coverage with the raw topology analyzer. The rollup benchmark uses a composite aggregation over edge identity, so it does not require loading every minute bucket into Python.

## Retention

The initial production retention for `tracer-edges-1m` is 7 days. The transform definition encodes this as a time retention policy on the `minute` field.

For an existing transform, update the retention policy without recreating the transform:

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X POST "$TRACER_ES_URL/_transform/tracer-edges-1m/_update?pretty" \
  -d '{
    "retention_policy": {
      "time": {
        "field": "minute",
        "max_age": "7d"
      }
    }
  }'
```

Verify the transform definition after the update:

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  "$TRACER_ES_URL/_transform/tracer-edges-1m?pretty"
```

Retention deletion occurs as part of continuous transform checkpoint processing; this policy does not alter the raw `ps_trace-*` source.

