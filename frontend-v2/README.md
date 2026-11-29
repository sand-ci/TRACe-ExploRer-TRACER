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
