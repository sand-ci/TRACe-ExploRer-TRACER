import type { TopologyEdge, TopologyNode, TopologyResponse } from "./types";

export type RendererLabProfile = "semantic" | "overview" | "full" | "stress";

export interface RendererLabProfileInfo {
  id: RendererLabProfile;
  label: string;
  nodes: number;
  edges: number;
  purpose: string;
}

export const rendererLabProfiles: RendererLabProfileInfo[] = [
  {
    id: "semantic",
    label: "Semantic fixture",
    nodes: 10,
    edges: 12,
    purpose: "Visual QA for observed/gap edges and source/destination roles.",
  },
  {
    id: "overview",
    label: "90% one-hour envelope",
    nodes: 1113,
    edges: 1831,
    purpose: "Measured normal overview size from the production baseline.",
  },
  {
    id: "full",
    label: "100% one-hour envelope",
    nodes: 1680,
    edges: 5981,
    purpose: "Measured full one-hour production graph size.",
  },
  {
    id: "stress",
    label: "2× engineering stress",
    nodes: 3400,
    edges: 12000,
    purpose: "Engineering margin only; not a 24-hour production prediction.",
  },
];

function seededRandom(seed: number) {
  let state = seed >>> 0;
  return () => {
    state = (1664525 * state + 1013904223) >>> 0;
    return state / 0x100000000;
  };
}

function nodeId(index: number): string {
  const third = Math.floor(index / 250);
  const fourth = (index % 250) + 1;
  return `198.51.${third}.${fourth}`;
}

function syntheticTopology(nodeCount: number, edgeCount: number): TopologyResponse {
  const random = seededRandom(nodeCount * 100003 + edgeCount);
  const nodes: TopologyNode[] = Array.from({ length: nodeCount }, (_, index) => ({
    id: nodeId(index),
    observations: Math.max(1, Math.round(8000 / (1 + Math.log2(index + 2)))),
  }));

  const edges: TopologyEdge[] = [];
  for (let index = 0; index < edgeCount; index += 1) {
    const sourceIndex =
      index < nodeCount ? index : Math.floor(random() * nodeCount);
    let targetIndex =
      index < nodeCount ? (index + 1) % nodeCount : Math.floor(random() * nodeCount);

    if (targetIndex === sourceIndex) {
      targetIndex = (targetIndex + 1) % nodeCount;
    }

    const observations = Math.max(
      1,
      Math.round(2500 * Math.pow(1 - index / Math.max(1, edgeCount), 2) + random() * 25),
    );

    edges.push({
      source: nodeId(sourceIndex),
      target: nodeId(targetIndex),
      observations,
      adjacency: "observed",
      rtt_to_ms: {
        min: Number((2 + random() * 20).toFixed(2)),
        max: Number((25 + random() * 80).toFixed(2)),
      },
    });
  }

  const totalObservations = edges.reduce((sum, edge) => sum + edge.observations, 0);

  return {
    window: { start: "synthetic", end: "synthetic" },
    resolution: "rollup_1m",
    coverage_requested: 100,
    coverage_actual: 100,
    filters: {
      ipv6: null,
      src: null,
      dest: null,
      include_gaps: false,
    },
    summary: {
      total_observations: totalObservations,
      returned_observations: totalObservations,
      total_edges: edges.length,
      returned_edges: edges.length,
      returned_nodes: nodes.length,
    },
    nodes,
    edges,
  };
}

function semanticFixture(): TopologyResponse {
  const ids = Array.from({ length: 10 }, (_, index) => nodeId(index));
  const nodes: TopologyNode[] = ids.map((id, index) => ({
    id,
    observations: 1800 - index * 130,
  }));

  const rawEdges: Array<[number, number, number, "observed" | "gap" | "anomalous"]> = [
    [0, 1, 1450, "observed"],
    [1, 2, 1320, "observed"],
    [2, 4, 980, "gap"],
    [4, 6, 840, "observed"],
    [6, 9, 730, "observed"],
    [0, 3, 410, "observed"],
    [3, 5, 390, "observed"],
    [5, 7, 330, "observed"],
    [7, 9, 290, "observed"],
    [1, 3, 250, "observed"],
    [4, 7, 190, "observed"],
    [5, 8, 120, "anomalous"],
  ];

  const edges: TopologyEdge[] = rawEdges.map(([source, target, observations, adjacency]) => ({
    source: ids[source],
    target: ids[target],
    observations,
    adjacency,
    rtt_to_ms: { min: 4.2, max: 31.8 },
  }));

  const totalObservations = edges.reduce((sum, edge) => sum + edge.observations, 0);

  return {
    window: { start: "fixture", end: "fixture" },
    resolution: "edge_observations",
    coverage_requested: 100,
    coverage_actual: 100,
    filters: {
      ipv6: null,
      src: ids[0],
      dest: ids[9],
      include_gaps: true,
    },
    summary: {
      total_observations: totalObservations,
      returned_observations: totalObservations,
      total_edges: edges.length,
      returned_edges: edges.length,
      returned_nodes: nodes.length,
    },
    nodes,
    edges,
  };
}

export function buildRendererLabTopology(profile: RendererLabProfile): TopologyResponse {
  switch (profile) {
    case "semantic":
      return semanticFixture();
    case "overview":
      return syntheticTopology(1113, 1831);
    case "full":
      return syntheticTopology(1680, 5981);
    case "stress":
      return syntheticTopology(3400, 12000);
  }
}
