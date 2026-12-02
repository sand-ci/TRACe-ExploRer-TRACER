# TRACER API v2 drill-down contract

This document defines the API contract for drilling from topology to route examples and then to individual traceroutes.

Implementation status:

- `GET /api/v2/routes` — implemented (`sort=route_id` cursor listing; `sort=observations` ranking)
- `GET /api/v2/traces` — implemented
- `GET /api/v2/traces/{trace_id}` — implemented

## 1. Design goals

The drill-down API should let the UI move through three levels without exposing raw Elasticsearch responses:

```text
topology edge
    ->
route summaries that traversed that edge
    ->
individual traceroute records
```

The API should:

- preserve the v2 topology semantics for observed adjacencies and TTL gaps;
- keep raw `ps_trace-*` documents behind the API;
- use stable TRACER identifiers rather than Elasticsearch implementation details where possible;
- support bounded, paginated responses;
- preserve the original traceroute measurement time;
- make it explicit when information comes from the normalized observation stream versus raw traceroute data.

## 2. Existing topology endpoint

The existing endpoint remains:

```text
GET /api/v2/topology
```

Important request parameters:

```text
start
end
coverage
ipv6
src
dest
include_gaps
```

The response returns normalized nodes and edges.

A topology edge is identified by:

```text
source
target
```

and, when gap relationships are requested:

```text
adjacency
```

The UI should use the selected edge plus the current topology window as the starting point for route drill-down.

## 3. Route summaries

Implemented endpoint:

```text
GET /api/v2/routes
```

### 3.1 Purpose

Return route summaries that match a bounded time window and optional topology/filter criteria.

Primary use cases:

```text
selected topology edge -> routes that traversed that relationship
source/destination pair -> route variants
route search -> representative route summaries
```

### 3.2 Request parameters

Required:

```text
start
end
```

Optional:

```text
from_ip
to_ip
adjacency
src
dest
ipv6
route_id
limit
cursor
```

Semantics:

```text
from_ip + to_ip
    restrict to routes containing that normalized relationship

adjacency
    observed | gap | anomalous
    default: observed when from_ip/to_ip are supplied

src / dest
    restrict by traceroute source or destination metadata

ipv6
    true | false

route_id
    canonical v2 route identifier

limit
    bounded page size

cursor
    opaque continuation token supplied by the API
```

The API rejects an invalid cursor rather than interpreting it as a raw Elasticsearch `after_key`. The current route cursor is an opaque, versioned encoding of the internal composite continuation key and is only accepted by the route endpoint.

### 3.3 Route identity

The primary route identifier is:

```text
canonical_route_id
```

The API field name should be:

```text
route_id
```

The legacy producer identifier may also be returned as:

```text
legacy_route_sha1
```

The canonical v2 identifier remains authoritative because it incorporates:

```text
source
destination
ordered (TTL, hop IP) observations
```

### 3.4 Route summary response

Proposed response:

```json
{
  "window": {
    "start": "2026-11-29T13:00:00Z",
    "end": "2026-11-29T14:00:00Z"
  },
  "filters": {
    "from_ip": "192.0.2.1",
    "to_ip": "192.0.2.2",
    "adjacency": "observed",
    "src": null,
    "dest": null,
    "ipv6": false
  },
  "summary": {
    "returned_routes": 25
  },
  "routes": [
    {
      "route_id": "canonical-id",
      "legacy_route_sha1": "legacy-id",
      "src": "192.0.2.10",
      "dest": "192.0.2.99",
      "ipv6": false,
      "observations": 318,
      "first_seen": "2026-11-29T13:02:01Z",
      "last_seen": "2026-11-29T13:59:48Z",
      "representative_trace_id": "trace-id"
    }
  ],
  "next_cursor": "opaque-or-null"
}
```

### 3.5 Counting semantics

`observations` on a route summary means the number of distinct traceroute observations matching that canonical route in the requested window.

It must not mean the number of edge-observation documents, because one traceroute produces multiple normalized edge documents.

The implementation counts distinct `source_trace_id` values by grouping on canonical route ID plus source trace ID before constructing route summaries.

