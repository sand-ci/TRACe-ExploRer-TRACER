# TRACER v2 visual identity

This directory contains the initial visual-identity system for **TRACER v2 (TRACe ExploRer)**.

The design is intentionally specific to traceroute-derived topology rather than generic "connected dots" imagery. The primary mark is a routed **T** containing an active path, an explicitly dashed gap, and a destination node.

## Primary assets

| Asset | Purpose |
| --- | --- |
| `tracer-v2-mark.svg` | Standalone mark for light backgrounds |
| `tracer-v2-mark-dark.svg` | Standalone mark for dark backgrounds |
| `tracer-v2-logo-horizontal.svg` | Horizontal wordmark for light backgrounds |
| `tracer-v2-logo-horizontal-dark.svg` | Horizontal wordmark for dark backgrounds |
| `tracer-v2-social-preview.svg` | Source artwork for GitHub/social-preview graphics |
| `tracer-v2-network-semantics.svg` | Documentation graphic for observed links vs. gap relationships |
| `brand-tokens.css` | Shared color tokens for the v2 frontend and documentation |

## Visual semantics

TRACER should preserve the distinction between **observed adjacency** and **unknown intermediate hops** wherever topology is drawn.

- **Observed link:** solid line between consecutive responding traceroute hops, i.e. TTL N → TTL N+1.
- **Gap relationship:** dashed line when one or more intervening TTLs did not respond.
- A dashed gap is **not** a claim of physical router-to-router adjacency.
- **Cyan** is the primary active-trace/source color.
- **Orange** is reserved for destination/terminal emphasis.
- Background topology should normally remain quieter than the highlighted route.

## Palette

- Primary Navy: `#071B42`
- Secondary Navy: `#0B2D63`
- Tracer Cyan: `#00C2FF`
- Bright Cyan: `#00D6E8`
- Link Blue: `#5B7DBE`
- Gap / Unknown: `#A6B4C8`
- Destination Orange: `#FF8A00`
- Light Background: `#F5F8FF`
- Dark Background: `#07142E`

## Name treatment

Use **TRACER** as the primary project name. Use **TRACER v2** when the version distinction is useful.

The historical expansion **TRACe ExploRer** may be used as explanatory or heritage text, but it should not compete with the main TRACER wordmark.

## Intended uses

These assets are suitable as source artwork for:

- GitHub/project identity
- README and documentation headers
- presentation title slides
- application header/navigation
- favicon or app-icon derivation
- social-preview graphics
- architecture and network-semantics diagrams

## Small-size guidance

At favicon or very small app-icon sizes, use the standalone routed-T mark and remove nonessential text. Preserve the solid-vs-dashed distinction, but simplify node detail if required for legibility.

## Typography

Use **Inter** where available, with a modern system-sans fallback stack. The SVG wordmarks include fallback fonts so they remain portable.

## Implementation note

The SVG files are source assets and should remain the canonical editable versions. Raster derivatives can be generated as needed for specific deployment surfaces.


## Production derivatives

The following additional source assets are provided:

- `tracer-v2-app-icon.svg` — square app/GitHub icon source
- `tracer-v2-readme-hero.svg` — README/header hero source
- `tracer-v2-presentation-title.svg` — 16:9 presentation title source

Raster derivatives are generated deterministically from the SVG sources with:

```bash
python docs/branding/generate_raster_assets.py
```

This creates `docs/branding/generated/` with:

- app icons at 32, 64, 128, 256, 512, and 1024 px
- `tracer-v2-favicon.ico`
- `tracer-v2-social-preview.png` at 1280×640
- `tracer-v2-readme-hero.png` at 1600×600
- `tracer-v2-presentation-title.png` at 1920×1080

The SVG files remain the canonical source of truth.


## Technical illustrations

The following diagrams are intended for README, documentation, architecture reviews, and presentations:

- `tracer-v2-architecture.svg` — current v2 data path from UChicago Elasticsearch through edge extraction, one-minute rollups, FastAPI v2, and the React/TypeScript UI. Optional future 15-minute/hourly rollups are shown separately as planned layers.
- `tracer-v2-topology-hierarchy.svg` — ASN/network → router/IP → route variants → individual traceroute exploration hierarchy.
- `tracer-v2-topology-compression.svg` — representative 24-hour result showing how 882,121 traceroutes / 8,690,510 hop observations reduce to 2,059 nodes, 7,188 observed edges, and 536 ASN transitions (≈1,209× topology compression).

