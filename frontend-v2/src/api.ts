import type {
  AddressFamily,
  CorridorCompareResponse,
  CorridorSummaryResponse,
  CorridorsResponse,
  HealthResponse,
  AsnLabelsResponse,
  RouteListResponse,
  SitesResponse,
  TopologyAdjacency,
  TopologyResponse,
  TraceDetailResponse,
  TraceListResponse,
} from "./types";

export interface TopologyQuery {
  start: string;
  end: string;
  coverage: number;
  family: AddressFamily;
  includeGaps: boolean;
  src?: string;
  dest?: string;
  srcSite?: string;
  destSite?: string;
  srcNetsite?: string;
  destNetsite?: string;
}

export interface RouteQuery {
  start: string;
  end: string;
  fromIp?: string;
  toIp?: string;
  fromAsn?: number;
  toAsn?: number;
  adjacency?: TopologyAdjacency;
  src?: string;
  dest?: string;
  srcSite?: string;
  destSite?: string;
  srcNetsite?: string;
  destNetsite?: string;
  /** "observations" ranks by distinct traces; "route_id" is cursor order, not a ranking. */
  sort?: "route_id" | "observations";
  cursor?: string | null;
  limit?: number;
}

export interface TraceListQuery {
  start: string;
  end: string;
  routeId: string;
  cursor?: string | null;
  limit?: number;
}

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

function familyParam(params: URLSearchParams, family: AddressFamily) {
  if (family === "ipv4") params.set("ipv6", "false");
  else if (family === "ipv6") params.set("ipv6", "true");
}

/** One selector per corridor side: a normalized site or a raw producer netsite. */
export interface CorridorSides {
  srcSite?: string;
  destSite?: string;
  srcNetsite?: string;
  destNetsite?: string;
}

function sideParams(params: URLSearchParams, query: CorridorSides) {
  if (query.srcNetsite) params.set("src_netsite", query.srcNetsite);
  else if (query.srcSite) params.set("src_site", query.srcSite);
  if (query.destNetsite) params.set("dest_netsite", query.destNetsite);
  else if (query.destSite) params.set("dest_site", query.destSite);
}

function endpointParams(params: URLSearchParams, query: CorridorSides & { src?: string; dest?: string }) {
  sideParams(params, query);
  if (!query.srcNetsite && !query.srcSite && query.src) params.set("src", query.src);
  if (!query.destNetsite && !query.destSite && query.dest) params.set("dest", query.dest);
}

async function getJson<T>(path: string, label: string): Promise<T> {
  const response = await fetch(`${apiBaseUrl}${path}`);
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`${label} failed (${response.status}): ${detail}`);
  }
  return (await response.json()) as T;
}

export async function fetchTopology(query: TopologyQuery): Promise<TopologyResponse> {
  const params = new URLSearchParams({
    start: query.start,
    end: query.end,
    coverage: String(query.coverage),
  });

  if (query.includeGaps) {
    params.set("include_gaps", "true");
  }
  endpointParams(params, query);
  familyParam(params, query.family);

  return getJson<TopologyResponse>(
    `/api/v2/topology?${params.toString()}`,
    "Topology request",
  );
}

export async function fetchAsnTopology(query: TopologyQuery): Promise<TopologyResponse> {
  const params = new URLSearchParams({
    start: query.start,
    end: query.end,
    coverage: String(query.coverage),
  });

  familyParam(params, query.family);
  endpointParams(params, query);

  return getJson<TopologyResponse>(
    `/api/v2/topology/asn?${params.toString()}`,
    "ASN topology request",
  );
}



export async function fetchAsnLabels(asns: number[]): Promise<AsnLabelsResponse> {
  const params = new URLSearchParams();
  for (const asn of asns) params.append("asn", String(asn));

  return getJson<AsnLabelsResponse>(
    `/api/v2/asn/labels?${params.toString()}`,
    "ASN label request",
  );
}

