import { useEffect, useMemo, useRef, useState } from "react";

import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import FA2Layout from "graphology-layout-forceatlas2/worker";
import Sigma, { DEFAULT_STYLES } from "sigma";
import type { SigmaOptions } from "sigma/types";
import { layerDashed, layerPlain } from "sigma/rendering";

import type { SelectedTopologyEdge, TopologyResponse } from "./types";

const NODE_DEFAULT = "#5b7dbe";
const NODE_DIMMED = "rgba(91, 125, 190, 0.18)";
const SOURCE = "#00d6e8";
const DESTINATION = "#ff8a00";
const OBSERVED = "#5b7dbe";
const OBSERVED_DIMMED = "rgba(91, 125, 190, 0.16)";
const GAP = "#7ea6d3";
const GAP_DIMMED = "rgba(126, 166, 211, 0.16)";
const TRANSPARENT = "rgba(0, 0, 0, 0)";

type NodeRole = "default" | "source" | "destination";

interface RendererNodeAttributes {
  x: number;
  y: number;
  size: number;
  baseSize: number;
  color: string;
  baseColor: string;
  label: string;
  observations: number;
  role: NodeRole;
}

interface RendererEdgeAttributes {
  size: number;
  color: string;
  plainColor: string;
  basePlainColor: string;
  dashColor: string;
  baseDashColor: string;
  dashSize: number;
  observations: number;
  adjacency: "observed" | "gap" | "anomalous";
}

const rendererPrimitives = {
  edges: {
    variables: {
      dashColor: { type: "color", default: TRANSPARENT },
      dashSize: { type: "number", default: 0 },
    },
    layers: [
      layerPlain({ color: { attribute: "plainColor" } }),
      layerDashed({
        dashColor: { attribute: "dashColor" },
        dashSize: { attribute: "dashSize" },
        gapSize: { value: 7, mode: "pixels" },
        cap: "round",
      }),
    ],
  },
} as const;

type RendererSigmaOptions = SigmaOptions<
  RendererNodeAttributes,
  RendererEdgeAttributes,
  any,
  {},
  {},
  {},
  typeof rendererPrimitives
>;

type RendererSigma = Sigma<
  RendererNodeAttributes,
  RendererEdgeAttributes,
  any,
  {},
  {},
  {},
  typeof rendererPrimitives
>;

export interface RendererTelemetry {
  nodeCount: number;
  edgeCount: number;
  graphBuildMs: number;
  rendererInitMs: number;
  layoutRunMs: number;
}

interface TopologyGraphProps {
  data: TopologyResponse;
  onTelemetry?: (telemetry: RendererTelemetry) => void;
  onSelectEdge?: (edge: SelectedTopologyEdge | null) => void;
}

function scaledNodeSize(observations: number, maxObservations: number): number {
  if (maxObservations <= 1) return 4;
  const ratio = Math.log1p(observations) / Math.log1p(maxObservations);
  return 3.2 + ratio * 3.8;
}

function scaledEdgeSize(observations: number, minObservations: number, maxObservations: number): number {
  if (maxObservations <= minObservations) return 2;
  const minLog = Math.log1p(minObservations);
  const maxLog = Math.log1p(maxObservations);
  const ratio = (Math.log1p(observations) - minLog) / Math.max(0.001, maxLog - minLog);
  return 1.25 + ratio * 4.75;
}

function roleForNode(id: string, data: TopologyResponse): NodeRole {
  if (data.filters.src && id === data.filters.src) return "source";
  if (data.filters.dest && id === data.filters.dest) return "destination";
  return "default";
}

function roleColor(role: NodeRole): string {
  if (role === "source") return SOURCE;
  if (role === "destination") return DESTINATION;
  return NODE_DEFAULT;
}

function roleSize(role: NodeRole, baseSize: number): number {
  if (role === "source") return Math.max(baseSize + 2, 8);
  if (role === "destination") return Math.max(baseSize + 3, 9);
  return baseSize;
}

