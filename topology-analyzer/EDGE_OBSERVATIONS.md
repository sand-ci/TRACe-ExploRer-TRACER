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
