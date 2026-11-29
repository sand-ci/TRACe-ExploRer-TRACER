# TRACER v2 topology workspace mockup

This document turns the TRACER v2 brand and topology visual language into a concrete application workspace.

It is a **design reference**, not an implementation claim. The current frontend already supports topology-query controls and the /api/v2/topology request path. Route and trace drill-down shown here are intended to guide future implementation against the planned /api/v2/routes and /api/v2/traces contracts.

## Reference mockup

![TRACER v2 topology workspace mockup](tracer-v2-topology-workspace-mockup.svg)

## Workspace structure

The recommended desktop workspace has four persistent regions:

1. **Application header** — TRACER mark, current view mode, high-level actions.
2. **Query/control rail** — time range, coverage, address family, topology level, gap overlay, source/destination filters.
3. **Topology canvas** — the dominant workspace, optimized for pan/zoom and selection.
4. **Context inspector** — selected node/edge/route details and drill-down actions.

A compact status strip at the bottom of the canvas reports coverage, returned graph size, resolution, and semantics.

## Header

Keep the header shallow. The topology canvas should own most of the screen.

Recommended contents:

- routed-T mark and TRACER v2;
- current mode: Router topology or ASN topology;
- optional reset-fit / export / help actions;
- no marketing-style hero copy inside the working application.

The larger branded hero remains appropriate for README and landing surfaces, but not for the dense analysis workspace.

## Query/control rail

Recommended ordering:

### Time

- start;
- end;
- quick ranges such as 15m / 1h / 6h / 24h;
- effective resolution displayed after the query returns.

### Graph size / coverage

- 90% default;
- 95%;
- 99%;
- full.

Coverage is a **data selection** control. Excluded edges should not remain as faded geometry.

### Topology level

- Router / IP;
- ASN / network.

The control changes aggregation/view level; it should not imply a simple visual zoom if the underlying API response differs.

### Address family

- IPv4 + IPv6;
- IPv4;
- IPv6.

### Filters

- source;
- destination.

### Gap overlay

Gaps should remain hidden by default in overview mode. Enabling the overlay adds dashed gap relationships. A gap that belongs to an explicitly selected route remains visible even when the general overlay is off.

## Topology canvas

The canvas should:

- consume the majority of available width and height;
- remain visually quieter than inspector/control chrome;
- use low-contrast ASN hulls only when useful;
- omit persistent router labels at overview zoom;
- use clamped/logarithmic edge width for observation volume;
- avoid arrowheads on all aggregate edges;
- preserve solid observed links and dashed gaps at every interaction state.

### Selected route

When a route is selected:

- selected observed segments are bright cyan;
- selected gap segments remain dashed blue-gray;
- source uses the cyan double-ring role;
- destination uses the orange terminal role;
- non-route topology dims to roughly 15–30% opacity;
- relevant labels may appear on the selected path.

## Context inspector

The right-side inspector changes with selection.

### No selection

Show query summary, graph counts, and short interaction guidance.

### Router selected

Show the IP address, ASN where available, observation/context metrics, directly connected topology information, and actions to focus the neighborhood or find routes.

### Observed edge selected

Show from/to IP, an explicit Observed adjacency label, observation count, current query window, route count where available, RTT-to-hop statistics only with wording that avoids implying physical link latency, and an action to show routes using the edge.

### Gap relationship selected

Show from/to IP, an explicit Gap relationship label, ttl_delta, missing-hop count, warning text stating that intermediate hops are unknown and no physical adjacency is claimed, and route/trace drill-down actions.

### Route selected

This state depends on the planned /api/v2/routes contract. Show canonical route ID, source/destination, observation count, first/last seen, representative-trace action, and ranked route variants when the selection originates from an endpoint pair or topology edge.

## Route variants

Do not paint many variants with unrelated saturated colors.

Recommended pattern:

- selected route: full cyan treatment;
- other variants: ranked list in inspector/drawer;
- optional muted-blue overlay for one or two comparison variants;
- shared segments remain readable;
- frequency shown numerically and with a small bar.

The mockup uses documentation/example addresses and illustrative counts. They are not production measurements.

## Individual traceroute drawer

A later drill-down state can replace or expand the right inspector with a hop table. Missing TTLs should appear explicitly in the hop list and must not be collapsed out.

## Responsive behavior

For narrower screens:

- collapse the left control rail into a top filter drawer;
- make the inspector a bottom sheet or slide-over;
- preserve the topology canvas as the primary surface;
- do not attempt to keep three desktop columns squeezed side by side.

## Accessibility

- all controls need conventional labels;
- graph selection must be mirrored in textual inspector content;
- keyboard focus must have an explicit outline;
- source/destination/gap semantics require non-color cues;
- tooltips must not be the only way to access essential values.

## Renderer implementation direction

The first renderer prototype should use **Sigma.js v4 + Graphology + a ForceAtlas2 Web Worker**, as documented in [`TRACER_V2_RENDERER_RECOMMENDATION.md`](TRACER_V2_RENDERER_RECOMMENDATION.md).

The visual hierarchy remains renderer-independent, and Cytoscape.js remains the primary fallback if profiling with real TRACER data exposes an incompatibility. The prototype must first prove interaction performance at the measured one-hour envelopes before ASN contours or other advanced renderer layers are added.

## Related design references

- [TRACER v2 visual identity](README.md)
- [Topology visual language](TOPOLOGY_VISUAL_LANGUAGE.md)
- [Topology visual tokens](topology-visual-tokens.css)
- [Selected-route focus example](tracer-v2-topology-focus-example.svg)
- [API drill-down contract](../../backend-v2/API_DRILLDOWN_CONTRACT.md)


## Operational health entry point

The main topology workspace may expose a compact overall-health badge in the application header once the `tracer-health-check` output is made available to the frontend.

Recommended behavior:

- healthy: quiet green/teal indicator;
- warning: visible amber indicator;
- critical: persistent red indicator;
- selecting the badge opens an operations drawer based on `tracer-v2-operations-panel.svg`.

Do not permanently occupy topology-canvas space with full monitoring detail. Operational health is important context, but network analysis remains the primary workspace task.

See [`TRACER_V2_HEALTH_STATUS_UI.md`](TRACER_V2_HEALTH_STATUS_UI.md) for the status grammar and PR #85 thresholds.
