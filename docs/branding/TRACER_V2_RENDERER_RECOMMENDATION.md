# TRACER v2 renderer recommendation

This document records the recommended **first 2D topology renderer implementation** for TRACER v2.

The recommendation is intentionally based on the measured one-hour production envelope and the visual semantics already defined in this repository. It is not a claim that the renderer choice is irreversible; the first implementation should still be profiled against real TRACER data before it becomes permanent.

## Recommendation

Use:

```text
React / TypeScript
  -> Graphology graph model
  -> ForceAtlas2 layout worker
  -> Sigma.js v4 WebGL renderer
```

Integrate Sigma directly into a React component with the renderer lifecycle managed through `useEffect` / refs. Do **not** require a React-specific Sigma wrapper for the first implementation.

## Why Sigma v4 is the best first candidate

TRACER needs a renderer that can keep several thousand edges interactive while preserving custom network semantics.

The official Sigma v4 documentation describes a WebGL renderer designed for large graphs and smooth interaction with tens of thousands of nodes and edges. Its current rendering model also maps directly onto TRACER's visual requirements:

- WebGL node and edge rendering;
- explicit depth layers and z-order control;
- built-in solid and dashed edge layers;
- per-edge style attributes;
- straight/curved path support;
- GPU-rendered labels;
- framework-independent lifecycle;
- Graphology as the graph data model.

The dashed-edge capability is especially important: TRACER gap relationships can remain true dashed geometry rather than being approximated with custom overlays or DOM elements.

Official references:

- https://www.sigmajs.org/
- https://www.sigmajs.org/concepts/rendering/
- https://www.sigmajs.org/how-to/edges/fill-layers/
- https://www.sigmajs.org/concepts/styles-and-primitives/
- https://graphology.github.io/standard-library/layout-forceatlas2.html

## Why Graphology

Graphology gives TRACER a renderer-independent graph model and standard algorithms/layout packages.

The first implementation should use:

- `graphology`;
- `graphology-layout` for initial positions;
- `graphology-layout-forceatlas2`;
- the ForceAtlas2 **worker** implementation rather than blocking the browser main thread.

The Graphology ForceAtlas2 implementation supports Barnes-Hut optimization and a Web Worker mode, both useful for the measured TRACER graph sizes.

## Measured renderer targets

The 2026-11-29 one-hour production baseline provides the first concrete performance envelope:

```text
coverage   edges   nodes
90%        1,831   1,113
95%        2,677   1,311
99%        4,390   1,530
100%       5,981   1,680
```

Therefore the first renderer prototype should be validated at a minimum against:

1. **normal overview:** approximately 1,800 edges / 1,100 nodes;
2. **full one-hour graph:** approximately 6,000 edges / 1,700 nodes;
3. **stress target:** at least 2× the measured one-hour full graph, using synthetic duplication or a larger real window, so the implementation has margin before the fully populated 24-hour benchmark is available.

The 2× stress target is a test target, not a prediction of the 24-hour production graph.

## Required semantic mapping

### Nodes

Map node state into Graphology attributes and Sigma style rules:

```text
role: default | source | destination
selected: boolean
hovered: boolean
dimmed: boolean
label: string | undefined
size: number
```

Suggested rendering:

- default router: small navy circle, muted blue border;
- source: larger cyan double-ring treatment;
- destination: larger orange terminal treatment;
- selected: light core + cyan outline;
- dimmed context: reduced opacity.

### Edges

Suggested Graphology attributes:

```text
adjacency: observed | gap | anomalous
observations: number
selected: boolean
dimmed: boolean
width: number
color: string
dashSize: number
gapSize: number
```

Mapping:

- observed: solid muted-blue edge;
- gap: dashed blue-gray edge;
- selected observed: bright cyan;
- selected gap: **still dashed** blue-gray;
- anomalous: not part of normal overview; use explicit diagnostic treatment if exposed.

Use Sigma's dashed edge layer rather than inventing a second DOM/canvas overlay.

## Edge width

Observation count should map to edge width using a logarithmic or strongly clamped scale.

Target range:

```text
minimum edge width    ~1.25 px
common edge width     ~2-3 px
maximum edge width    ~5-6 px
```

Do not linearly map raw observation counts to width.

## Layout strategy

