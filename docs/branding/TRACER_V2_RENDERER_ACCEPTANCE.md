# TRACER v2 renderer acceptance reference

This package defines the visual and interaction checks for the first Sigma.js + Graphology topology prototype.

It complements `TRACER_V2_RENDERER_RECOMMENDATION.md`. The recommendation chooses the first renderer stack; this document defines what the prototype must prove before the placeholder graph in `frontend-v2` should be considered successfully replaced.

## Reference assets

- `tracer-v2-renderer-acceptance.svg` — expected visual treatment for the deterministic fixture
- `renderer-acceptance-fixture.json` — small deterministic graph with observed links, a gap, source/destination roles, and a selected route

The fixture is intentionally small. It tests semantic correctness, not performance.

## Semantic acceptance

### Default topology

Pass when:

- ordinary router nodes are visually quiet;
- ordinary observed edges are solid muted blue;
- the graph remains readable without persistent labels on every node;
- no default edge is rendered as bright cyan or destination orange.

### Gap relationship

The fixture contains one explicit gap relationship.

Pass when:

- it is rendered dashed;
- it uses the gap blue-gray treatment;
- it is visually distinguishable without relying on color alone;
- it is not rendered as a solid line at any state.

### Selected route

The fixture defines a selected source-to-destination route that crosses the gap.

Pass when:

- selected observed segments are bright cyan;
- the selected gap **remains dashed**;
- non-route context is dimmed;
- the selected route renders above background topology.

Fail if selecting the route turns the gap into a normal solid cyan edge.

### Source and destination

Pass when:

- source uses the cyan role treatment;
- destination uses the orange terminal treatment;
- the two roles remain distinguishable without color alone;
- source/destination nodes render above route edges.

### Hover and selection

Pass when:

- hover increases local emphasis without permanently changing graph data;
- selection survives pointer movement;
- directly related topology can be emphasized without recoloring the entire graph;
- keyboard-visible focus has an explicit non-color outline.

### Labels

Pass when:

- labels appear for source, destination, hover, and selection as needed;
- normal overview nodes do not all display labels simultaneously;
- labels do not obscure the selected route unnecessarily.

## Interaction acceptance

The first implementation should demonstrate:

- wheel/trackpad zoom;
- pointer pan;
- fit/reset viewport;
- node hover;
- node selection;
- graph replacement after a new topology query;
- stable cleanup when the component unmounts;
- ForceAtlas2 layout running in a worker rather than blocking the UI thread.

Edge selection is desirable in the first prototype but may be deferred if Sigma hit-testing needs a focused follow-up.

## Positional continuity

For coverage changes or nearby time windows where most node IDs persist:

- preserve existing positions where practical;
- avoid random full-graph rotation/scrambling;
- introduce new nodes without forcing every stable node to jump.

A complete new layout is acceptable when the graph changes substantially.

## Measured performance envelope

Use the production one-hour baseline as the minimum real-data validation set:

| View | Edges | Nodes |
| --- | ---: | ---: |
| 90% overview | 1,831 | 1,113 |
| 95% | 2,677 | 1,311 |
| 99% | 4,390 | 1,530 |
| 100% one-hour | 5,981 | 1,680 |

Also test an engineering stress graph at approximately:

```text
>= 12,000 edges
>= 3,400 nodes
```

The stress graph is test margin, not a prediction of the future 24-hour production topology.

## Performance evidence to record

For each real-data test, record:

- browser and version;
- operating system;
- CPU/GPU if readily available;
- node/edge count;
- topology coverage;
- layout duration;
- time until the graph is first usable;
- whether layout work causes noticeable main-thread stalls;
- qualitative pan/zoom/hover responsiveness;
- memory growth after repeated query/re-render cycles.

Do not invent a strict FPS threshold before profiling representative hardware. The important first result is whether the measured TRACER graphs are comfortably interactive and whether repeated updates leak resources.

## Edge-width acceptance

Observation volume must use a strongly clamped or logarithmic mapping.

Expected visual range:

```text
low-volume edge      ~1.25 px
typical edge          ~2–3 px
highest-volume edge   <= ~6 px
```

Fail if a few high-count edges become so wide that they obscure nodes or nearby topology.

## Renderer layering

Recommended back-to-front order:

1. background;
2. unselected observed edges;
3. unselected nodes;
4. gap relationships;
5. selected/hover neighborhood;
6. selected route;
7. source/destination/selected nodes;
8. labels and interaction chrome.

The Sigma depth/z-order implementation does not need to mirror these exact numeric levels, but the visible result should.

## ASN grouping

ASN contour/hull rendering is **not required** for the first renderer acceptance pass.

The initial prototype should prove router topology first. Add ASN contours only after the measured one-hour performance envelope is satisfactory.

## Current API compatibility

The semantic fixture contains the same core topology fields used by the current frontend type model:

- node `id`;
- node `observations`;
- edge `source`;
- edge `target`;
- edge `observations`;
- edge `adjacency`;
- edge `rtt_to_ms`.

The fixture also contains a separate `renderer_state` section for deterministic layout and selection state. Those fields are renderer/test state and are **not** additions to the FastAPI topology contract.

## Acceptance outcome

A successful first renderer PR should include screenshots or short captured evidence showing:

1. the deterministic fixture matching the visual reference;
2. the 90% production one-hour topology;
3. the 100% production one-hour topology;
4. the stress graph;
5. repeated query updates without obvious resource leakage.

Once those are satisfactory, the renderer placeholder in the frontend can be treated as replaced and later work can focus on ASN grouping, route drill-down, and individual-trace interaction.
