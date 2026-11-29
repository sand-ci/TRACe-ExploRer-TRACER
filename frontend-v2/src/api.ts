import type { AddressFamily, TopologyResponse } from "./types";

export interface TopologyQuery {
  start: string;
  end: string;
  coverage: number;
  family: AddressFamily;
  includeGaps: boolean;
}

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export async function fetchTopology(query: TopologyQuery): Promise<TopologyResponse> {
  const params = new URLSearchParams({
    start: query.start,
    end: query.end,
    coverage: String(query.coverage)
  });

  if (query.includeGaps) {
    params.set("include_gaps", "true");
  }

  if (query.family === "ipv4") {
    params.set("ipv6", "false");
  } else if (query.family === "ipv6") {
    params.set("ipv6", "true");
  }

  const response = await fetch(`${apiBaseUrl}/api/v2/topology?${params.toString()}`);
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Topology request failed (${response.status}): ${detail}`);
  }

  return (await response.json()) as TopologyResponse;
}
