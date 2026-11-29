# TRACER frontend v2

React/TypeScript frontend for the TRACER v2 topology API, including the first Sigma.js + Graphology WebGL topology renderer.

The first renderer implementation follows the project recommendation in `docs/branding/TRACER_V2_RENDERER_RECOMMENDATION.md`: Sigma.js v4 + Graphology with a ForceAtlas2 Web Worker.

## Requirements

Vite 8 requires Node.js 20.19+ or 22.12+.

## Install

```bash
cd frontend-v2
npm install
```

## Run locally

Start the FastAPI backend on port 8000, then:

```bash
npm run dev
```

The Vite development server proxies `/api` to:

```text
http://127.0.0.1:8000
```

To use a different API origin:

```bash
VITE_API_BASE_URL=https://example.org npm run dev
```

## Build

```bash
npm run build
```

## Current shell

The initial shell provides:

- start/end time inputs using Elasticsearch-compatible date math or ISO timestamps;
- coverage choices of 90%, 95%, 99%, and 100%;
- combined, IPv4-only, and IPv6-only views;
- typed `/api/v2/topology` requests;
- loading and error states;
- topology summary cards;
- Sigma.js WebGL topology rendering;
- Graphology graph construction from the typed API response;
- deterministic initial positions followed by a ForceAtlas2 Web Worker layout;
- node hover and selection with neighborhood dimming;
- logarithmically clamped edge widths;
- native dashed rendering for gap relationships;
- an off-by-default gap overlay that requests `include_gaps=true` only when enabled.

ASN grouping, selected-route rendering, edge inspection, and route/trace drill-down remain future work.

## Visual identity

The frontend shell uses the TRACER v2 identity defined in [`docs/branding/`](../docs/branding/):

- the routed-T app mark is served from `public/tracer-v2-app-icon.svg`;
- `src/brand.css` mirrors the canonical project brand tokens for runtime styling;
- solid links represent observed consecutive-hop adjacency;
- dashed links represent gap relationships across missing traceroute responses;
- cyan is used for active route/source emphasis and orange for destinations.

This branding layer does not choose or constrain the eventual topology-rendering library.


## Renderer validation

The renderer should be evaluated against the acceptance package in [`docs/branding/TRACER_V2_RENDERER_ACCEPTANCE.md`](../docs/branding/TRACER_V2_RENDERER_ACCEPTANCE.md).

Measured one-hour production reference sizes:

- 90% overview: 1,831 edges / 1,113 nodes
- 100% graph: 5,981 edges / 1,680 nodes
- engineering stress target: at least ~12K edges / ~3.4K nodes

The gap overlay intentionally changes the API source from the one-minute rollup to edge observations because the rollup does not contain gap identity. It remains disabled by default.


## Renderer validation lab

A browser-only validation harness is available without a live API:

```text
http://localhost:5173/?renderer_lab=semantic
http://localhost:5173/?renderer_lab=overview
http://localhost:5173/?renderer_lab=full
http://localhost:5173/?renderer_lab=stress
```

Profiles:

- `semantic` — 10 nodes / 12 edges with observed, gap, anomalous, source, and destination states
- `overview` — 1,113 nodes / 1,831 edges, matching the measured 90% one-hour envelope
- `full` — 1,680 nodes / 5,981 edges, matching the measured 100% one-hour envelope
- `stress` — 3,400 nodes / 12,000 edges, the engineering-margin target

The lab records browser identity, logical CPU count, exposed device memory, graph-construction time, Sigma initialization time, and the configured worker-layout run duration. It is intended to support the evidence checklist in `docs/branding/TRACER_V2_RENDERER_ACCEPTANCE.md`; it does not claim synthetic results are equivalent to production topology performance.


## Automated renderer smoke tests

The renderer validation lab is also exercised in headless Chromium with Playwright:

```bash
npm run test:renderer
```

The smoke suite loads all four validation profiles, verifies that Sigma creates rendering canvases, waits for the renderer telemetry panel, checks the semantic fixture is using the gap-capable observation view, fails on uncaught page errors, and captures full-page screenshots.

GitHub Actions runs the browser smoke job after the normal frontend build and uploads the `frontend-v2/test-results` directory as a short-lived artifact. These headless results are correctness evidence, not a substitute for manual performance validation on representative desktop hardware.


## Live renderer benchmark

Run the renderer against a live TRACER v2 frontend/API with:

```bash
TRACER_BENCHMARK_URL=https://your-tracer-v2-frontend.example/ \
TRACER_BENCHMARK_START=2026-11-29T19:00:00Z \
TRACER_BENCHMARK_END=2026-11-29T20:00:00Z \
TRACER_BENCHMARK_REPETITIONS=3 \
npm run benchmark:renderer-live
```

The benchmark alternates 90% and 100% one-hour topology queries and records API-response wall time, click-to-renderer-ready time, Graphology graph-build time, Sigma initialization time, ForceAtlas2 worker-layout duration, node/edge counts, browser context, WebGL renderer identity, Chromium JS heap usage when available, screenshots, and console errors.

Output is written under `benchmark-results/` as JSON, Markdown, screenshots, and Playwright traces on failure.

Use fixed absolute timestamps for reproducible evidence. The benchmark intentionally does not impose a pass/fail performance threshold; representative measurements should be collected before establishing a renderer SLO.
