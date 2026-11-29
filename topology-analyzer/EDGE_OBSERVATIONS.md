# Edge observation data stream

The edge extractor normalizes raw traceroutes into one document per source-to-first-hop or hop-to-hop relationship.

## Install the template

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/_index_template/tracer-edge-observations" \
  --data-binary @elasticsearch/tracer-edge-observations-template.json
```

The first bulk write to `tracer-edge-observations` will create the data stream automatically.

## Backfill one hour

```bash
tracer-edge-extract \
  --start now-1h \
  --end now \
  --target tracer-edge-observations
```

Documents use deterministic IDs and the bulk operation uses `create`, so rerunning the same backfill counts existing documents as duplicates instead of silently replacing them.

Only `ttl_delta == 1` is labeled `adjacency=observed`. Skipped TTLs are `gap`; non-monotonic TTL relationships are `anomalous`.


## Measurement time and ingestion time

Each edge-observation document carries two timestamps with different meanings:

```text
@timestamp      traceroute measurement time
event.ingested  time the edge observation was created by TRACER
```

The original measurement time remains authoritative for topology bucketing and historical queries. The ingestion timestamp exists so continuous Elasticsearch transforms can detect late-arriving or backfilled observations even when their measurement time is older than the current transform checkpoint.

All edges emitted from one source trace share the same `event.ingested` value. Deterministic document IDs do not include the ingestion timestamp, so backfill idempotency is unchanged.

## Retention

The production observation stream is intentionally short-lived. The initial production target is 48 hours so filtered troubleshooting and transform input remain available without retaining a second long-term copy of raw traceroute data.

Apply the lifecycle to the existing data stream:

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/_data_stream/tracer-edge-observations/_lifecycle?pretty" \
  --data-binary @elasticsearch/tracer-edge-observations-lifecycle.json
```

Verify it:

```bash
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  "$TRACER_ES_URL/_data_stream/tracer-edge-observations/_lifecycle?pretty"
```

This lifecycle applies to the data stream and its backing indices. The raw `ps_trace-*` indices remain authoritative.

