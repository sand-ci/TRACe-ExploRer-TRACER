export type AddressFamily = "all" | "ipv4" | "ipv6";

export interface TopologyNode {
  id: string;
  observations: number;
}

export interface TopologyEdge {
  source: string;
  target: string;
  observations: number;
  adjacency?: "observed" | "gap" | "anomalous";
  rtt_to_ms: {
    min: number | null;
    max: number | null;
  };
}

export interface TopologyResponse {
  window: {
    start: string;
    end: string;
  };
  resolution: "rollup_1m" | "edge_observations";
  coverage_requested: number;
  coverage_actual: number;
  filters: {
    ipv6: boolean | null;
    src: string | null;
    dest: string | null;
    include_gaps: boolean;
  };
  summary: {
    total_observations: number;
    returned_observations: number;
    total_edges: number;
    returned_edges: number;
    returned_nodes: number;
  };
  nodes: TopologyNode[];
  edges: TopologyEdge[];
}
