# TRACER v2 one-hour production operational baseline

![TRACER v2 production baseline](branding/tracer-v2-operational-baseline.svg)

Date: 2026-11-29  
Host: `umansb.aglt2.org`

This document records the first steady-state production baseline after enabling the checkpointed systemd edge worker, the continuous one-minute Elasticsearch transform, and the FastAPI v2 topology service.

## Worker stability

The systemd timer remained enabled and active. Over approximately 59.5 minutes of worker journal output:

```text
worker executions       56
edge observations       371,410
duplicates                    0
bulk errors                    0
```

The observed production rate was approximately:

```text
374,000 edge observations/hour
8.98M edge observations/day
```

At the 19:43:06Z snapshot:

```text
worker watermark       2026-11-29T19:40:31.436118Z
wall clock             2026-11-29T19:43:06Z
watermark lag          ~155 seconds
configured safety lag  120 seconds
```

The difference beyond the configured safety lag is consistent with the approximately one-minute timer cadence and short processing time. The worker remained caught up rather than accumulating backlog.

## Exact Elasticsearch storage snapshot

Observation backing indices:

```text
.ds-tracer-edge-observations-2026.11.29-000002
  docs                  557,656
  primary bytes     151,316,891
  total bytes       302,595,898

.ds-tracer-edge-observations-2026.11.29-000001
  docs                  366,673
  primary bytes      95,341,891
  total bytes       190,683,782
```

Current active backing-index density:

```text
~271 primary bytes/document
~543 replicated bytes/document
```

At the measured 8.98M documents/day rate this projects to approximately:

```text
2.27 GiB/day primary
4.54 GiB/day replicated
```

With the current 48-hour observation retention:

```text
~4.5 GiB primary
~9.1 GiB replicated
```

One-minute rollup snapshot:

```text
tracer-edges-1m
  docs              249,275
  primary bytes  40,975,945
  total bytes    80,165,346
```

Density:

```text
~164 primary bytes/document
~322 replicated bytes/document
```

Using the observed rollup growth rate of approximately 2.41M documents/day:

```text
~0.37 GiB/day primary
~0.72 GiB/day replicated
```

With the current seven-day rollup retention:

```text
~2.6 GiB primary
~5.0 GiB replicated
```

The combined steady-state derived-data estimate is therefore approximately 14 GiB replicated.

## Transform health

The production `tracer-edges-1m` transform remained:

```text
state             started
health            green
index_failures    0
search_failures   0
```

During the earlier 19:43Z snapshot it had advanced to checkpoint 66 after processing 600,734 documents and indexing 192,251 transform documents.

## One-hour topology API benchmark

Fixed end:

```text
2026-11-29T19:40:00Z
```

Results:

```text
coverage  latency   response bytes  returned edges  returned nodes  actual
90%       0.423 s       312,377          1,831           1,113      90.001%
95%       0.391 s       439,697          2,677           1,311      95.000%
99%       0.315 s       685,992          4,390           1,530      99.001%
100%      0.329 s       913,582          5,981           1,680     100.000%
```

The 90% overview retains 90% of observations while reducing the graph from 5,981 to 1,831 edges, a reduction of about 69%.

These are individual benchmark requests, not a latency distribution. The fact that the 100% request was faster than the 90% request should not be interpreted as an inherent performance relationship.

## Host load

At 14:46 Eastern:

```text
load average          0.08 0.08 0.02
memory total          7.5 GiB
memory available      4.6 GiB
swap used             52 MiB
CPU idle              96-100%
I/O wait              0%
```

No meaningful host-resource pressure was observed from the continuous worker/API workload.

## Architecture conclusions

This baseline supports keeping the current two-stage production design:

```text
ps_trace-*
  -> tracer-edge-observations
  -> tracer-edges-1m
  -> FastAPI
```

Storage cost is modest relative to the diagnostic and filtering value of the normalized observation stream. There is no current evidence that direct raw-trace-to-rollup aggregation is needed.

Current retention remains reasonable:

```text
tracer-edge-observations   48 hours
tracer-edges-1m             7 days
```

The 90% topology overview remains the recommended UI default.

There is not yet evidence that 15-minute or one-hour rollup tiers are required. That decision should wait for a fully populated 24-hour production rollup benchmark.

## Monitoring gap identified

The production baseline exposed one observability gap: the worker reported successful bulk writes, duplicates, and errors, but did not expose source records rejected before bulk indexing.

The observability hardening work adds:

```text
records_seen
records_accepted
records_skipped
hop_observations_emitted
skipped_hops
skip_reasons
run_started_at
completed_at
elapsed_seconds
window_seconds
watermark_lag_seconds
```

These metrics make it possible to distinguish healthy zero-error indexing from silent source-record rejection and to alert on growing ingest lag.


