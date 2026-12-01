import type { ComparePeriods } from "./api";
import { canonicalIp } from "./ip";
import type {
  CompareStatus,
  CorridorCompareResponse,
  CorridorTimelineBucket,
  TopologyResponse,
} from "./types";

/**
 * Graph of exactly the compared evidence: every observed relationship and gap
 * seen in either period, tagged with its change status. Gaps keep adjacency
 * "gap" (always drawn dashed); nothing is inferred toward an unreached
 * destination because only measured relationships are present.
 */
export function compareTopology(compare: CorridorCompareResponse): TopologyResponse {
  const nodes = new Map<string, { observations: number; change?: CompareStatus }>();
  const routerStatus = new Map(compare.routers.map((r) => [canonicalIp(r.ip), r.status]));
  const edges = [...compare.relationships, ...compare.gaps].map((rel) => {
    const observations = Math.max(rel.before.traces, rel.after.traces);
    for (const ip of [rel.from_ip, rel.to_ip]) {
      const id = canonicalIp(ip);
      const current = nodes.get(id);
      nodes.set(id, {
        observations: (current?.observations ?? 0) + observations,
        change: routerStatus.get(id),
      });
    }
    return {
      source: canonicalIp(rel.from_ip),
      target: canonicalIp(rel.to_ip),
      observations,
      adjacency: rel.adjacency,
      change: rel.status,
      rtt_to_ms: { min: null, max: null },
    };
  });
  const total = edges.reduce((sum, edge) => sum + edge.observations, 0);
  return {
    window: { start: compare.filters.before.start, end: compare.filters.after.end },
    resolution: "edge_observations",
    coverage_requested: 100,
    coverage_actual: 100,
    filters: {
      ipv6: compare.filters.ipv6,
      src: null,
      dest: null,
      src_site: compare.filters.src_site,
      dest_site: compare.filters.dest_site,
      include_gaps: true,
    },
    site_resolution: compare.site_resolution,
    summary: {
      total_observations: total,
      returned_observations: total,
      total_edges: edges.length,
      returned_edges: edges.length,
      returned_nodes: nodes.size,
    },
    nodes: [...nodes].map(([id, value]) => ({ id, observations: value.observations, change: value.change })),
    edges,
  };
}

function iso(ms: number): string {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

/** Window bounds of the loaded corridor timeline, as epoch milliseconds. */
export function timelineBounds(buckets: CorridorTimelineBucket[]): { start: number; end: number } | null {
  if (buckets.length === 0) return null;
  const start = Date.parse(buckets[0].start);
  const end = Date.parse(buckets[buckets.length - 1].end);
  return Number.isFinite(start) && Number.isFinite(end) && end > start ? { start, end } : null;
}

/** Split [start, end) at `splitMs`: before = [start, split), after = [split, end). */
export function splitPeriods(start: number, end: number, splitMs: number): ComparePeriods {
  const split = Math.min(Math.max(splitMs, start + 60_000), end - 60_000);
  return { beforeStart: iso(start), beforeEnd: iso(split), afterStart: iso(split), afterEnd: iso(end) };
}

/** The last `hours` vs the preceding `hours`, ending at `end`. */
export function trailingPeriods(end: number, hours: number): ComparePeriods {
  const span = hours * 3_600_000;
  return {
    beforeStart: iso(end - 2 * span),
    beforeEnd: iso(end - span),
    afterStart: iso(end - span),
    afterEnd: iso(end),
  };
}
