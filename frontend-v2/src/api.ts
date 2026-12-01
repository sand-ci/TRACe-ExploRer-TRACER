import type {
  AddressFamily,
  HealthResponse,
  AsnLabelsResponse,
  RouteListResponse,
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
  if (query.src) params.set("src", query.src);
  if (query.dest) params.set("dest", query.dest);

  if (query.family === "ipv4") {
    params.set("ipv6", "false");
  } else if (query.family === "ipv6") {
    params.set("ipv6", "true");
  }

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

  if (query.family === "ipv4") {
    params.set("ipv6", "false");
  } else if (query.family === "ipv6") {
    params.set("ipv6", "true");
  }
  if (query.src) params.set("src", query.src);
  if (query.dest) params.set("dest", query.dest);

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
  if (query.src) params.set("src", query.src);
  if (query.dest) params.set("dest", query.dest);
  if (query.cursor) params.set("cursor", query.cursor);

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