## Live drill-down production validation

After deploying the raw trace-detail endpoint and PR #107 validator to `umansb`, the complete backend drill-down chain passed against live production data.

Validation window:

```text
start       now-1h
end         now
coverage    90%
edge rank   1
```

Topology stage:

```text
resolution             rollup_1m
coverage actual        90.006%
total observations     291,006
returned observations  261,924
total edges              5,866
returned edges           1,838
returned nodes           1,123
latency                 0.401 s
response size          313,946 bytes
```

Selected topology relationship:

```text
2001:630:0:10::1a -> 2001:630:0:10::1e1
observations  1,706
adjacency     observed
```

Route stage:

```text
returned routes         25
cursor present          yes
latency                 0.222 s
response size          10,286 bytes
```

Selected canonical route:

```text
route_id     0463e51aafc779236cecb785f036b23a542e3f4c9508f3adcfa7ce4c93ca6b59
legacy_sha1  ebf38d0cb2cccb688e2ee1a08909416572816a2a
src          2001:630:40:ef:0:0:0:7b
dest         2001:720:420:c003:0:0:0:3
ipv6         true
observations 6
```

Trace-list stage:

```text
returned traces         6
cursor present          no
latency                 0.102 s
response size           2,448 bytes
```

Selected trace:

```text
trace_id             b310785f-67e1-4e38-9e7c-e2f3731f3338
timestamp            2026-11-29T21:47:05.605030551Z
destination_reached  false
```

Raw-detail stage:

```text
latency                 0.406 s
response size           3,089 bytes
hop replies             13
relationships           13
gap relationships        1
anomalous relationships  0
raw source              ps_trace-*
authoritative           true
```

All validator checks passed:

```text
trace_id_consistency             passed
route_id_consistency             passed
raw_source_authoritative         passed
relationship_semantics           passed
relationship_count               passed
rtt_values                       passed
incomplete_trace_destination     passed
```

This is the first production proof that the complete TRACER v2 drill-down chain preserves the required gap and incomplete-trace semantics against a real raw traceroute.

The raw detail request was slower than the selected route and trace-list requests in this sample, but it remained sub-second. This is a single production sample, not a latency distribution or SLO.


## ASN overview production validation

After deploying PR #111 and the PR #112 validator to `umansb`, the live ASN overview and drill-down chain passed against production data.

Validation window:

```text
start       now-1h
end         now
coverage    90%
edge rank   1
```

Router topology for the same window:

```text
resolution             rollup_1m
coverage actual        90.005%
total observations     291,412
returned observations  262,285
total edges              5,799
returned edges           1,830
returned nodes           1,112
latency                 0.446 s
response size          312,051 bytes
```

ASN topology:

```text
resolution             asn_observations
coverage actual        90.220%
total observations      50,849
returned observations   45,876
total edges                 252
returned edges               86
returned nodes               52
latency                 0.277 s
response size           12,327 bytes
```

Structural reduction relative to the router topology:

```text
nodes ratio             0.0468
edges ratio             0.0470
node reduction          95.32%
edge reduction          95.30%
```

Selected observed inter-AS transition:

```text
AS20965 -> AS2200
observations  3,510
adjacency     observed
```

Route stage:

```text
returned routes         25
cursor present          yes
latency                 0.182 s
response size          10,345 bytes
```

Selected canonical route:

```text
route_id     0030ef2935361bd385e0991fb565e532cafc3c050e9da2e639e8c471dc34c4b8
legacy_sha1  e200bc4829b80dcd3a41524060c56fbce243534e
src          2607:f8f0:c11:700b:0:0:0:60
dest         2001:660:5009:9:193:48:99:76
ipv6         true
observations 6
```

Trace stage:

```text
returned traces         6
cursor present          no
latency                 0.057 s
response size           2,484 bytes
```

Selected trace:

```text
trace_id             835013ed-7ce8-42a7-ab92-24b298b8611f
timestamp            2026-11-29T22:28:11.182079843Z
destination_reached  true
```

Raw-detail stage:

```text
latency                  0.187 s
response size            3,942 bytes
hop replies                 17
relationships               17
gap relationships            1
anomalous relationships      0
raw source              ps_trace-*
authoritative           true
```

All validator checks passed:

```text
asn_resolution                  passed
observed_asn_semantics          passed
inter_as_transition             passed
asn_graph_is_smaller            passed
route_filter_consistency        passed
trace_id_consistency            passed
route_id_consistency            passed
raw_source_authoritative        passed
relationship_semantics          passed
relationship_count              passed
rtt_values                      passed
```

This validates the ASN overview as a materially smaller structural entry point while preserving drill-down into real canonical routes, traces, and authoritative raw traceroute semantics.
