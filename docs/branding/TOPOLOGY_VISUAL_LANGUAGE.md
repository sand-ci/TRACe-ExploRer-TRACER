# TRACER v2 topology visual language

This document defines the recommended visual grammar for the interactive TRACER v2 topology renderer.

It is intentionally **renderer-library independent**. The goal is to make router topology, ASN topology, selected routes, traceroute gaps, coverage filtering, and interaction states look and behave consistently regardless of the final graph implementation.

## Design goals

The topology view should feel like a scientific instrument for exploring real network paths.

Priorities:

1. preserve traceroute semantics;
2. keep dense graphs readable;
3. make the selected path unmistakable;
4. avoid decorative clutter and generic "network visualization" conventions;
5. keep the same meaning in light and dark themes;
6. avoid encoding important semantics with color alone.

## Core semantic rule

The most important invariant remains:

- **solid link** = observed adjacency between consecutive responding TTLs;
- **dashed link** = gap relationship across one or more missing responses.

A dashed gap must never be styled so similarly to a normal edge that it can be mistaken for a physical adjacency.

## Router/IP nodes

### Default router

Recommended appearance:

- small circular node;
- dark/navy fill in dark mode;
- muted blue outline;
- no glow;
- no persistent label at overview zoom.

The normal router should be visually quiet because a production graph may contain thousands of nodes.

### Source

Use:

- cyan ring;
- slightly larger radius than a normal router;
- optional subtle outer halo at selected/route-detail zoom;
- source label shown when the source is part of the active query or selected route.

Color alone is not the only cue: the larger double-ring treatment distinguishes the source.

### Destination

Use:

- orange ring;
- slightly larger radius;
- inner orange terminal dot or double ring;
- destination label shown for active route/trace context.

Orange is reserved for destination/terminal emphasis throughout TRACER.

### Hover

Hover should:

- enlarge the node slightly;
- increase outline contrast;
- reveal a concise label/tooltip;
- highlight directly connected observed edges;
- not permanently recolor the entire neighborhood.

### Selected node

Selection should be more persistent than hover:

- bright ring;
- white/light core in dark mode;
- restrained cyan halo;
- selected node remains visible when the rest of the graph is dimmed.

### Keyboard focus

Keyboard focus should be visually equivalent in prominence to pointer hover and include an explicit outer outline. Do not rely on glow alone.

## ASN/network-level nodes

ASN nodes should be visually distinct from router nodes.

Recommended treatment:

- larger rounded capsule or rounded rectangle;
- label such as `AS3356`;
- subdued navy/blue surface;
- border intensity or size may reflect aggregate traffic/observation volume;
- selected route may traverse ASN nodes with the same cyan/orange route semantics used at router level.

Do not assign a different saturated rainbow color to every ASN. Use a restrained family of navy/blue surfaces so route state remains the strongest visual signal.

## ASN grouping at router level

When router nodes are grouped by ASN, use a soft hull or region:

- very low-opacity navy/blue fill;
- thin muted outline;
- ASN label anchored near the hull edge;
- hulls should disappear or simplify when zoomed out if they reduce readability.

ASN hulls are context, not primary data.

## Observed edges

Default observed edges should be:

- solid;
- muted blue;
- low-to-medium opacity;
- visually subordinate to selected routes.

Observation volume may affect edge width, but use a **logarithmic or otherwise strongly clamped scale**. Raw counts can span orders of magnitude; linear width scaling will make a few edges dominate the graph.

Recommended width range for an overview:

- low volume: about 1–1.5 px;
- common edges: about 2–3 px;
- highest-volume edges: cap around 5–6 px.

The exact mapping should be tested against production distributions.

## Gap relationships

Gap relationships should be:

- dashed;
- lower contrast than selected observed links;
- neutral/light blue-gray rather than bright cyan;
- hidden by default in overview mode unless the user enables the gap overlay.

Do not use the same width/brightness as an observed edge.

When a gap is part of a selected route, keep it dashed. Selection must not convert it visually into a normal link.

## Direction

Base topology should generally avoid arrowheads on every edge; thousands of arrows create clutter and can imply more certainty than the aggregate topology provides.

For an actively selected route or individual traceroute, direction can be communicated by:

