# TRACER topology analyzer

Standalone proof-of-concept for measuring how raw traceroutes collapse into a router/edge topology before building the TRACER v2 API and UI.

## Design goals

- Stream records from Elasticsearch instead of materializing a time window in application memory.
- Use Point-in-Time plus `search_after` pagination.
- Keep memory proportional to unique nodes and edges, not raw trace count.
- Treat only consecutive TTL responses as observed adjacency.
- Represent skipped TTLs separately as gap relationships.
- Preserve loops and repeated router observations.
- Keep raw source-to-hop RTT semantics; do not interpret adjacent RTT differences as link latency.
- Compare the legacy `route-sha1` with a v2 canonical route identity that also includes source, destination, TTLs, and hop IPs.

## Requirements

Python 3.12+ and network access to the Elasticsearch 9.x cluster.

Install in an isolated virtual environment:

```bash
cd topology-analyzer
python -m venv .venv
. .venv/bin/activate
python -m pip install -e .
```

## Configuration

Prefer an Elasticsearch API key for production use:

```bash
export TRACER_ES_URL='https://elasticsearch.example'
export TRACER_ES_INDEX='ps_trace-*'
export TRACER_ES_API_KEY='...'
export TRACER_ES_VERIFY_CERTS=true
```

Basic authentication is supported for testing:

```bash
export TRACER_ES_USER='username'
export TRACER_ES_PASSWORD='...'
```

Do not commit credentials.

If the cluster uses a private CA:

```bash
export TRACER_ES_CA_CERTS='/path/to/ca.crt'
```

## Run a one-hour analysis

```bash
tracer-topology \
  --start now-1h \
  --end now \
  --output reports/topology-1h.json
```

IPv4/IPv6 and endpoint filtering are available:

```bash
tracer-topology --start now-1h --ipv6
tracer-topology --start now-1h --src 2001:db8::1 --dest 2001:db8::2
```

The command prints a compact summary and writes the full JSON report.

## Primary measurements

The report includes:

- raw trace count
- hop observation count
- unique legacy `route-sha1`
- unique v2 canonical routes
- unique responding/source/destination nodes
- unique observed TTL-adjacent edges
- unique gap relationships
- unique ASN transitions
- route and topology compression ratios
- how many top edges/routes are required to cover 50%, 75%, 90%, 95%, and 99% of observations
- most frequent edges, gaps, and ASN transitions

The first benchmark should use the same 1-hour period used for the earlier route-cardinality experiment. The most important result is:

```text
hop_observations / unique_observed_edges
```

That is the topology compression factor that will determine the practicality of long-window TRACER visualizations.

## Tests

```bash
cd topology-analyzer
python -m unittest discover -s tests -v
```


## Production health snapshot

`tracer-health-check` can atomically persist its structured JSON result while
retaining the existing stdout and exit-code behavior:

```bash
tracer-health-check \
  --state-file /var/lib/tracer/tracer-edge-worker.json \
  --output /var/lib/tracer/tracer-health.json
```

The managed capsrv3 service uses this output as the single health snapshot
shared by CheckMK-facing health logic and the read-only FastAPI health endpoint.