export async function fetchRoutes(query: RouteQuery): Promise<RouteListResponse> {
  const params = new URLSearchParams({
    start: query.start,
    end: query.end,
    limit: String(query.limit ?? 25),
  });
  if (query.fromIp && query.toIp) {
    params.set("from_ip", query.fromIp);
    params.set("to_ip", query.toIp);
  }
  if (query.fromAsn !== undefined && query.toAsn !== undefined) {
    params.set("from_asn", String(query.fromAsn));
    params.set("to_asn", String(query.toAsn));
  }
  if (query.adjacency) params.set("adjacency", query.adjacency);
  endpointParams(params, query);
  if (query.sort) params.set("sort", query.sort);
  if (query.cursor && query.sort !== "observations") params.set("cursor", query.cursor);

  return getJson<RouteListResponse>(
    `/api/v2/routes?${params.toString()}`,
    "Route drill-down request",
  );
}

export async function fetchTraces(query: TraceListQuery): Promise<TraceListResponse> {
  const params = new URLSearchParams({
    start: query.start,
    end: query.end,
    route_id: query.routeId,
    limit: String(query.limit ?? 50),
  });
  if (query.cursor) params.set("cursor", query.cursor);

  return getJson<TraceListResponse>(
    `/api/v2/traces?${params.toString()}`,
    "Trace list request",
  );
}

export async function fetchTraceDetail(traceId: string): Promise<TraceDetailResponse> {
  return getJson<TraceDetailResponse>(
    `/api/v2/traces/${encodeURIComponent(traceId)}`,
    "Trace detail request",
  );
}


export async function fetchHealth(): Promise<HealthResponse> {
  return getJson<HealthResponse>("/api/v2/health", "Health request");
}


export interface SitesQuery {
  family: AddressFamily;
  /** Recent interactive directory window; defaults server-side to now-2h. */
  start?: string;
}

export async function fetchSites(query: SitesQuery): Promise<SitesResponse> {
  const params = new URLSearchParams({ limit: "500" });
  if (query.start) params.set("start", query.start);
  familyParam(params, query.family);
  return getJson<SitesResponse>(`/api/v2/sites?${params.toString()}`, "Site directory request");
}

export interface CorridorsQuery {
  start: string;
  end: string;
  family: AddressFamily;
  srcSite?: string;
  srcNetsite?: string;
}

/** Measured destinations for one source site in the investigation window. */
export async function fetchCorridors(query: CorridorsQuery): Promise<CorridorsResponse> {
  const params = new URLSearchParams({ start: query.start, end: query.end, limit: "100" });
  sideParams(params, { srcSite: query.srcSite, srcNetsite: query.srcNetsite });
  familyParam(params, query.family);
  return getJson<CorridorsResponse>(`/api/v2/corridors?${params.toString()}`, "Corridor discovery request");
}

export interface CorridorSummaryQuery extends CorridorSides {
  start: string;
  end: string;
  family: AddressFamily;
  routeLimit?: number;
  recentTraces?: number;
  buckets?: number;
}

export async function fetchCorridorSummary(
  query: CorridorSummaryQuery,
): Promise<CorridorSummaryResponse> {
  const params = new URLSearchParams({
    start: query.start,
    end: query.end,
    route_limit: String(query.routeLimit ?? 10),
    recent_traces: String(query.recentTraces ?? 8),
    buckets: String(query.buckets ?? 24),
  });
  sideParams(params, query);
  familyParam(params, query.family);
  return getJson<CorridorSummaryResponse>(
    `/api/v2/corridor/summary?${params.toString()}`,
    "Corridor summary request",
  );
}

export interface ComparePeriods {
  beforeStart: string;
  beforeEnd: string;
  afterStart: string;
  afterEnd: string;
}

export interface CorridorCompareQuery extends ComparePeriods, CorridorSides {
  family: AddressFamily;
}

export async function fetchCorridorCompare(query: CorridorCompareQuery): Promise<CorridorCompareResponse> {
  const params = new URLSearchParams({
    before_start: query.beforeStart,
    before_end: query.beforeEnd,
    after_start: query.afterStart,
    after_end: query.afterEnd,
  });
  sideParams(params, query);
  familyParam(params, query.family);
  return getJson<CorridorCompareResponse>(
    `/api/v2/corridor/compare?${params.toString()}`,
    "Corridor comparison request",
  );
}
