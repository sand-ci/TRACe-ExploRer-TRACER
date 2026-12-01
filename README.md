# TRACER

![TRACER v2 — Explore real Internet paths](docs/branding/tracer-v2-readme-hero.svg)

**TRACER (TRACe ExploRer)** visualizes Internet paths and network topology derived from traceroute measurements, with a focus on research and education networking.

TRACER v2 is an active modernization of the original SAND TRACER application. The v2 architecture turns large volumes of raw traceroutes into compact topology summaries that can be explored interactively without loading millions of hop observations into the browser.

## TRACER v2

A representative 24-hour analysis demonstrates the central idea behind the redesign:

| Measurement | 24-hour result |
| --- | ---: |
| Traceroutes | 882,121 |
| Hop observations | 8,690,510 |
| Unique router/IP nodes | 2,059 |
| Observed router-to-router edges | 7,188 |
| ASN transitions | 536 |
| Topology compression | ~1,209× |

The raw measurement volume grows rapidly with the requested time range, while the underlying network topology grows much more slowly.

![TRACER v2 topology compression](docs/branding/tracer-v2-topology-compression.svg)

## Architecture

TRACER v2 uses a topology-first data path:

```text
UChicago Elasticsearch / ps_trace-*
        ↓
normalized edge observations
        ↓
one-minute topology rollups
        ↓
FastAPI v2
        ↓
React / TypeScript visualization
```

Raw `ps_trace-*` traceroutes remain the authoritative source data. The browser receives topology-oriented API responses rather than unrestricted raw Elasticsearch results.

![TRACER v2 architecture](docs/branding/tracer-v2-architecture.svg)

See the [TRACER v2 plan](docs/TRACER_V2_PLAN.md) for the authoritative architecture, performance evidence, operational status, and remaining milestones.

## Network semantics

TRACER distinguishes between an **observed adjacency** and a relationship that crosses missing traceroute responses.

A normal observed edge requires consecutive responding TTLs:

```text
TTL N → TTL N+1
```

If one or more intermediate TTLs do not respond, TRACER preserves that fact as a **gap relationship** rather than claiming a direct physical network link.

![TRACER observed-link and gap semantics](docs/branding/tracer-v2-network-semantics.svg)

These rules are core invariants of TRACER v2:

- missing TTLs are never converted into fake routers or ordinary links;
- incomplete traces do not imply a last-hop-to-destination adjacency;
- repeated hops and loops remain valid traceroute observations;
- RTT to a responding hop is not labeled as physical link latency.

## Exploration hierarchy

The v2 UI is designed for progressive exploration rather than rendering every raw route at once:

1. **ASN / network topology** — high-level AS-to-AS structure.
2. **Router / IP topology** — the primary observed network graph.
3. **Route variants** — alternate observed paths between endpoints.
4. **Individual traceroutes** — the underlying hop-by-hop evidence.

![TRACER v2 visualization hierarchy](docs/branding/tracer-v2-topology-hierarchy.svg)

## Repository guide

- [`topology-analyzer/`](topology-analyzer/) — streaming topology analysis, edge extraction, and Elasticsearch rollups
- [`backend-v2/`](backend-v2/) — FastAPI v2 topology API and drill-down contract
- [`frontend-v2/`](frontend-v2/) — React/TypeScript visualization application
- [`docs/TRACER_V2_PLAN.md`](docs/TRACER_V2_PLAN.md) — authoritative v2 architecture and implementation plan
- [`docs/TRACER_V2_PRODUCTION_CUTOVER.md`](docs/TRACER_V2_PRODUCTION_CUTOVER.md) — production cutover and validation evidence
- [`deploy/capsrv3/DEVOPS.md`](deploy/capsrv3/DEVOPS.md) — canonical TRACER v2 DevOps workflow on `capsrv3.aglt2.org`
- [`deploy/capsrv3/README.md`](deploy/capsrv3/README.md) — capsrv3 bootstrap, runtime, worker handoff, and production operations
- [`Dockerfile`](Dockerfile) — container image with the FastAPI v2 API serving the built frontend (published as `ivukotic/tracer`)
- [`deploy/river-dev/`](deploy/river-dev/) — Kustomize manifests for the Kubernetes deployment
- [`docs/branding/`](docs/branding/) — visual identity, logo sources, technical illustrations, and brand tokens

## Visual identity

The TRACER v2 identity uses the routed **T** mark and a consistent network-visualization convention:

- **cyan** — active trace/source emphasis;
- **orange** — destination/terminal emphasis;
- **solid links** — observed consecutive-hop adjacency;
- **dashed links** — gaps across missing responses.

Canonical branding assets and usage guidance are in [`docs/branding/`](docs/branding/).

## Legacy TRACER

The original TRACER application was a Django app that visualized network paths as 3D force graphs. It has been removed from this repository; its code remains available in the git history.

## Project status

TRACER v2 is under active development. `capsrv3.aglt2.org` is the canonical DevOps and runtime platform for builds, tests, deployments, application services, the edge worker, and operational validation. UChicago Elasticsearch remains the data platform.

For current implementation status and next milestones, see the [TRACER v2 plan](docs/TRACER_V2_PLAN.md).
