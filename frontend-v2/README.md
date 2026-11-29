# TRACER frontend v2

Minimal React/TypeScript shell for the TRACER v2 topology API.

This initial frontend intentionally does not select a graph-rendering library. It establishes the typed API contract and user controls first.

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
- a deliberate placeholder for the future graph renderer.

The graph library, ASN/router hierarchy, and route/trace drill-down UI are future work.

## Visual identity

The frontend shell uses the TRACER v2 identity defined in [`docs/branding/`](../docs/branding/):

- the routed-T app mark is served from `public/tracer-v2-app-icon.svg`;
- `src/brand.css` mirrors the canonical project brand tokens for runtime styling;
- solid links represent observed consecutive-hop adjacency;
- dashed links represent gap relationships across missing traceroute responses;
- cyan is used for active route/source emphasis and orange for destinations.

This branding layer does not choose or constrain the eventual topology-rendering library.