These diagrams follow the same network-semantics convention as the logo system: solid links indicate observed adjacency; dashed links indicate gap relationships across missing responses.


## Topology visualization language

The interactive graph should follow the renderer-independent visual grammar in [`TOPOLOGY_VISUAL_LANGUAGE.md`](TOPOLOGY_VISUAL_LANGUAGE.md).

Supporting references:

- `tracer-v2-topology-visual-language.svg` — node, edge, ASN, selection, focus, and overview-state reference board
- `tracer-v2-topology-focus-example.svg` — example of a selected route inside a dense topology
- `topology-visual-tokens.css` — semantic renderer tokens extending the canonical TRACER palette

Key rules include:

- keep default topology quiet and let selected routes dominate visually;
- preserve dashed styling for gaps even when a route is selected;
- use restrained ASN grouping rather than rainbow coloring;
- control edge width with a clamped/logarithmic mapping rather than linear traffic counts;
- hide gaps by default in overview mode;
- avoid arrowheads on every aggregate edge;
- do not rely on color alone for source, destination, gap, selection, or focus states.


## Topology workspace mockup

The concrete application-layout reference is documented in [`TRACER_V2_TOPOLOGY_WORKSPACE.md`](TRACER_V2_TOPOLOGY_WORKSPACE.md).

Supporting source artwork:

- `tracer-v2-topology-workspace-mockup.svg` — full desktop analysis workspace showing controls, topology canvas, selected route, gap semantics, and contextual inspector

Important implementation boundary: the mockup includes planned route/trace drill-down states to illustrate the intended UX. Those panels are design references for the documented `/api/v2/routes` and `/api/v2/traces` contracts and should not be interpreted as already-implemented backend behavior.


## Operational baseline visual

`tracer-v2-operational-baseline.svg` summarizes the first one-hour steady-state production baseline from 2026-11-29.

It is intended for architecture reviews, project updates, README/documentation callouts, and presentations. The visual uses only measured values from `docs/TRACER_V2_OPERATIONAL_BASELINE_2026-11-29.md` and explicitly keeps the fully populated 24-hour production benchmark as a pending decision gate.


## Operational health status UI

The production health-check model introduced in PR #85 is represented visually in [`TRACER_V2_HEALTH_STATUS_UI.md`](TRACER_V2_HEALTH_STATUS_UI.md).

Supporting references:

- `health-status-tokens.css` — operational OK / warning / critical tokens
- `tracer-v2-health-status-language.svg` — status and threshold reference board
- `tracer-v2-operations-panel.svg` — example operations drawer/panel

Operational status colors are deliberately separate from topology semantics. In particular, destination orange remains reserved for network destinations and is not reused as the warning color.


## Renderer recommendation

The first concrete 2D topology-renderer direction is documented in [`TRACER_V2_RENDERER_RECOMMENDATION.md`](TRACER_V2_RENDERER_RECOMMENDATION.md).

Recommended prototype stack:

- Sigma.js v4
- Graphology
- ForceAtlas2 Web Worker layout
- direct React lifecycle integration rather than requiring a wrapper library

The recommendation is tied to measured production targets: approximately 1,831 edges / 1,113 nodes at the 90% one-hour overview and 5,981 edges / 1,680 nodes for the full one-hour graph.

Supporting visual:

- `tracer-v2-renderer-architecture.svg` — renderer stack, measured validation envelope, and topology-semantic fit


## Renderer acceptance package

The first Sigma/Graphology implementation should be validated against [`TRACER_V2_RENDERER_ACCEPTANCE.md`](TRACER_V2_RENDERER_ACCEPTANCE.md).

Supporting assets:

- `renderer-acceptance-fixture.json` — deterministic topology fixture using current API-compatible node/edge fields plus renderer-only selection/position state
- `tracer-v2-renderer-acceptance.svg` — expected semantic rendering for the fixture

The acceptance package defines visual correctness, interaction checks, measured production graph-size tests, and the evidence that should accompany the first functional renderer PR.
