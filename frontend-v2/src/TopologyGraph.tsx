import { useEffect, useRef, useState } from "react";

import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import FA2Layout from "graphology-layout-forceatlas2/worker";
import { layerBorder } from "@sigma/node-border";
import Sigma, { DEFAULT_STYLES } from "sigma";
import type { SigmaOptions } from "sigma/types";
import {
  extremityArrow,
  layerDashed,
  layerFill,
  layerPlain,
  sdfCircle,
  sdfDiamond,
} from "sigma/rendering";

import { canonicalIp } from "./ip";
import type {
  SelectedTopologyEdge,
  TopologyResponse,
  TraceDetailResponse,
} from "./types";

const NODE_DEFAULT = "#5b7dbe";
const NODE_DIMMED = "rgba(91, 125, 190, 0.08)";
const SOURCE = "#00d6e8";
const DESTINATION = "#ff8a00";
const OBSERVED = "#5b7dbe";
const OBSERVED_DIMMED = "rgba(91, 125, 190, 0.07)";
const GAP = "#7ea6d3";
const GAP_DIMMED = "rgba(126, 166, 211, 0.08)";
const GAP_ACTIVE = "rgba(126, 166, 211, 0.92)";
const ACTIVE = "#00d6e8";
const ACTIVE_DIM = "rgba(0, 214, 232, 0.34)";
const COMPARISON = "rgba(91, 125, 190, 0.82)";
const TRANSPARENT = "rgba(0, 0, 0, 0)";
// Before/after comparison: validated against the canvas and panel surfaces
// (worst all-pairs CVD dE 10.1, contrast >= 3:1); status is also given by
// edge width, legend text and hover text, never colour alone.
const CHANGE_GAINED = "#0aac23";
const CHANGE_LOST = "#e24d8b";
const CHANGE_SHARED = "rgba(138, 151, 171, 0.55)";
const CHANGE_MINOR = "rgba(138, 151, 171, 0.18)";

const CHANGE_LABEL: Record<string, string> = {
  gained: "Gained (after only)",
  lost: "Lost (before only)",
  shifted: "Share shifted",
  shared: "Unchanged",
  minor: "Minor in both periods",
};

function changeColor(change: string | undefined, fallback: string): string {
  if (change === "gained") return CHANGE_GAINED;
  if (change === "lost") return CHANGE_LOST;
  if (change === "shifted") return OBSERVED;
  if (change === "shared") return CHANGE_SHARED;
  if (change === "minor") return CHANGE_MINOR;
  return fallback;
}

// Nodes need more ink than edges to stay visible at router-marker sizes.
function nodeChangeColor(change: string | undefined): string {
  if (change === "gained") return CHANGE_GAINED;
  if (change === "lost") return CHANGE_LOST;
  if (change === "shifted") return NODE_DEFAULT;
  if (change === "shared") return "#8a97ab";
  return "rgba(138, 151, 171, 0.6)";
}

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
  shape: "circle" | "diamond";
  borderColor: string;
  outerBorderSize: number;
  innerBorderColor: string;
  innerBorderSize: number;
  labelClass: "key" | "normal";
}