function buildGraph(data: TopologyResponse): Graph<RendererNodeAttributes, RendererEdgeAttributes> {
  const graph = new Graph<RendererNodeAttributes, RendererEdgeAttributes>({
    type: "directed",
    multi: true,
    allowSelfLoops: true,
  });

  const sortedNodes = [...data.nodes].sort((a, b) => a.id.localeCompare(b.id));
  const maxNodeObservations = Math.max(1, ...sortedNodes.map((node) => node.observations));

  // A deterministic phyllotaxis seed gives ForceAtlas2 a stable starting point
  // without implying geography or depending on API response order.
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const denominator = Math.max(1, sortedNodes.length - 1);

  sortedNodes.forEach((node, index) => {
    const angle = index * goldenAngle;
    const radius = 0.12 + Math.sqrt(index / denominator) * 0.88;
    const role = roleForNode(node.id, data);
    const baseSize = scaledNodeSize(node.observations, maxNodeObservations);
    const baseColor = roleColor(role);

    graph.addNode(node.id, {
      x: Math.cos(angle) * radius,
      y: Math.sin(angle) * radius,
      size: roleSize(role, baseSize),
      baseSize: roleSize(role, baseSize),
      color: baseColor,
      baseColor,
      label: node.id,
      observations: node.observations,
      role,
    });
  });

  const validEdges = data.edges.filter(
    (edge) => graph.hasNode(edge.source) && graph.hasNode(edge.target),
  );
  const minEdgeObservations = Math.min(1, ...validEdges.map((edge) => edge.observations));
  const maxEdgeObservations = Math.max(1, ...validEdges.map((edge) => edge.observations));

  validEdges.forEach((edge, index) => {
    const adjacency = edge.adjacency ?? "observed";
    const isGap = adjacency === "gap";
    const isAnomalous = adjacency === "anomalous";
    const basePlainColor = isGap ? TRANSPARENT : isAnomalous ? "rgba(246, 196, 83, 0.42)" : OBSERVED;
    const baseDashColor = isGap ? GAP : TRANSPARENT;

    graph.addDirectedEdgeWithKey(
      `edge-${index}-${edge.source}-${edge.target}-${adjacency}`,
      edge.source,
      edge.target,
      {
        size: scaledEdgeSize(edge.observations, minEdgeObservations, maxEdgeObservations),
        color: isGap ? GAP : OBSERVED,
        plainColor: basePlainColor,
        basePlainColor,
        dashColor: baseDashColor,
        baseDashColor,
        dashSize: isGap ? 9 : 0,
        observations: edge.observations,
        adjacency,
      },
    );
  });

  return graph;
}

