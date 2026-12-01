export type AddressFamily = "all" | "ipv4" | "ipv6";
export type TopologyView = "router" | "asn";
export type TopologyAdjacency = "observed" | "gap" | "anomalous";

export interface TopologyNode {
  id: string;
  observations: number;
}

export interface TopologyEdge {
  source: string;
  target: string;
  observations: number;
  adjacency?: TopologyAdjacency;
  rtt_to_ms: {
    min: number | null;
    max: number | null;
  };
}

export interface SelectedTopologyEdge {
  source: string;
  target: string;
  observations: number;
  adjacency: TopologyAdjacency;
  kind?: TopologyView;
}

export interface TopologyResponse {
  window: {
    start: string;
    end: string;
  };
  resolution: "rollup_1m" | "edge_observations" | "asn_observations";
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

export interface AsnLabel {
  asn: number;
  holder: string | null;
}

export interface AsnLabelsResponse {
  source: {
    name: "RIPEstat";
    endpoint: "as-overview";
    semantics: string;
    cache_ttl_seconds: number;
  };
  labels: AsnLabel[];
}

export interface ObservationSource {
  name: "edge_observations";
  retention: string;
  historical_completeness: string;
}

export interface RouteSummary {
  route_id: string;
  legacy_route_sha1: string;
  src: string | null;
  dest: string | null;
  ipv6: boolean | null;
  observations: number;
  first_seen: string | null;
  last_seen: string | null;
  representative_trace_id: string | null;
}

export interface RouteListResponse {
  window: {
    start: string;
    end: string;
  };
  source: ObservationSource;
  filters: {
    from_ip: string | null;
    to_ip: string | null;
    adjacency: TopologyAdjacency | null;
    src: string | null;
    dest: string | null;
    ipv6: boolean | null;
    route_id: string | null;
    from_asn?: number | null;
    to_asn?: number | null;
  };
  summary: {
    returned_routes: number;
  };
  routes: RouteSummary[];
  next_cursor: string | null;
}

export interface TraceSummary {
  trace_id: string;
  timestamp: string | null;
  route_id: string | null;
  legacy_route_sha1: string;
  src: string | null;
  dest: string | null;
  ipv6: boolean | null;
  destination_reached: boolean | null;
}

export interface TraceListResponse {
  window: {
    start: string;
    end: string;
  };
  source: ObservationSource;
  filters: {
    route_id: string | null;
    from_ip: string | null;
    to_ip: string | null;
    adjacency: TopologyAdjacency | null;
    src: string | null;
    dest: string | null;
    ipv6: boolean | null;
  };
  summary: {
    returned_traces: number;
  };
  traces: TraceSummary[];
  next_cursor: string | null;
}

export interface TraceHop {
  ttl: number;
  ip: string;
  asn: number | null;
  rtt_ms: number | null;
}

export interface TraceRelationship {
  from_ip: string;
  to_ip: string;
  from_ttl: number;
  to_ttl: number;
  ttl_delta: number;
  adjacency: TopologyAdjacency;
  missing_hops: number;
}

export interface TraceDetailResponse {
  trace_id: string;
  timestamp: string | null;
  route_id: string;
  legacy_route_sha1: string;
  src: string;
  dest: string;
  ipv6: boolean;
  destination_reached: boolean;
  source: {
    name: "raw_ps_trace";
    index_pattern: string;
    authoritative: boolean;
  };
  hops: TraceHop[];
  relationships: TraceRelationship[];
}


export type HealthStatus = "ok" | "warning" | "critical" | "unknown";

export interface HealthCheck {
  name: string;
  status: "ok" | "warning" | "critical";
  message: string;
  [key: string]: unknown;
}

export interface HealthResponse {
  status: HealthStatus;
  reported_status: "ok" | "warning" | "critical" | null;
  checked_at: string | null;
  age_seconds: number | null;
  stale: boolean;
  checks: HealthCheck[];
  message: string;
}