### 3.6 Representative trace

Each route summary may provide:

```text
representative_trace_id
```

This lets the UI open one concrete traceroute without issuing an additional route-to-trace lookup first.

The representative trace selection policy is deterministic: the most recent matching trace in the requested window is selected, with trace ID as the tie-breaker.

### 3.7 Route ordering and ranking

The default listing (`sort=route_id`) is paginated in canonical route-ID order
so cursors stay stable. That order is a hash order: **it is not a ranking**. A
client must not label the first row of a page, or the busiest row among loaded
pages, as the "top", "normal", or "#1" route.

For a ranking, request `sort=observations`. The API scans every
(route, trace) pair of the bounded selection up to 20,000 traces, ranks routes
by distinct-trace count, and returns:

```text
routes[].rank, routes[].share_of_scanned_traces
ranking.basis = distinct_traces
ranking.complete            false when the scan cap was reached
ranking.traces_scanned, ranking.routes_found, ranking.scan_limit
```

`cursor` is rejected with `sort=observations`, which also requires a bounded
selector (relationship, ASN transition, `src`/`dest`, `src_site`/`dest_site`, or
`route_id`). Every response echoes `ordering` to make the semantics explicit.

`src_site`/`dest_site` and the narrower `src_netsite`/`dest_netsite` are
accepted by `/routes` and `/traces`; see the backend README for site and netsite
resolution and the `site_resolution` response field.

## 4. Trace listing

Implemented endpoint:

```text
GET /api/v2/traces
```

### 4.1 Purpose

Return bounded trace summaries for:

- one canonical route;
- one selected topology relationship;
- one source/destination pair;
- or a combination of those filters.

### 4.2 Request parameters

Required:

```text
start
end
```

Optional:

```text
route_id
from_ip
to_ip
adjacency
src
dest
ipv6
limit
cursor
```

For route drill-down, the normal request is:

```text
GET /api/v2/traces?start=...&end=...&route_id=...
```

### 4.3 Trace summary response

Proposed response:

```json
{
  "window": {
    "start": "2026-11-29T13:00:00Z",
    "end": "2026-11-29T14:00:00Z"
  },
  "summary": {
    "returned_traces": 50
  },
  "traces": [
    {
      "trace_id": "raw-trace-id",
      "timestamp": "2026-11-29T13:59:48Z",
      "route_id": "canonical-id",
      "legacy_route_sha1": "legacy-id",
      "src": "192.0.2.10",
      "dest": "192.0.2.99",
      "ipv6": false,
      "destination_reached": true
    }
  ],
  "next_cursor": "opaque-or-null"
}
```

The implemented list endpoint does not return full hop arrays. It groups the observation stream by `source_trace_id`, returns one summary per traceroute, and uses an opaque versioned cursor for bounded pagination.

At least one bounded selector is required:

```text
route_id
from_ip + to_ip
src
dest
```

When `from_ip` and `to_ip` are supplied without `adjacency`, the endpoint defaults to `observed`.

Like route summaries, trace listing is bounded by the `tracer-edge-observations` retention window (target 10 days; the effective value is read from the data stream lifecycle).

## 5. Individual trace detail

Implemented endpoint:

```text
GET /api/v2/traces/{trace_id}
```

This endpoint returns the individual traceroute needed for route/path inspection.

The implementation queries the configured raw `ps_trace-*` source by exact Elasticsearch document ID. `source_trace_id` in the observation stream is derived from this raw document ID, so no route identifier has to exist in the raw record.

The raw source is authoritative. The public response identifies the configured raw source pattern but does not expose the matched Elasticsearch backing index.

Proposed response:

```json
{
  "trace_id": "raw-trace-id",
  "timestamp": "2026-11-29T13:59:48Z",
  "route_id": "canonical-id",
  "legacy_route_sha1": "legacy-id",
  "src": "192.0.2.10",
  "dest": "192.0.2.99",
  "ipv6": false,
  "destination_reached": true,
  "hops": [
    {
      "ttl": 1,
      "ip": "192.0.2.1",
      "asn": 64500,
      "rtt_ms": 1.2
    },
    {
      "ttl": 2,
      "ip": "192.0.2.2",
      "asn": 64500,
      "rtt_ms": 2.1
    }
  ],
  "relationships": [
    {
      "from_ip": "192.0.2.10",
      "to_ip": "192.0.2.1",
      "from_ttl": 0,
      "to_ttl": 1,
      "ttl_delta": 1,
      "adjacency": "observed",
      "missing_hops": 0
    }
  ]
}
```