export default function TopologyGraph({ data, onTelemetry, onSelectEdge }: TopologyGraphProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<RendererSigma | null>(null);
  const graphRef = useRef<Graph<RendererNodeAttributes, RendererEdgeAttributes> | null>(null);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [telemetry, setTelemetry] = useState<RendererTelemetry | null>(null);

  const selectedNodeData = useMemo(
    () => data.nodes.find((node) => node.id === selectedNode) ?? null,
    [data.nodes, selectedNode],
  );

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    setSelectedNode(null);
    setTelemetry(null);
    const graphBuildStarted = performance.now();
    const graph = buildGraph(data);
    const graphBuildMs = performance.now() - graphBuildStarted;
    graphRef.current = graph;

    const sigmaOptions: RendererSigmaOptions = {
      primitives: rendererPrimitives,
      styles: {
        nodes: [
          DEFAULT_STYLES.nodes,
          {
            color: { attribute: "color" },
            size: { attribute: "size" },
            label: { attribute: "label" },
            labelVisibility: "hidden",
          },
          {
            whenState: "isHovered",
            then: {
              labelVisibility: "visible",
              depth: "topNodes",
            },
          },
          {
            whenState: "isHighlighted",
            then: {
              color: "#f5f8ff",
              labelVisibility: "visible",
              depth: "topNodes",
            },
          },
        ],
        edges: [DEFAULT_STYLES.edges, { size: { attribute: "size" } }],
      },
      settings: {
        itemSizesReference: "screen",
        enableEdgeEvents: true,
        renderEdgeLabels: false,
      },
    };

    const rendererInitStarted = performance.now();
    const renderer = new Sigma<
      RendererNodeAttributes,
      RendererEdgeAttributes,
      any,
      {},
      {},
      {},
      typeof rendererPrimitives
    >(graph, container, sigmaOptions);
    const rendererInitMs = performance.now() - rendererInitStarted;

    rendererRef.current = renderer;

    function focusNode(node: string | null) {
      const activeNodes = node ? new Set([node, ...graph.neighbors(node)]) : null;

      graph.forEachNode((nodeId, attributes) => {
        const active = !activeNodes || activeNodes.has(nodeId);
        graph.setNodeAttribute(nodeId, "color", active ? attributes.baseColor : NODE_DIMMED);
        graph.setNodeAttribute(
          nodeId,
          "size",
          nodeId === node ? Math.max(attributes.baseSize + 2, 9) : attributes.baseSize,
        );
        renderer.setNodeState(nodeId, { isHighlighted: nodeId === node });
      });

      graph.forEachEdge((edgeId, attributes, source, target) => {
        const active = !activeNodes || (activeNodes.has(source) && activeNodes.has(target));
        const plainColor = active
          ? attributes.basePlainColor
          : attributes.adjacency === "gap"
            ? TRANSPARENT
            : OBSERVED_DIMMED;
        const dashColor = active ? attributes.baseDashColor : GAP_DIMMED;

        graph.setEdgeAttribute(edgeId, "plainColor", plainColor);
        graph.setEdgeAttribute(edgeId, "dashColor", dashColor);
      });

      renderer.refresh({ skipIndexation: true });
      setSelectedNode(node);
    }

    renderer.on("clickNode", ({ node }) => {
      onSelectEdge?.(null);
      focusNode(node);
    });
    renderer.on("clickEdge", ({ edge }) => {
      const [source, target] = graph.extremities(edge);
      const attributes = graph.getEdgeAttributes(edge);
      focusNode(null);
      onSelectEdge?.({
        source,
        target,
        observations: attributes.observations,
        adjacency: attributes.adjacency,
      });
    });
    renderer.on("clickStage", () => {
      focusNode(null);
      onSelectEdge?.(null);
    });

    const inferred = forceAtlas2.inferSettings(graph);
    const layout = new FA2Layout(graph, {
      settings: {
        ...inferred,
        barnesHutOptimize: graph.order > 500,
        gravity: 1,
        scalingRatio: Math.max(2, inferred.scalingRatio ?? 1),
      },
    });

    const layoutStarted = performance.now();
    layout.start();
    const stopTimer = window.setTimeout(() => {
      layout.stop();
      const layoutRunMs = performance.now() - layoutStarted;
      renderer.getCamera().reset({ duration: 350 });
      const completedTelemetry: RendererTelemetry = {
        nodeCount: graph.order,
        edgeCount: graph.size,
        graphBuildMs,
        rendererInitMs,
        layoutRunMs,
      };
      setTelemetry(completedTelemetry);
      onTelemetry?.(completedTelemetry);
    }, graph.order > 1500 ? 3200 : 2200);

    return () => {
      window.clearTimeout(stopTimer);
      layout.kill();
      renderer.kill();
      rendererRef.current = null;
      graphRef.current = null;
    };
  }, [data, onTelemetry, onSelectEdge]);

  function resetView() {
    rendererRef.current?.getCamera().reset({ duration: 350 });
  }

  function clearSelection() {
    const renderer = rendererRef.current;
    const graph = graphRef.current;
    if (!renderer || !graph) return;

    graph.forEachNode((nodeId, attributes) => {
      graph.setNodeAttribute(nodeId, "color", attributes.baseColor);
      graph.setNodeAttribute(nodeId, "size", attributes.baseSize);
      renderer.setNodeState(nodeId, { isHighlighted: false });
    });

    graph.forEachEdge((edgeId, attributes) => {
      graph.setEdgeAttribute(edgeId, "plainColor", attributes.basePlainColor);
      graph.setEdgeAttribute(edgeId, "dashColor", attributes.baseDashColor);
    });

    renderer.refresh({ skipIndexation: true });
    setSelectedNode(null);
  }

  return (
    <section
      className="panel topology-panel"
      aria-label="Interactive topology graph"
      data-renderer-ready={telemetry ? "true" : "false"}
      data-renderer-nodes={telemetry?.nodeCount ?? data.nodes.length}
      data-renderer-edges={telemetry?.edgeCount ?? data.edges.length}
      data-renderer-graph-build-ms={telemetry?.graphBuildMs ?? ""}
      data-renderer-init-ms={telemetry?.rendererInitMs ?? ""}
      data-renderer-layout-ms={telemetry?.layoutRunMs ?? ""}
    >
      <div className="topology-toolbar">
        <div>
          <p className="eyebrow">Sigma.js WebGL topology</p>
          <strong>
            {data.nodes.length.toLocaleString()} nodes · {data.edges.length.toLocaleString()} edges
          </strong>
        </div>
        <div className="topology-toolbar-actions">
          {selectedNode && (
            <button className="secondary-button" type="button" onClick={clearSelection}>
              Clear selection
            </button>
          )}
          <button className="secondary-button" type="button" onClick={resetView}>
            Fit graph
          </button>
        </div>
      </div>

      <div className="topology-canvas-wrap">
        <div ref={containerRef} className="topology-canvas" />
        <div className="topology-canvas-key" aria-label="Graph semantics">
          <span><i className="link-swatch observed" aria-hidden="true" />Observed</span>
          <span><i className="link-swatch gap" aria-hidden="true" />Gap</span>
        </div>
      </div>

      <div className="topology-status">
        <span>{data.coverage_actual.toFixed(3)}% actual coverage</span>
        <span>{data.resolution}</span>
        <span>{data.filters.include_gaps ? "gaps included" : "gaps hidden"}</span>
      </div>

      {selectedNodeData && (
        <aside className="node-inspector" aria-live="polite">
          <div>
            <span className="metric-label">Selected router</span>
            <strong>{selectedNodeData.id}</strong>
          </div>
          <div>
            <span className="metric-label">Observations</span>
            <strong>{selectedNodeData.observations.toLocaleString()}</strong>
          </div>
          <p>Click the canvas background or use Clear selection to restore the full topology.</p>
        </aside>
      )}
    </section>
  );
}
