export type AddressFamily = "all" | "ipv4" | "ipv6";
export type TopologyView = "router" | "asn";
export type TopologyAdjacency = "observed" | "gap" | "anomalous";

export interface TopologyNode {
  id: string;
  observations: number;
  /** Set only on a before/after comparison graph. */
  change?: CompareStatus;
}

export interface TopologyEdge {
  source: string;
  target: string;
  observations: number;
  adjacency?: TopologyAdjacency;
  /** Set only on a before/after comparison graph. */
  change?: CompareStatus;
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
    src_site?: string | null;
    dest_site?: string | null;
    src_netsite?: string | null;
    dest_netsite?: string | null;
    include_gaps: boolean;
  };
  site_resolution?: SiteResolution | null;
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
  /** "ps_asns" (Elasticsearch), "ripestat" (fallback) or "unresolved". */
  source?: string;
}

export interface AsnLabelsResponse {
  source: {
    name: string;
    index?: string;
    fallback?: string;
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
  /** Present only with sort=observations (a real distinct-trace ranking). */
  rank?: number;
  share_of_scanned_traces?: number;
}

export interface RouteRanking {
  basis: "distinct_traces";
  complete: boolean;
  traces_scanned: number;
  routes_found: number;
  scan_limit: number;
  scan_truncated: boolean;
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
    src_site?: string | null;
    dest_site?: string | null;
    src_netsite?: string | null;
    dest_netsite?: string | null;
    sort?: "route_id" | "observations";
  };
  ordering?: string;
  ranking?: RouteRanking | null;
  site_resolution?: SiteResolution | null;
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

// ---- Site-to-site investigation -------------------------------------------

export type IdentitySource =
  | "cric_host"
  | "override"
  | "raw_rcsite"
  | "raw_netsite"
  | "raw_site"
  | "host"
  | "ip";

export interface CricRecord {
  institute: string | null;
  description: string | null;
  country: string | null;
}

export interface SiteDirectoryEntry {
  site_id: string;
  site_name: string;
  identity_source: IdentitySource;
  identity_sources_seen: IdentitySource[];
  cric: CricRecord | null;
  source_trace_count: number;
  destination_trace_count: number;
  trace_count: number;
  source_endpoints: number;
  destination_endpoints: number;
  hosts: string[];
  ips: string[];
  netsites: string[];
  raw_sites: string[];
  raw_rcsites: string[];
  countries: string[];
  institutes: string[];
  address_families: string[];
  identity_conflicts: number;
  override_endpoints?: number;
  first_seen: string | null;
  last_seen: string | null;
}

export interface RetentionStatus {
  /** Effective observation-stream retention read from Elasticsearch (null = unbounded). */
  retention_hours: number | null;
  /** Human form, e.g. "10 days". */
  retention_label?: string;
  retention_source?: "data_stream_lifecycle" | "default";
  window_parsed: boolean;
  exceeds_retention: boolean | null;
  retention_horizon?: string;
  /** Where evidence actually starts (later than the horizon while retention fills up). */
  evidence_from?: string;
  message: string;
}

export interface CacheInfo {
  hit: boolean;
  age_seconds: number;
  ttl_seconds: number | null;
}

export interface SitesResponse {
  window: { start: string; end: string };
  diagnostics: {
    scan_truncated: boolean;
    matched_sites: number;
    limit_truncated: boolean;
    [key: string]: unknown;
  };
  cache?: CacheInfo;
  retention?: RetentionStatus;
  sites: SiteDirectoryEntry[];
}

export interface OverrideProvenance {
  matched_on: "host" | "ip";
  key: string;
  site_id: string;
  reason: string;
  reviewed_by: string;
  reviewed_at: string;
  reference: string | null;
  applied: boolean;
}

export interface ResolvedEndpoint {
  ip: string;
  ip_canonical: string | null;
  host: string | null;
  address_family: string | null;
  site_id: string;
  identity_source: IdentitySource;
  cric_rcsite: string | null;
  override: OverrideProvenance | null;
  raw: { site: string | null; netsite: string | null; rcsite: string | null };
  trace_count: number;
  first_seen: string | null;
  last_seen: string | null;
  historical_null_metadata: boolean;
  metadata_variants: number;
}

export interface SiteResolutionSide {
  /** Normalized site; for a netsite selector, its parent site when unique, else null. */
  site_id: string | null;
  /** "netsite" when the side was selected by the producer's raw netsite label. */
  selector?: "site" | "netsite";
  netsite?: string | null;
  netsites_matched?: string[];
  parent_site_ids?: string[];
  direction: "source" | "destination";
  resolved: boolean;
  site_name: string | null;
  identity_source: IdentitySource | null;
  identity_sources_seen: IdentitySource[];
  cric: CricRecord | null;
  hosts: string[];
  ips: string[];
  ips_canonical: string[];
  address_families: string[];
  endpoints: ResolvedEndpoint[];
  diagnostics: { scan_truncated: boolean; [key: string]: unknown };
}

export interface SiteResolution {
  source: SiteResolutionSide | null;
  destination: SiteResolutionSide | null;
  retention?: RetentionStatus;
}

export interface CorridorIdentity {
  site_id: string;
  site_name: string;
  identity_source: IdentitySource;
  identity_sources_seen?: IdentitySource[];
  cric: CricRecord | null;
}

export interface CorridorRow {
  source: CorridorIdentity;
  destination: CorridorIdentity;
  trace_count: number;
  host_pair_count: number;
  address_families: string[];
  first_seen: string | null;
  last_seen: string | null;
}

export interface CorridorsResponse {
  window: { start: string; end: string };
  diagnostics: { scan_truncated: boolean; [key: string]: unknown };
  site_resolution: SiteResolution;
  corridors: CorridorRow[];
}

export interface CorridorHop {
  ttl: number;
  ip: string;
  asn: number | null;
  source_rtt_ms: number | null;
}

export interface CorridorRoutePath {
  hops: CorridorHop[];
  relationships: TraceRelationship[];
  path_reconstruction: "complete" | "partial";
  gap_relationships: number;
  missing_hops: number;
  anomalous_relationships: number;
}

export interface CorridorRecentTrace {
  trace_id: string;
  timestamp: string | null;
  src: string | null;
  dest: string | null;
  ipv6: boolean | null;
  destination_reached: boolean;
}

export interface CorridorRoute {
  rank: number;
  route_id: string;
  legacy_route_sha1: string;
  src: string | null;
  src_canonical: string | null;
  src_host: string | null;
  dest: string | null;
  dest_canonical: string | null;
  dest_host: string | null;
  address_family: string;
  traces: number;
  share: number;
  destination_reached_traces: number;
  first_seen: string | null;
  last_seen: string | null;
  as_path: number[] | null;
  as_path_key: string | null;
  unknown_asn_replies: number | null;
  representative_trace_id: string | null;
  representative_destination_reached: boolean;
  path: CorridorRoutePath | null;
  recent_traces: CorridorRecentTrace[];
}

export interface AsPathGroup {
  rank: number;
  as_path_key: string;
  as_path: number[];
  traces: number;
  share: number;
  destination_reached_traces: number;
  route_variants: number;
  route_ids: string[];
  router_level_variation: boolean;
  first_seen: string | null;
  last_seen: string | null;
}

export interface CorridorHostPair {
  src_ip: string;
  src_host: string | null;
  dest_ip: string;
  dest_host: string | null;
  address_family: string;
  traces: number;
  destination_reached_traces: number;
  route_variants: number;
  first_seen: string | null;
  last_seen: string | null;
}

export interface CorridorTimelineBucket {
  start: string;
  end: string;
  traces: number;
  destination_reached_traces: number;
  routes: Record<string, number>;
  other_routes: number;
  as_paths: Record<string, number>;
  other_as_paths: number;
  unclassified_as_path: number;
}

/** Each corridor side is selected by exactly one of a site or a netsite. */
export interface CorridorSideFilters {
  src_site: string | null;
  dest_site: string | null;
  src_netsite?: string | null;
  dest_netsite?: string | null;
}

export type CorridorEmptyReason =
  | "source_site_unresolved"
  | "destination_site_unresolved"
  | "no_traces_in_window";

export interface CorridorSummaryResponse {
  window: { start: string; end: string };
  filters: CorridorSideFilters & { ipv6: boolean | null };
  site_resolution: SiteResolution;
  retention: RetentionStatus;
  empty_reason: CorridorEmptyReason | null;
  summary: {
    traces: number;
    host_pairs: number;
    route_variants: number;
    as_path_variants: number;
    destination_reached_traces: number;
    destination_reached_fraction: number | null;
    first_seen: string | null;
    last_seen: string | null;
  };
  ranking: {
    basis: "distinct_traces";
    complete: boolean;
    traces_scanned: number;
    scan_limit: number;
    scan_truncated: boolean;
    oldest_scanned: string | null;
    routes_returned: number;
  };
  as_path_grouping: {
    routes_with_paths: number;
    path_route_limit: number;
    traces_grouped: number;
    traces_ungrouped: number;
    coverage: number | null;
  };
  host_pairs: CorridorHostPair[];
  routes: CorridorRoute[];
  as_path_groups: AsPathGroup[];
  timeline: {
    basis: "requested_window" | "observed_span";
    bucket_seconds: number;
    route_ids: string[];
    as_path_keys: string[];
    buckets: CorridorTimelineBucket[];
  } | null;
}

// ---- Before/after corridor comparison ---------------------------------------

export type CompareStatus = "gained" | "lost" | "shifted" | "shared" | "minor";
export type CompareVerdictKind =
  | "as_path_change"
  | "router_change"
  | "share_shift"
  | "stable"
  | "insufficient_data";

export interface CompareSide {
  traces: number;
  share: number;
  median_source_rtt_ms?: number | null;
}

export interface CompareEvidence {
  trace_id: string;
  timestamp: string | null;
  period: "before" | "after";
}

export interface CompareItemBase {
  id: string;
  before: CompareSide;
  after: CompareSide;
  share_delta: number;
  status: CompareStatus;
  evidence?: CompareEvidence[];
}

export interface CompareRouter extends CompareItemBase {
  ip: string;
  asn: number | null;
}

export interface CompareRelationship extends CompareItemBase {
  from_ip: string;
  to_ip: string;
  adjacency: "observed" | "gap";
}

export interface CompareAsn extends CompareItemBase {
  asn: number;
}

export interface CompareTransition extends CompareItemBase {
  from_asn: number;
  to_asn: number;
}

export interface ComparePairRow {
  src_ip: string;
  src_host: string | null;
  dest_ip: string;
  dest_host: string | null;
  address_family: string;
  traces: number;
}

export interface ComparePeriod {
  start: string;
  end: string;
  host_pairs_measured: number;
  traces_measured: number;
  traces_compared: number;
  compared_fraction: number | null;
  excluded_host_pairs: ComparePairRow[];
  host_pairs_compared?: ComparePairRow[];
  traces?: number;
  destination_reached_traces?: number;
  destination_reached_fraction?: number | null;
}

export interface CompareCaveat {
  code: string;
  message: string;
  period?: "before" | "after";
}

export type CompareEmptyReason =
  | "source_site_unresolved"
  | "destination_site_unresolved"
  | "no_common_host_pairs"
  | "no_traces_in_periods";

export interface CorridorCompareResponse {
  filters: CorridorSideFilters & {
    ipv6: boolean | null;
    before: { start: string; end: string };
    after: { start: string; end: string };
  };
  parameters: { min_share: number; absent_share: number; common_host_pairs: boolean };
  site_resolution: SiteResolution;
  periods_overlap: boolean;
  retention: { before: RetentionStatus; after: RetentionStatus };
  empty_reason: CompareEmptyReason | null;
  periods: { before?: ComparePeriod; after?: ComparePeriod };
  verdict: {
    kind: CompareVerdictKind;
    as_level_changes?: number;
    router_level_changes?: number;
    shifted_items?: number;
    caveats: CompareCaveat[];
  };
  asns: CompareAsn[];
  as_transitions: CompareTransition[];
  routers: CompareRouter[];
  relationships: CompareRelationship[];
  gaps: CompareRelationship[];
}
