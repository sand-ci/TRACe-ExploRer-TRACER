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

## Endpoint and site metadata

The observation stream preserves endpoint identity metadata from the raw traceroute
when present:

```text
src_host / dest_host
src_site / dest_site
src_netsite / dest_netsite
src_rcsite / dest_rcsite
measurement_agent   (raw MA)
```

These are preserved as independent keyword fields. The extractor intentionally
does not yet collapse historical `site`, newer `netsite`, and CRIC/resource-centre
identifiers into one canonical site ID. Site normalization belongs in the
site-discovery/API layer where real production values can be compared.

Empty values are omitted rather than indexed as meaningful identifiers.


## Measurement time and ingestion time

Each edge-observation document carries two timestamps with different meanings:

```text
@timestamp      traceroute measurement time
event.ingested  time the edge observation was created by TRACER
```

The original measurement time remains authoritative for topology bucketing and historical queries. The ingestion timestamp exists so continuous Elasticsearch transforms can detect late-arriving or backfilled observations even when their measurement time is older than the current transform checkpoint.

All edges emitted from one source trace share the same `event.ingested` value. Deterministic document IDs do not include the ingestion timestamp, so backfill idempotency is unchanged.

## Retention

The observation stream is bounded so filtered troubleshooting and transform input remain available without retaining a second long-term copy of raw traceroute data. The production target is **10 days** (initially 48 hours): long enough for a ps-triage finding's 7-day baseline plus its 48-hour analysis window. At about 12.5 M observations a day that is roughly 24 GB of primary storage (about 48 GB with one replica).

The API reads the effective retention from the data stream lifecycle at runtime (cached for 10 minutes) and reports it in every `retention` field, together with `evidence_from` while a longer retention is still filling, so changing the lifecycle needs no code change or deploy.

Changing the lifecycle requires the `manage_data_stream_lifecycle` index privilege on `tracer-edge-observations`. None of the least-privilege TRACER runtime roles (`deploy/capsrv3/elasticsearch-roles/`) has it; use an administrative identity.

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

## Continuous extraction worker

`tracer-edge-worker` is the scheduler-safe production entry point for continuous extraction.

It checkpoints the raw source by `ingest_timestamp`, not traceroute measurement `@timestamp`. A 24-hour production sample contained 894,526 traces and all 894,526 had `ingest_timestamp`, `created_at`, and `@timestamp` populated.

The worker is intentionally one-shot rather than a permanent daemon:

```text
load durable watermark
        |
        v
choose bounded ingest_timestamp interval
        |
        v
record interval + current target backing index as in-progress
        |
        v
extract/write normalized observations
        |
        +-- errors --> leave checkpoint unchanged
        |
        v
advance watermark atomically
```

The default safety delay is 120 seconds and the default maximum interval is 300 seconds. These are operational defaults, not topology semantics.

### First run

Initialize from a known raw-ingestion boundary:

```bash
tracer-edge-worker \
  --initial-start 2026-11-29T18:00:00Z
```

`--initial-start` refers to raw `ingest_timestamp`, not traceroute `@timestamp`.

The default state path is:

```text
/var/lib/tracer/tracer-edge-worker.json
```

Override it with `--state-file` or `TRACER_EDGE_STATE_FILE`.

### Scheduling

A systemd timer or cron job can invoke the worker once per minute. Multiple overlapping invocations are prevented with a file lock.

A successful run advances the watermark only after all bulk writes complete without non-409 errors. Elasticsearch 409 create conflicts remain harmless duplicates.

### Rollover safety

Before writing an interval, the worker records the current concrete backing index of `tracer-edge-observations`.

If a run fails after writing some documents, the same interval is retried. If the data stream rolls over before that retry, the worker refuses automatic replay because deterministic document IDs do not deduplicate across backing-index generations.

That failure requires operator reconciliation instead of risking duplicate logical observations across backing indices.

### Production worker validation

The checkpointed worker was validated end-to-end on 2026-11-29 with two consecutive one-minute raw-ingest windows.

The durable state advanced exactly:

```text
18:15 -> 18:16 -> 18:17 UTC
```

Both worker runs completed with zero errors and left `in_progress=null`.

For measurement minute `2026-11-29T18:16:00Z -> 18:17:00Z`:

```text
raw traces                  638
raw hop observations      6,213
edge-observation docs     6,213
observed adjacencies      5,475
unique observed edges     1,712
coverage 50/75/90/95/99  228 / 605 / 1,165 / 1,439 / 1,658
```

The production one-minute transform rolled exactly 5,475 observed relationships into 1,712 unique edges with the same coverage thresholds. FastAPI returned 1,165 edges at 90.009% actual coverage for the same minute.

This validates the full path:

```text
ps_trace-*
  -> ingest_timestamp checkpoint
  -> tracer-edge-worker
  -> tracer-edge-observations
  -> event.ingested transform sync
  -> tracer-edges-1m
  -> FastAPI
```

Managed deployment files are under `deploy/systemd/`.

### Worker observability

Each worker run reports extraction, indexing, runtime, and lag metrics in its JSON journal output:

```text
records_seen
records_accepted
records_skipped
hop_observations_emitted
skipped_hops
skip_reasons

created
duplicates
errors
error_samples

run_started_at
completed_at
elapsed_seconds
window_seconds
safety_delay_seconds
watermark_lag_seconds
```

`records_skipped` counts raw source records that cannot produce edge observations under the same validation rules used by the extractor. `skip_reasons` records the reason without changing extraction semantics. An empty-string destination remains accepted; a missing/null destination is reported as `missing_dest`.

`watermark_lag_seconds` is measured from worker completion time to the processed raw-ingest watermark. It therefore includes the configured safety delay plus normal timer/processing overhead.

The first steady-state production baseline is recorded in [TRACER v2 one-hour production operational baseline](../docs/TRACER_V2_OPERATIONAL_BASELINE_2026-11-29.md).



## Endpoint-metadata mapping migration

The observation data stream uses `dynamic: strict`, so production must add the
new endpoint fields to Elasticsearch **before** deploying an extractor that emits
them.

Apply both steps:

```bash
# 1. Future backing indices
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/_index_template/tracer-edge-observations" \
  --data-binary @elasticsearch/tracer-edge-observations-template.json

# 2. Existing backing indices / current write index
curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/tracer-edge-observations/_mapping" \
  --data-binary @elasticsearch/tracer-edge-observations-endpoint-mapping.json
```

The mapping update only adds new keyword fields; it does not rewrite existing
documents. Existing observations therefore remain valid but have no endpoint
metadata unless they were created after this extractor change or were explicitly
backfilled.

The extractor checks the current data-stream write index mapping at runtime.
Until all endpoint fields are present, it continues writing the existing
IP/topology-only document shape and reports
`endpoint_metadata_enabled: false`. Once the live mapping is present, the same
worker automatically begins preserving endpoint metadata and reports
`endpoint_metadata_enabled: true`. This prevents a normal deployment from
breaking the strict-mapped production stream if code is updated before the
mapping migration is applied.
