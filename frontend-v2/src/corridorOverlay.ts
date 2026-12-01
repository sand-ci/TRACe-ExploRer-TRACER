import type { CorridorRoute, TraceDetailResponse } from "./types";

/**
 * Adapt a corridor-summary route variant to the overlay shape TopologyGraph
 * already renders. The path is the representative trace reconstructed from
 * observation documents (canonical IPs, gaps kept as gaps, no synthetic
 * destination relationship), so it is marked non-authoritative: the raw trace
 * remains available through the route's recent traces.
 */
export function corridorRouteOverlay(route: CorridorRoute): TraceDetailResponse | null {
  if (!route.path) return null;
  return {
    trace_id: route.representative_trace_id ?? route.route_id,
    timestamp: route.last_seen,
    route_id: route.route_id,
    legacy_route_sha1: route.legacy_route_sha1,
    src: route.src_canonical ?? route.src ?? "",
    dest: route.dest_canonical ?? route.dest ?? "",
    ipv6: route.address_family === "ipv6",
    destination_reached: route.representative_destination_reached,
    source: { name: "raw_ps_trace", index_pattern: "edge-observation reconstruction", authoritative: false },
    hops: route.path.hops.map((hop) => ({
      ttl: hop.ttl,
      ip: hop.ip,
      asn: hop.asn,
      rtt_ms: hop.source_rtt_ms,
    })),
    relationships: route.path.relationships,
  };
}

export function asPathLabel(path: number[] | null | undefined, holders: Record<string, string>): string {
  if (!path || path.length === 0) return "No known ASN";
  return path
    .map((asn) => {
      const holder = holders[`AS${asn}`];
      return holder ? `AS${asn} ${holder.length > 22 ? `${holder.slice(0, 21)}…` : holder}` : `AS${asn}`;
    })
    .join(" → ");
}