### First load

1. construct the Graphology graph;
2. seed positions with a deterministic simple layout;
3. run ForceAtlas2 in a Web Worker;
4. stop when sufficiently stable;
5. retain the resulting positions while the user inspects the graph.

Do not continuously run force physics after the graph has stabilized unless the interaction design proves that it helps.

### Query changes

For coverage changes where most nodes persist, prefer position continuity over a complete random re-layout.

For substantially different source/destination filters or topology levels, a new layout is acceptable.

### Determinism

Use stable node IDs and deterministic seeding where possible. A user comparing two nearby time windows should not see the entire topology arbitrarily rotate or scramble if most of the graph is unchanged.

## Interaction requirements

The prototype must demonstrate:

- pan and zoom;
- node hover;
- node selection;
- edge hover/selection if practical;
- source/destination roles;
- selected-route z-order;
- dimmed non-route context;
- labels on interaction rather than permanently;
- fit/reset viewport;
- cleanup of renderer and layout worker on React unmount.

Do not enable arrowheads on every aggregate topology edge.

## ASN grouping

Sigma v4 supports custom WebGL layers, including contour/group-style layers.

ASN hulls should be treated as a **second-phase feature**, after base router rendering performance is proven.

The first renderer PR should not delay on ASN contours. Start with router topology; add low-opacity ASN grouping after the measured performance baseline is satisfactory.

## React integration

Prefer a small local adapter component:

```text
TopologyGraph.tsx
  creates Graphology graph
  owns Sigma renderer
  owns ForceAtlas2 worker
  translates selection/hover state
  cleans up renderer + worker
```

Keep graph state and application/query state outside Sigma where reasonable.

Avoid binding the rest of the application to Sigma-specific objects. The API response and TRACER domain types should remain renderer-independent.

## Primary fallback: Cytoscape.js

Cytoscape.js remains the strongest fallback if Sigma proves unsuitable.

Advantages:

- mature graph API;
- rich selectors and styling;
- built-in and extension-based layouts;
- strong graph-analysis ecosystem;
- first-class compound-node support;
- established production use.

The official documentation also notes that rendering cost grows with graph size and that edges and rich visual styles are significant performance factors. For TRACER's current graph sizes it may still be completely adequate, but Sigma's WebGL-first architecture provides more performance headroom before the fully populated 24-hour envelope is known.

Official reference:

- https://js.cytoscape.org/

## Why not start with React Flow

React Flow is optimized for interactive node-based editors and workflow diagrams rather than dense scientific network topology. TRACER's thousands of topology elements and force-layout needs are a poor match for its primary interaction model.

## Why not start with raw D3

D3 offers maximum flexibility but would require TRACER to assemble much more of the renderer, hit testing, interaction, styling, and performance strategy itself. It remains useful for supporting charts or custom SVG/DOM overlays, but not as the first dense topology renderer.

## Acceptance criteria for the first renderer PR

A first Sigma implementation should not be considered successful merely because it draws the graph.

It should demonstrate:

- smooth pan/zoom at 90% coverage;
- acceptable interaction at the full measured one-hour graph;
- no main-thread lock while the layout runs;
- correct solid-vs-dashed edge semantics;
- correct selected-route/destination/source layering;
- labels remain sparse and readable;
- no renderer/worker resource leak across repeated queries;
- graph updates do not unnecessarily destroy positional continuity;
- frontend build remains clean under the repository's React/TypeScript/Vite stack.

Record browser/hardware context with any performance observations.

## Decision status

**Recommended first implementation: Sigma.js v4 + Graphology + ForceAtlas2 worker.**

This resolves the previous open-ended library search into a concrete prototype direction while retaining Cytoscape.js as the fallback if real TRACER data exposes an incompatibility.


## Acceptance reference

Before treating the first Sigma renderer as complete, validate it against [`TRACER_V2_RENDERER_ACCEPTANCE.md`](TRACER_V2_RENDERER_ACCEPTANCE.md).

Use:

- `renderer-acceptance-fixture.json` for deterministic semantic rendering
- `tracer-v2-renderer-acceptance.svg` as the expected visual reference

The deterministic fixture tests semantics only. Performance validation must still use the measured production one-hour graph sizes plus the separate engineering stress target.
