# TRACER v2 production cutover runbook

This runbook describes the production migration from the existing edge-observation/rollup deployment to the validated PR #63 timestamp model.

The goal is to move safely from:

```text
tracer-edge-observations
  documents without event.ingested

tracer-edges-1m transform
  sync field: @timestamp
```

to:

```text
tracer-edge-observations
  new documents include event.ingested

tracer-edges-1m transform
  sync field: event.ingested
  topology bucket field: @timestamp
```

The raw `ps_trace-*` indices remain authoritative throughout the migration.

## 1. Preconditions

Do not begin the cutover until all required privileges are confirmed.

Required cluster privileges:

```text
manage_transform
manage_index_templates
```

Required source privileges:

```text
ps_trace-*:
  read
  view_index_metadata
```

Required observation-stream privileges:

```text
tracer-edge-observations*:
  create_doc
  create_index
  read
  view_index_metadata
  monitor
  manage
  delete
  manage_data_stream_lifecycle
```

Required rollup privileges:

```text
tracer-edges-*:
  create_index
  index
  read
  view_index_metadata
  manage
  delete
  monitor
```

Verify the complete set before changing production resources.

## 2. Record the current production state

Capture the current transform definition and statistics:

```bash
curl -s -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  "$TRACER_ES_URL/_transform/tracer-edges-1m?pretty"

curl -s -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  "$TRACER_ES_URL/_transform/tracer-edges-1m/_stats?pretty"
```

Capture the current data stream and backing indices:

```bash
curl -s -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  "$TRACER_ES_URL/_data_stream/tracer-edge-observations?pretty"
```

Record:

```text
current transform checkpoint
current transform time upper bound
current backing index names
current observation count
current rollup count
```

Do not rely on memory for these values. Save the command output with the cutover notes.

## 3. Install the PR #63 observation template

From the merged repository:

```bash
cd /root/ansible/playbooks/TRACe-ExploRer-TRACER/topology-analyzer

curl -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -H 'Content-Type: application/json' \
  -X PUT "$TRACER_ES_URL/_index_template/tracer-edge-observations?pretty" \
  --data-binary @elasticsearch/tracer-edge-observations-template.json
```

The template must contain:

```text
@timestamp       date
event.ingested   date
```

Updating the index template does not retroactively change existing backing indices.

## 4. Roll over the observation data stream

Roll over `tracer-edge-observations` so newly indexed documents land in a backing index created from the updated template.

Use the standard data-stream rollover operation supported by the deployed Elasticsearch version.

After rollover, verify the new write backing index and confirm that its mapping includes:

```text
event.ingested
```

Do not continue until this is confirmed.

## 5. Establish the cutover boundary

Record a UTC timestamp immediately after the new write backing index is active.

Call it:

```text
CUTOVER
```

The purpose of this boundary is to distinguish:

```text
pre-CUTOVER observations:
  may lack event.ingested

post-CUTOVER observations:
  must include event.ingested
```

No production validation should assume historical observation documents have the new field.

## 6. Stop the old transform

Stop the existing transform and verify that its state becomes `stopped` before deletion or recreation:

```bash
curl -s -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  -X POST "$TRACER_ES_URL/_transform/tracer-edges-1m/_stop?pretty"

curl -s -u "$TRACER_ES_USER:$TRACER_ES_PASSWORD" \
  "$TRACER_ES_URL/_transform/tracer-edges-1m/_stats?pretty"
```

Do not delete the transform while it is still running.

## 7. Preserve the existing rollup until validation is complete

Do not immediately delete the existing `tracer-edges-1m` data.

The old rollup is useful as a recovery/reference point during migration.

If a separate temporary destination is practical, prefer validating the corrected transform against a temporary rollup destination first.

Only replace or delete the production destination after the corrected path has been validated.

## 8. Create the corrected transform

Use the merged transform definition:

```text
sync field: event.ingested
delay: 60s
minute bucket: @timestamp
```

The transform must continue to include only:

```text
adjacency = observed
```

The cutover must not change topology semantics.

## 9. Reconcile the cutover window

Because pre-cutover observation documents may lack `event.ingested`, do not expect the corrected transform to discover them through continuous synchronization.

Use raw `ps_trace-*` as the authoritative source for a bounded reconciliation window around `CUTOVER`.

Recommended approach:

```text
1. choose a bounded window beginning before CUTOVER
2. run tracer-topology over the raw source
3. run tracer-edge-extract for the same window
4. deterministic create-only IDs make already-existing observations duplicates
5. newly written observations receive event.ingested
6. run/schedule the corrected transform
7. compare raw, observation, and rollup results
```

Do not use an unbounded historical backfill during cutover.

## 10. Required validation

For at least one aligned minute after cutover, compare:

```text
raw analyzer:
  hop_observations
  unique_observed_edges
  coverage 50/75/90/95/99

observation stream:
  adjacency=observed document count

rollup:
  rolled_observations
  unique_observed_edges
  coverage 50/75/90/95/99
```

Success requires:

```text
raw unique_observed_edges == rollup unique_observed_edges

observation observed-count == rollup rolled_observations

raw coverage thresholds == rollup coverage thresholds
```

Also verify the transform:

```text
state = started
health = green
checkpoint advances
index_failures = 0
search_failures = 0
```

## 11. Late-arrival validation

Repeat the validated PR #63 experiment with a historical minute that is absent from the corrected rollup:

```text
1. verify historical rollup bucket count is zero
2. extract the old raw minute now
3. confirm event.ingested is current while @timestamp remains historical
4. schedule the transform
5. verify the historical minute appears
6. compare edge identity, observation count, and coverage to the raw analyzer
```

This is the production proof that the migrated transform retains the late-arrival behavior already demonstrated in the isolated test stream.

## 12. Rollback

If any validation fails:

```text
1. stop the corrected transform
2. do not delete raw or observation data
3. retain the existing/previous rollup for reference
4. restore the previous transform definition if necessary
5. investigate using raw ps_trace-* as the source of truth
```

Do not try to repair incorrect topology by manually editing rollup documents.

## 13. Cleanup after successful validation

Only after the corrected production path is validated:

```text
- remove temporary validation transforms/indices
- remove tracer-edge-observations-ingest-test
- remove its temporary index template
- confirm production transform is green
- confirm production API reads the intended rollup index
```

If lifecycle management is enabled, configure the approved retention policy before enabling indefinite continuous ingestion.

## 14. Post-cutover checks

After production migration:

```text
- run /api/v2/status
- run a fixed aligned /api/v2/topology query
- compare API summary to rollup benchmark
- record transform checkpoint/statistics
- record observation and rollup storage usage
- record query latency
```

These measurements feed the architecture decision gate between retaining the two-stage observation/transform design and moving to direct raw-to-minute aggregation.