interface RendererEdgeAttributes {
  size: number;
  baseSize: number;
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
  nodes: {
    shapes: [sdfCircle(), sdfDiamond({ cornerRadius: 0.08 })],
    variables: {
      borderColor: { type: "color", default: TRANSPARENT },
      outerBorderSize: { type: "number", default: 0 },
      innerBorderColor: { type: "color", default: TRANSPARENT },
      innerBorderSize: { type: "number", default: 0 },
    },
    layers: [
      // Base fill: layerBorder returns a fully transparent layer when its first
      // (attribute-driven) border size is ~0, which is every plain router node.
      // Without this layer those nodes are not drawn at all.
      layerFill({ color: { attribute: "color" } }),
      layerBorder({
        borders: [
          {
            size: { attribute: "outerBorderSize" },
            color: { attribute: "borderColor" },
            mode: "pixels",
          },
          {
            size: { attribute: "innerBorderSize" },
            color: { attribute: "innerBorderColor" },
            mode: "pixels",
          },
          { size: 0, color: { attribute: "color" }, fill: true },
        ],
      }),
    ],
  },
  edges: {
    extremities: [extremityArrow()],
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
  focusedNodeId?: string | null;
  selectedEdge?: SelectedTopologyEdge | null;
  routeDetail?: TraceDetailResponse | null;
  comparisonRouteDetail?: TraceDetailResponse | null;
  traceDetail?: TraceDetailResponse | null;
  asnHolders?: Record<string, string>;
  onTelemetry?: (telemetry: RendererTelemetry) => void;
  onSelectNode?: (node: string | null) => void;
  onSelectEdge?: (edge: SelectedTopologyEdge | null) => void;
}

function scaledNodeSize(
  observations: number,
  maxObservations: number,
  isAsn: boolean,
): number {
  if (maxObservations <= 1) return isAsn ? 7 : 4;

  if (isAsn) {
    const ratio = Math.sqrt(observations / maxObservations);
    return 4.5 + ratio * 10.5;
  }

  const ratio = Math.log1p(observations) / Math.log1p(maxObservations);
  return 2.8 + ratio * 4.4;
}

function scaledEdgeSize(
  observations: number,
  minObservations: number,
  maxObservations: number,
): number {
  if (maxObservations <= minObservations) return 2;
  const minLog = Math.log1p(minObservations);
  const maxLog = Math.log1p(maxObservations);
  const ratio =
    (Math.log1p(observations) - minLog) / Math.max(0.001, maxLog - minLog);
  return 0.8 + ratio * 5.2;
}

interface EndpointRoleSets {
  sources: Set<string>;
  destinations: Set<string>;
}

/**
 * Endpoint markers from an explicit src/dest IP or from every endpoint a site
 * resolved to. Node IDs are canonical (compressed IPv6) while endpoint values
 * keep the producer's spelling, so both sides are canonicalized.
 */
export function endpointRoleSets(data: TopologyResponse): EndpointRoleSets {
  const sources = new Set<string>();
  const destinations = new Set<string>();
  if (data.filters.src) sources.add(canonicalIp(data.filters.src));
  if (data.filters.dest) destinations.add(canonicalIp(data.filters.dest));
  const resolution = data.site_resolution;
  for (const ip of resolution?.source?.ips_canonical ?? resolution?.source?.ips ?? []) {
    sources.add(canonicalIp(ip));
  }
  for (const ip of resolution?.destination?.ips_canonical ?? resolution?.destination?.ips ?? []) {
    destinations.add(canonicalIp(ip));
  }
  return { sources, destinations };
}

function roleForNode(id: string, roles: EndpointRoleSets): NodeRole {
  const canonical = canonicalIp(id);
  if (roles.sources.has(canonical)) return "source";
  if (roles.destinations.has(canonical)) return "destination";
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

function roleShape(role: NodeRole): "circle" | "diamond" {
  return role === "destination" ? "diamond" : "circle";
}

function roleBorder(role: NodeRole) {
  if (role === "source") {
    return {
      borderColor: SOURCE,
      outerBorderSize: 2.2,
      innerBorderColor: "#071b42",
      innerBorderSize: 1.1,
    };
  }
  if (role === "destination") {
    return {
      borderColor: DESTINATION,
      outerBorderSize: 2.4,
      innerBorderColor: "#071b42",
      innerBorderSize: 0.8,
    };
  }
  return {
    borderColor: TRANSPARENT,
    outerBorderSize: 0,
    innerBorderColor: TRANSPARENT,
    innerBorderSize: 0,
  };
}

interface NodePosition {
  x: number;
  y: number;
}

interface GraphBuildResult {
  graph: Graph<RendererNodeAttributes, RendererEdgeAttributes>;
  reusedPositions: number;
}

function buildGraph(
  data: TopologyResponse,
  previousPositions: ReadonlyMap<string, NodePosition> = new Map(),
): GraphBuildResult {
  const graph = new Graph<RendererNodeAttributes, RendererEdgeAttributes>({
    type: "directed",
    multi: true,
    allowSelfLoops: true,
  });

  const isAsn = data.resolution === "asn_observations";
  const sortedNodes = [...data.nodes].sort((a, b) => a.id.localeCompare(b.id));
  const maxNodeObservations = Math.max(
    1,
    ...sortedNodes.map((node) => node.observations),
  );
  const keyAsnIds = new Set(
    isAsn
      ? [...data.nodes]
          .sort(
            (a, b) =>
              b.observations - a.observations || a.id.localeCompare(b.id),
          )
          .slice(0, 10)
          .map((node) => node.id)
      : [],
  );

  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const denominator = Math.max(1, sortedNodes.length - 1);

  let reusedPositions = 0;
  const roles = endpointRoleSets(data);
  const isDiff = data.edges.some((edge) => edge.change !== undefined);

  sortedNodes.forEach((node, index) => {
    const angle = index * goldenAngle;
    const radius = 0.12 + Math.sqrt(index / denominator) * 0.88;
    const previous = previousPositions.get(node.id);
    if (previous) reusedPositions += 1;
    const role = isAsn ? "default" : roleForNode(node.id, roles);
    const baseSize = scaledNodeSize(
      node.observations,
      maxNodeObservations,
      isAsn,
    );
    const baseColor =
      role === "default" && isDiff ? nodeChangeColor(node.change) : roleColor(role);
    const roleBorderAttributes = roleBorder(role);
    // Routers that appeared or disappeared are the answer to "what changed":
    // draw them large enough to find without hovering.
    const changedNode = role === "default" && (node.change === "gained" || node.change === "lost");
    const size = changedNode ? Math.max(baseSize + 3, 9) : roleSize(role, baseSize);

    graph.addNode(node.id, {
      x: previous?.x ?? Math.cos(angle) * radius,
      y: previous?.y ?? Math.sin(angle) * radius,
      size,
      baseSize: size,
      color: baseColor,
      baseColor,
      label: node.id,
      observations: node.observations,
      role,
      shape: roleShape(role),
      ...roleBorderAttributes,
      labelClass: keyAsnIds.has(node.id) ? "key" : "normal",
    });
  });

  const validEdges = data.edges.filter(
    (edge) => graph.hasNode(edge.source) && graph.hasNode(edge.target),
  );
  const minEdgeObservations = Math.min(
    1,
    ...validEdges.map((edge) => edge.observations),
  );
  const maxEdgeObservations = Math.max(
    1,
    ...validEdges.map((edge) => edge.observations),
  );

  validEdges.forEach((edge, index) => {
    const adjacency = edge.adjacency ?? "observed";
    const isGap = adjacency === "gap";
    const isAnomalous = adjacency === "anomalous";
    const statusColor = edge.change ? changeColor(edge.change, OBSERVED) : null;
    const basePlainColor = isGap
      ? TRANSPARENT
      : isAnomalous
        ? "rgba(246, 196, 83, 0.42)"
        : statusColor ?? OBSERVED;
    // Gaps stay dashed in every state, including comparison colouring.
    const baseDashColor = isGap ? statusColor ?? GAP : TRANSPARENT;
    const emphasized = edge.change === "gained" || edge.change === "lost";
    const scaled = scaledEdgeSize(
      edge.observations,
      minEdgeObservations,
      maxEdgeObservations,
    );
    const size = emphasized ? Math.max(scaled + 1.5, 3) : scaled;

    graph.addDirectedEdgeWithKey(
      `edge-${index}-${edge.source}-${edge.target}-${adjacency}`,
      edge.source,
      edge.target,
      {
        size,
        baseSize: size,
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

  return { graph, reusedPositions };
}

function edgeKey(
  source: string,
  target: string,
  adjacency: string,
): string {
  return `${source}\u0000${target}\u0000${adjacency}`;
}

export default function TopologyGraph({
  data,
  focusedNodeId = null,
  selectedEdge = null,
  routeDetail = null,
  comparisonRouteDetail = null,
  traceDetail = null,
  asnHolders = {},
  onTelemetry,
  onSelectNode,
  onSelectEdge,
}: TopologyGraphProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<RendererSigma | null>(null);
  const graphRef = useRef<Graph<RendererNodeAttributes, RendererEdgeAttributes> | null>(
    null,
  );
  const previousPositionsRef = useRef<Map<string, NodePosition>>(new Map());
  const previousDataRef = useRef<TopologyResponse | null>(null);
  const onSelectNodeRef = useRef(onSelectNode);
  const onSelectEdgeRef = useRef(onSelectEdge);
  const onTelemetryRef = useRef(onTelemetry);
  const [telemetry, setTelemetry] = useState<RendererTelemetry | null>(null);
  const [reusedPositions, setReusedPositions] = useState(0);
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const [hoveredEdge, setHoveredEdge] = useState<SelectedTopologyEdge | null>(null);

  onSelectNodeRef.current = onSelectNode;
  onSelectEdgeRef.current = onSelectEdge;
  onTelemetryRef.current = onTelemetry;

  const isAsn = data.resolution === "asn_observations";
  const isDiff = data.edges.some((edge) => edge.change !== undefined);
  const diffGainedEdges = isDiff ? data.edges.filter((edge) => edge.change === "gained").length : 0;
  const diffLostEdges = isDiff ? data.edges.filter((edge) => edge.change === "lost").length : 0;

  useEffect(() => {
    const renderer = rendererRef.current;
    const graph = graphRef.current;
    if (!isAsn || !renderer || !graph) return;

    graph.forEachNode((nodeId) => {
      const holder = asnHolders[nodeId];
      const shortHolder =
        holder && holder.length > 28 ? `${holder.slice(0, 27)}…` : holder;
      graph.setNodeAttribute(
        nodeId,
        "label",
        shortHolder ? `${nodeId} · ${shortHolder}` : nodeId,
      );
    });
    renderer.refresh({ skipIndexation: true });
  }, [asnHolders, isAsn]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    setTelemetry(null);
    const graphBuildStarted = performance.now();
    const canReusePositions =
      previousDataRef.current !== null && previousDataRef.current !== data;
    const build = buildGraph(
      data,
      canReusePositions ? previousPositionsRef.current : new Map(),
    );
    previousDataRef.current = data;
    const graph = build.graph;
    const graphBuildMs = performance.now() - graphBuildStarted;
    graphRef.current = graph;
    setReusedPositions(build.reusedPositions);

    const sigmaOptions: RendererSigmaOptions = {
      primitives: rendererPrimitives,
      styles: {
        nodes: [
          DEFAULT_STYLES.nodes,
          {
            color: { attribute: "color" },
            size: { attribute: "size" },
            shape: { attribute: "shape" },
            label: { attribute: "label" },
            labelVisibility: "hidden",
            // Every visible label (key ASNs, hover, selected-edge endpoints,
            // route/trace overlays) uses light text on a dark backing; Sigma's
            // default black text is unreadable on the dark canvas.
            labelColor: "#d9ecff",
            labelSize: 11,
            labelBackgroundColor: "rgba(7, 20, 46, 0.86)",
            labelBackgroundPadding: 2,
          },
          {
            matchData: "labelClass",
            cases: {
              key: {
                labelVisibility: "visible",
                labelDepth: "topNodes",
              },
            },
          },
          {
            whenState: "isHovered",
            then: {
              labelVisibility: "visible",
              depth: "topNodes",
              labelDepth: "topNodes",
            },
          },
          {
            whenState: "isHighlighted",
            then: {
              color: "#f5f8ff",
              labelVisibility: "visible",
              depth: "topNodes",
              labelDepth: "topNodes",
            },
          },
        ],
        edges: [
          DEFAULT_STYLES.edges,
          {
            size: { attribute: "size" },
            color: { attribute: "plainColor" },
          },
          ...(isAsn ? [{ head: "arrow" as const }] : []),
        ],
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

    renderer.on("clickNode", ({ node }) => {
      onSelectNodeRef.current?.(node);
    });
    renderer.on("clickEdge", ({ edge }) => {
      const [source, target] = graph.extremities(edge);
      const attributes = graph.getEdgeAttributes(edge);
      onSelectEdgeRef.current?.({
        source,
        target,
        observations: attributes.observations,
        adjacency: attributes.adjacency,
      });
    });
    renderer.on("clickStage", () => {
      onSelectNodeRef.current?.(null);
      onSelectEdgeRef.current?.(null);
    });
    renderer.on("enterNode", ({ node }) => {
      setHoveredNodeId(node);
      setHoveredEdge(null);
    });
    renderer.on("leaveNode", ({ node }) => {
      setHoveredNodeId((current) => (current === node ? null : current));
    });
    renderer.on("enterEdge", ({ edge }) => {
      const [source, target] = graph.extremities(edge);
      const attributes = graph.getEdgeAttributes(edge);
      setHoveredNodeId(null);
      setHoveredEdge({
        source,
        target,
        observations: attributes.observations,
        adjacency: attributes.adjacency,
      });
    });
    renderer.on("leaveEdge", ({ edge }) => {
      const [source, target] = graph.extremities(edge);
      const attributes = graph.getEdgeAttributes(edge);
      setHoveredEdge((current) =>
        current &&
        current.source === source &&
        current.target === target &&
        current.adjacency === attributes.adjacency
          ? null
          : current,
      );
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
      onTelemetryRef.current?.(completedTelemetry);
    }, graph.order > 1500 ? 3200 : 2200);

    return () => {
      window.clearTimeout(stopTimer);
      layout.kill();

      const positions = new Map<string, NodePosition>();
      graph.forEachNode((nodeId, attributes) => {
        positions.set(nodeId, { x: attributes.x, y: attributes.y });
      });
      previousPositionsRef.current = positions;

      renderer.kill();
      rendererRef.current = null;
      graphRef.current = null;
    };
  }, [data]);

  useEffect(() => {
    const renderer = rendererRef.current;
    const graph = graphRef.current;
    if (!renderer || !graph) return;

    const overlayDetail = traceDetail ?? routeDetail;
    const overlayNodes = new Set<string>();
    const overlayEdges = new Set<string>();
    const comparisonNodes = new Set<string>();
    const comparisonEdges = new Set<string>();

    function collectOverlay(
      detail: TraceDetailResponse,
      nodes: Set<string>,
      edges: Set<string>,
    ) {
      if (isAsn) {
        for (const hop of detail.hops) {
          if (hop.asn !== null) nodes.add(`AS${hop.asn}`);
        }

        for (let index = 1; index < detail.hops.length; index += 1) {
          const relationship = detail.relationships[index];
          const fromAsn = detail.hops[index - 1]?.asn;
          const toAsn = detail.hops[index]?.asn;

          if (
            relationship?.adjacency === "observed" &&
            fromAsn !== null &&
            toAsn !== null &&
            fromAsn !== toAsn
          ) {
            edges.add(edgeKey(`AS${fromAsn}`, `AS${toAsn}`, "observed"));
          }
        }
      } else {
        // Graph node IDs are canonical; raw trace values may not be.
        nodes.add(canonicalIp(detail.src));
        for (const hop of detail.hops) nodes.add(canonicalIp(hop.ip));
        for (const relationship of detail.relationships) {
          edges.add(
            edgeKey(
              canonicalIp(relationship.from_ip),
              canonicalIp(relationship.to_ip),
              relationship.adjacency,
            ),
          );
        }
        if (detail.destination_reached) nodes.add(canonicalIp(detail.dest));
      }
    }

    if (overlayDetail) {
      collectOverlay(overlayDetail, overlayNodes, overlayEdges);
    }

    if (comparisonRouteDetail && !traceDetail) {
      collectOverlay(comparisonRouteDetail, comparisonNodes, comparisonEdges);
    }

    const neighborNodes =
      focusedNodeId && graph.hasNode(focusedNodeId)
        ? new Set([focusedNodeId, ...graph.neighbors(focusedNodeId)])
        : null;
    const hoverNeighborNodes =
      hoveredNodeId && graph.hasNode(hoveredNodeId)
        ? new Set([hoveredNodeId, ...graph.neighbors(hoveredNodeId)])
        : null;

    graph.forEachNode((nodeId, attributes) => {
      let color = attributes.baseColor;
      let size = attributes.baseSize;
      let highlighted = false;

      if (overlayDetail) {
        const onPath = overlayNodes.has(isAsn ? nodeId : canonicalIp(nodeId));
        const onComparison = comparisonNodes.has(isAsn ? nodeId : canonicalIp(nodeId));
        color = onPath
          ? !isAsn &&
            canonicalIp(nodeId) === canonicalIp(overlayDetail.dest) &&
            overlayDetail.destination_reached
            ? DESTINATION
            : ACTIVE
          : onComparison
            ? COMPARISON
            : NODE_DIMMED;
        size = onPath
          ? Math.max(attributes.baseSize + 2.5, 8)
          : onComparison
            ? Math.max(attributes.baseSize + 1.25, 6)
            : attributes.baseSize;
        highlighted = onPath;
      } else if (selectedEdge) {
        const active =
          nodeId === selectedEdge.source || nodeId === selectedEdge.target;
        color = active ? ACTIVE : NODE_DIMMED;
        size = active ? Math.max(attributes.baseSize + 2, 8) : attributes.baseSize;
        highlighted = active;
      } else if (neighborNodes) {
        const active = neighborNodes.has(nodeId);
        color = active ? (nodeId === focusedNodeId ? ACTIVE : attributes.baseColor) : NODE_DIMMED;
        size =
          nodeId === focusedNodeId
            ? Math.max(attributes.baseSize + 3, 9)
            : attributes.baseSize;
        highlighted = nodeId === focusedNodeId;
      } else if (hoveredEdge) {
        const active =
          nodeId === hoveredEdge.source || nodeId === hoveredEdge.target;
        color = active ? attributes.baseColor : NODE_DIMMED;
        size = active ? Math.max(attributes.baseSize + 1.5, 6) : attributes.baseSize;
        highlighted = active;
      } else if (hoverNeighborNodes) {
        const active = hoverNeighborNodes.has(nodeId);
        color = active ? attributes.baseColor : NODE_DIMMED;
        size =
          nodeId === hoveredNodeId
            ? Math.max(attributes.baseSize + 2, 7)
            : attributes.baseSize;
        highlighted = nodeId === hoveredNodeId;
      }

      graph.setNodeAttribute(nodeId, "color", color);
      graph.setNodeAttribute(nodeId, "size", size);
      renderer.setNodeState(nodeId, { isHighlighted: highlighted });
    });

    graph.forEachEdge((edgeId, attributes, source, target) => {
      let plainColor = attributes.basePlainColor;
      let dashColor = attributes.baseDashColor;
      let size = attributes.baseSize;

      if (overlayDetail) {
        const key = edgeKey(canonicalIp(source), canonicalIp(target), attributes.adjacency);
        const active = overlayEdges.has(key);
        const comparison = comparisonEdges.has(key);
        if (active) {
          plainColor = attributes.adjacency === "gap" ? TRANSPARENT : ACTIVE;
          dashColor = attributes.adjacency === "gap" ? GAP_ACTIVE : TRANSPARENT;
          size = Math.max(attributes.baseSize + 2.5, 4);
        } else if (comparison) {
          plainColor =
            attributes.adjacency === "gap" ? TRANSPARENT : COMPARISON;
          dashColor =
            attributes.adjacency === "gap" ? COMPARISON : TRANSPARENT;
          size = Math.max(attributes.baseSize + 1.25, 2.75);
        } else {
          plainColor =
            attributes.adjacency === "gap" ? TRANSPARENT : OBSERVED_DIMMED;
          dashColor =
            attributes.adjacency === "gap" ? GAP_DIMMED : TRANSPARENT;
        }
      } else if (selectedEdge) {
        const active =
          source === selectedEdge.source &&
          target === selectedEdge.target &&
          attributes.adjacency === selectedEdge.adjacency;
        if (active) {
          plainColor = attributes.adjacency === "gap" ? TRANSPARENT : ACTIVE;
          dashColor = attributes.adjacency === "gap" ? GAP_ACTIVE : TRANSPARENT;
          size = Math.max(attributes.baseSize + 2.5, 4);
        } else {
          plainColor =
            attributes.adjacency === "gap" ? TRANSPARENT : OBSERVED_DIMMED;
          dashColor =
            attributes.adjacency === "gap" ? GAP_DIMMED : TRANSPARENT;
        }
      } else if (neighborNodes) {
        const active = neighborNodes.has(source) && neighborNodes.has(target);
        plainColor = active
          ? attributes.basePlainColor
          : attributes.adjacency === "gap"
            ? TRANSPARENT
            : OBSERVED_DIMMED;
        dashColor = active
          ? attributes.baseDashColor
          : attributes.adjacency === "gap"
            ? GAP_DIMMED
            : TRANSPARENT;
        if (active && (source === focusedNodeId || target === focusedNodeId)) {
          if (attributes.adjacency === "gap") {
            dashColor = GAP_ACTIVE;
          } else {
            plainColor = ACTIVE_DIM;
          }
          size = Math.max(attributes.baseSize + 1.25, 2.5);
        }
      } else if (hoveredEdge) {
        const active =
          source === hoveredEdge.source &&
          target === hoveredEdge.target &&
          attributes.adjacency === hoveredEdge.adjacency;
        plainColor = active
          ? attributes.adjacency === "gap"
            ? TRANSPARENT
            : ACTIVE_DIM
          : attributes.adjacency === "gap"
            ? TRANSPARENT
            : OBSERVED_DIMMED;
        dashColor = active
          ? attributes.adjacency === "gap"
            ? GAP_ACTIVE
            : TRANSPARENT
          : attributes.adjacency === "gap"
            ? GAP_DIMMED
            : TRANSPARENT;
        if (active) size = Math.max(attributes.baseSize + 1.25, 2.5);
      } else if (hoverNeighborNodes) {
        const directlyConnected =
          source === hoveredNodeId || target === hoveredNodeId;
        const active =
          directlyConnected && attributes.adjacency === "observed";
        plainColor = active
          ? ACTIVE_DIM
          : attributes.adjacency === "gap"
            ? TRANSPARENT
            : attributes.basePlainColor;
        dashColor =
          attributes.adjacency === "gap" ? attributes.baseDashColor : TRANSPARENT;
        if (active) size = Math.max(attributes.baseSize + 1.1, 2.25);
      }

      graph.setEdgeAttribute(edgeId, "plainColor", plainColor);
      graph.setEdgeAttribute(edgeId, "dashColor", dashColor);
      graph.setEdgeAttribute(edgeId, "size", size);
    });

    renderer.refresh({ skipIndexation: true });

    if (isAsn && focusedNodeId && graph.hasNode(focusedNodeId)) {
      const display = renderer.getNodeDisplayData(focusedNodeId);
      if (display) {
        const degree = graph.degree(focusedNodeId);
        const ratio = degree >= 12 ? 0.62 : degree >= 6 ? 0.5 : 0.4;
        void renderer.getCamera().animate(
          { x: display.x, y: display.y, ratio },
          { duration: 400, easing: "cubicInOut" },
        );
      }
    }
  }, [
    focusedNodeId,
    selectedEdge,
    routeDetail,
    comparisonRouteDetail,
    traceDetail,
    hoveredNodeId,
    hoveredEdge,
    isAsn,
  ]);

  const hoveredNode = hoveredNodeId
    ? data.nodes.find((node) => node.id === hoveredNodeId) ?? null
    : null;
  const hoveredEdgeData = hoveredEdge
    ? data.edges.find(
        (edge) =>
          edge.source === hoveredEdge.source &&
          edge.target === hoveredEdge.target &&
          (edge.adjacency ?? "observed") === hoveredEdge.adjacency,
      ) ?? null
    : null;

  const markerRoles = isAsn ? null : endpointRoleSets(data);
  const sourceMarkerCount = markerRoles
    ? data.nodes.filter((node) => markerRoles.sources.has(canonicalIp(node.id))).length
    : 0;
  const destinationMarkerCount = markerRoles
    ? data.nodes.filter((node) => markerRoles.destinations.has(canonicalIp(node.id))).length
    : 0;

  function resetView() {
    rendererRef.current?.getCamera().reset({ duration: 350 });
  }

  function fitFocusedNeighborhood() {
    const renderer = rendererRef.current;
    const graph = graphRef.current;
    if (
      !renderer ||
      !graph ||
      !focusedNodeId ||
      !graph.hasNode(focusedNodeId)
    ) {
      return;
    }

    const display = renderer.getNodeDisplayData(focusedNodeId);
    if (!display) return;

    const degree = graph.degree(focusedNodeId);
    const ratio = degree >= 12 ? 0.62 : degree >= 6 ? 0.5 : 0.4;

    void renderer.getCamera().animate(
      { x: display.x, y: display.y, ratio },
      { duration: 400, easing: "cubicInOut" },
    );
  }

  function returnToOverview() {
    onSelectNodeRef.current?.(null);
    onSelectEdgeRef.current?.(null);
    void rendererRef.current?.getCamera().reset({
      duration: 400,
      easing: "cubicInOut",
    });
  }

  return (
    <section
      id="topology-graph"
      className="panel topology-panel"
      aria-label="Interactive topology graph"
      data-renderer-ready={telemetry ? "true" : "false"}
      data-renderer-nodes={telemetry?.nodeCount ?? data.nodes.length}
      data-renderer-edges={telemetry?.edgeCount ?? data.edges.length}
      data-renderer-graph-build-ms={telemetry?.graphBuildMs ?? ""}
      data-renderer-init-ms={telemetry?.rendererInitMs ?? ""}
      data-renderer-layout-ms={telemetry?.layoutRunMs ?? ""}
      data-reused-node-positions={reusedPositions}
      data-position-seeding={reusedPositions > 0 ? "continuity" : "deterministic"}
      data-focused-node={focusedNodeId ?? ""}
      data-selected-edge={
        selectedEdge
          ? `${selectedEdge.source}->${selectedEdge.target}:${selectedEdge.adjacency}`
          : ""
      }
      data-route-overlay={routeDetail?.route_id ?? ""}
      data-comparison-route-overlay={comparisonRouteDetail?.route_id ?? ""}
      data-trace-overlay={traceDetail?.trace_id ?? ""}
      data-topology-mode={isAsn ? "asn" : isDiff ? "comparison" : "router"}
      data-diff-gained-edges={diffGainedEdges}
      data-diff-lost-edges={diffLostEdges}
      data-key-label-count={isAsn ? Math.min(10, data.nodes.length) : 0}
      data-asn-label-count={isAsn ? Object.keys(asnHolders).length : 0}
      data-directed-edges={isAsn ? "true" : "false"}
      data-source-marker="double-ring-circle"
      data-source-marker-count={sourceMarkerCount}
      data-destination-marker-count={destinationMarkerCount}
      data-destination-marker="diamond-terminal"
      data-selected-gap-style="dashed-blue-gray"
      data-hovered-gap-style="dashed-blue-gray"
    >
      <div className="topology-toolbar">
        <div>
          <p className="eyebrow">Topology canvas</p>
          <strong>
            {data.nodes.length.toLocaleString()} nodes ·{" "}
            {data.edges.length.toLocaleString()} edges
          </strong>
          <p className="topology-mode-hint">
            {isDiff && !traceDetail && !routeDetail
              ? "Before/after comparison: relationships seen in either period, coloured by change; gaps stay dashed."
              : traceDetail
              ? isAsn
                ? "Selected trace highlighted as observed inter-AS transitions."
                : "Selected trace highlighted; unrelated topology is dimmed."
              : routeDetail
                ? isAsn
                  ? "Selected route highlighted from its representative trace using observed inter-AS transitions."
                  : "Selected route highlighted using its representative raw trace."
                : selectedEdge
                ? "Selected relationship highlighted; choose a route and trace in the evidence drawer."
                : focusedNodeId
                  ? isAsn
                    ? "One-hop inter-AS neighborhood highlighted around the selected ASN."
                    : "One-hop neighborhood highlighted around the selected router."
                  : isAsn
                    ? "Top ASNs are labeled; arrows show observed transition direction."
                    : "Use the exploration panel to focus the graph."}
          </p>
        </div>
        <div className="topology-toolbar-actions">
          {isAsn && focusedNodeId && (
            <>
              <button
                className="secondary-button"
                type="button"
                onClick={fitFocusedNeighborhood}
              >
                Fit neighborhood
              </button>
              <button
                className="secondary-button"
                type="button"
                onClick={returnToOverview}
              >
                Return to overview
              </button>
            </>
          )}
          <button className="secondary-button" type="button" onClick={resetView}>
            Fit graph
          </button>
        </div>
      </div>

      <div className="topology-canvas-wrap">
        <div ref={containerRef} className="topology-canvas" />

        {(hoveredNode || hoveredEdge) && (
          <aside className="topology-hover-card" aria-live="polite">
            {hoveredNode ? (
              <>
                <span className="metric-label">
                  {isAsn ? "Hovered ASN" : "Hovered router"}
                </span>
                <code>{hoveredNode.id}</code>
                {isAsn && asnHolders[hoveredNode.id] && (
                  <strong>{asnHolders[hoveredNode.id]}</strong>
                )}
                <span>{hoveredNode.observations.toLocaleString()} observations</span>
                <small>
                  {graphRef.current?.degree(hoveredNode.id) ?? 0} visible relationships
                </small>
              </>
            ) : hoveredEdge ? (
              <>
                <span className="metric-label">Hovered relationship</span>
                <div className="topology-hover-path">
                  <code>{hoveredEdge.source}</code>
                  <span aria-hidden="true">→</span>
                  <code>{hoveredEdge.target}</code>
                </div>
                <span className={`adjacency-badge ${hoveredEdge.adjacency}`}>
                  {hoveredEdge.adjacency}
                </span>
                {hoveredEdgeData?.change && (
                  <span className={`change-badge ${hoveredEdgeData.change}`}>
                    {CHANGE_LABEL[hoveredEdgeData.change]}
                  </span>
                )}
                <span>{hoveredEdge.observations.toLocaleString()} observations</span>
                {!isAsn && hoveredEdgeData && (
                  <small>
                    Source RTT to target{" "}
                    {hoveredEdgeData.rtt_to_ms.min === null &&
                    hoveredEdgeData.rtt_to_ms.max === null
                      ? "not available"
                      : `${hoveredEdgeData.rtt_to_ms.min ?? "?"}–${hoveredEdgeData.rtt_to_ms.max ?? "?"} ms`}
                  </small>
                )}
              </>
            ) : null}
          </aside>
        )}

        <div className="topology-canvas-key" aria-label="Graph semantics">
          {isDiff && (
            <>
              <span>
                <i className="link-swatch change-gained" aria-hidden="true" />
                Gained (after only)
              </span>
              <span>
                <i className="link-swatch change-lost" aria-hidden="true" />
                Lost (before only)
              </span>
              <span>
                <i className="link-swatch change-shared" aria-hidden="true" />
                Unchanged
              </span>
            </>
          )}
          <span>
            <i className="link-swatch observed" aria-hidden="true" />
            {isAsn ? "Observed inter-AS" : isDiff ? "Share shifted" : "Observed"}
          </span>
          {!isAsn && (
            <span>
              <i className="link-swatch gap" aria-hidden="true" />
              Gap
            </span>
          )}
          {isAsn && <span>Arrows show transition direction</span>}
          {(selectedEdge || routeDetail || traceDetail) && (
            <span>
              <i className="link-swatch active" aria-hidden="true" />
              Selected path
            </span>
          )}
          {comparisonRouteDetail && !traceDetail && (
            <span>
              <i className="link-swatch comparison" aria-hidden="true" />
              Comparison route
            </span>
          )}
        </div>
      </div>

      <div className="topology-status" aria-label="Topology summary">
        <span>
          <strong>Coverage</strong> {data.coverage_actual.toFixed(3)}%
        </span>
        <span>
          <strong>Resolution</strong> {data.resolution}
        </span>
        <span>
          <strong>{isAsn ? "Inter-AS edges" : "Edges"}</strong>{" "}
          {data.summary.returned_edges.toLocaleString()} /{" "}
          {data.summary.total_edges.toLocaleString()}
        </span>
        <span>
          <strong>{isAsn ? "ASNs" : "Nodes"}</strong>{" "}
          {data.summary.returned_nodes.toLocaleString()}
        </span>
        <span>
          <strong>
            {isAsn ? "Inter-AS observations shown" : "Observations shown"}
          </strong>{" "}
          {data.summary.returned_observations.toLocaleString()}
        </span>
        <span>
          <strong>Semantics</strong>{" "}
          {isAsn
            ? "observed inter-AS only"
            : data.filters.include_gaps
              ? "gaps included"
              : "gaps hidden"}
        </span>
      </div>

    </section>
  );
}