- source and destination role styling;
- ordered hop detail;
- optional subtle chevrons or animated flow when the graph library supports it.

This keeps the overview readable while still allowing directional route inspection.

## Selected route

A selected route is the strongest visual layer:

- observed segments: bright cyan;
- gap segments: dashed neutral/blue-gray;
- destination: orange;
- source: cyan;
- non-route topology: dim to approximately 15–30% opacity.

Do not paint gap segments cyan merely because the route is selected.

## Route variants

When comparing route variants:

- selected variant: full cyan route treatment;
- alternate variants: muted blue at reduced opacity;
- shared segments may remain bright enough to show convergence;
- avoid assigning unrelated saturated colors to every variant unless the comparison explicitly requires it.

If many variants exist, prefer ranking/filtering in a side panel rather than showing all variants simultaneously.

## Edge selection

Selecting an edge should reveal:

- observation count;
- time window;
- endpoints;
- source/destination context where available;
- RTT-to-hop statistics only with wording that does **not** imply measured link latency;
- route/trace drill-down affordances.

For a gap relationship also expose:

- `ttl_delta`;
- number of missing hops;
- explicit label such as "gap relationship".

## Coverage filtering

Coverage filtering is a graph-sizing mechanism, not a visual opacity effect.

Recommended behavior:

- omitted edges are not drawn;
- a persistent summary reports requested and actual coverage;
- show returned-edge count versus total-edge count;
- changing coverage should animate/layout-transition gently if practical, but not preserve thousands of faded excluded edges.

Example status:

`90% coverage · 1,808 / 5,864 edges · 1,107 nodes`

## Density and labels

At overview zoom:

- no persistent router/IP labels except selected/source/destination nodes;
- labels appear on hover;
- ASN labels may remain where useful;
- avoid edge labels.

At detailed zoom:

- expose router/IP labels selectively;
- allow pinning selected labels;
- collision avoidance is preferred over label overlap.

## Background and grid

Use a very subtle scientific/instrument-panel grid only if it helps orientation.

The grid must remain lower contrast than topology edges. It should never compete with nodes or imply geographic coordinates unless the layout is actually geographic.

## Light and dark modes

Semantics must remain identical between themes.

Dark mode is the preferred reference treatment because dense topology typically reads better against a dark background, but all semantic states need sufficient contrast in light mode.

Do not change meaning between themes; only adapt contrast.

## Accessibility

Important semantics must have a non-color cue:

- observed vs gap: solid vs dashed;
- source/destination: double-ring/terminal marker plus color;
- selected vs default: size/ring/opacity change plus color;
- focus: explicit outline.

Tooltips and side-panel labels should provide text equivalents.

## Recommended z-order

From back to front:

1. background/grid;
2. ASN hulls;
3. unselected observed edges;
4. unselected nodes;
5. gap overlay;
6. selected/hover neighborhood;
7. selected route;
8. selected/source/destination nodes;
9. labels/tooltips/interaction chrome.

## Recommended overview defaults

- dark theme;
- router/IP topology;
- 90% traffic-observation coverage;
- gaps hidden;
- muted blue base edges;
- cyan active selection;
- orange destination;
- labels on interaction only.

## Visual references

- `tracer-v2-topology-visual-language.svg` — node/edge/state reference board
- `tracer-v2-topology-focus-example.svg` — example of route focus inside a dense topology
- `topology-visual-tokens.css` — renderer-independent semantic color/stroke tokens

The canonical project palette remains in `brand-tokens.css`.


## Measured one-hour production envelope

The 2026-11-29 steady-state production baseline validates the current overview assumptions against continuously populated data:

```text
coverage   returned edges   returned nodes
90%        1,831            1,113
95%        2,677            1,311
99%        4,390            1,530
100%       5,981            1,680
```

For the one-hour production view, 90% coverage reduces the rendered edge set by approximately 69% while retaining 90.001% of observations. Keep 90% as the overview default.

Renderer evaluation should therefore treat roughly 6,000 edges / 1,700 nodes as a measured one-hour full-graph reference point, not as the final 24-hour requirement. The fully populated 24-hour production benchmark remains pending and may expand the required performance envelope.

Reference: `tracer-v2-operational-baseline.svg`.