## 6. Trace-detail semantics

The API must preserve the same topology rules as the analyzer and edge extractor.

### Source

The source is conceptual TTL 0.

### Observed adjacency

```text
ttl_delta == 1
```

### Gap

```text
ttl_delta > 1
missing_hops = ttl_delta - 1
```

A gap relationship must not be rendered as a normal physical edge.

### Anomalous sequence

```text
ttl_delta <= 0
```

### Incomplete trace

The API does not invent a last-hop-to-destination relationship when the destination was not actually reached. Relationships are constructed only between the conceptual source at TTL 0 and observed replies, and between consecutive observed replies.

### RTT

`rtt_ms` is source-to-hop traceroute RTT.

It must not be described as per-link latency.

### Raw-array normalization

The detail endpoint preserves only positions for which both a hop IP and TTL are known. If optional ASN or RTT arrays are shorter, the missing values are returned as `null`. Invalid/non-finite RTT values are returned as `null`.

A missing raw trace returns 404. If the same raw document ID appears in more than one index matched by the configured wildcard, the API returns 409 instead of selecting one arbitrarily.

## 7. Data-source strategy

The planned implementation uses the normalized observation stream as an index into route/trace identity and raw `ps_trace-*` as the authoritative trace-detail source.

Conceptually:

```text
/api/v2/routes
    query tracer-edge-observations
    group by canonical_route_id
    count distinct source_trace_id

/api/v2/traces?route_id=...
    query tracer-edge-observations
    group by source_trace_id
    return compact trace summaries

/api/v2/traces/{trace_id}
    fetch the raw ps_trace-* record
    normalize it into the public API contract
```

This avoids requiring `canonical_route_id` to exist in the raw source indices.

## 8. Pagination

Both list endpoints must use bounded pagination.

The public API should expose only:

```text
limit
cursor
```

The cursor must be opaque to clients.

Do not expose raw Elasticsearch scroll IDs, PIT IDs, or composite `after_key` structures as a stable public contract.

Initial default/max values should be chosen during implementation and benchmarked against real data.

## 9. Error behavior

Planned behavior:

```text
400
    invalid filter combination or malformed cursor

404
    requested trace_id does not exist in the requested/available raw data

422
    FastAPI parameter validation failure

503
    required Elasticsearch source is unavailable
```

Empty valid searches return HTTP 200 with an empty list.

## 10. Frontend drill-down flow

The intended UI flow is:

```text
1. user selects topology edge

2. frontend calls /api/v2/routes
   with current time window + from_ip/to_ip

3. route panel displays:
   source
   destination
   route observation count
   first/last seen
   route identity

4. user selects route

5. frontend calls /api/v2/traces
   with route_id + current time window

6. user selects trace

7. frontend calls /api/v2/traces/{trace_id}

8. trace detail renders ordered TTL responses,
   gaps, RTTs, ASNs, and destination status
```

## 11. Retention and implementation gate

The implemented route endpoint uses the normalized observation stream, which has a bounded retention (target 10 days).

Every route response identifies:

```text
source.name = edge_observations
source.retention = <effective retention, e.g. 240h>
source.historical_completeness = bounded_by_retention
```

This makes the drill-down limitation explicit instead of implying route completeness across the longer topology-rollup history.

The topology endpoint remains independently usable from long-retention rollups.

The trace-list stage is now implemented from the observation stream and remains bounded by its retention.

The trace-detail stage now uses the authoritative raw source by exact document ID and preserves TTL gaps and incomplete-trace semantics.

The raw source retention duration is intentionally not hard-coded in the API contract because it is managed independently of the observation stream and seven-day topology rollup lifecycle. Production validation should use recent trace IDs returned by the trace-list endpoint.
