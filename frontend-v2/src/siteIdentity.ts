import type { CorridorSideFilters, IdentitySource, SiteResolutionSide } from "./types";

export interface ProvenanceLabel {
  short: string;
  description: string;
  tone: "authoritative" | "reviewed" | "producer" | "fallback";
}

const LABELS: Record<IdentitySource, ProvenanceLabel> = {
  cric_host: {
    short: "CRIC",
    description: "Host mapped to its resource centre by the bundled CRIC snapshot.",
    tone: "authoritative",
  },
  override: {
    short: "Reviewed override",
    description: "Explicit reviewed mapping for an endpoint CRIC does not cover.",
    tone: "reviewed",
  },
  raw_rcsite: {
    short: "Producer rcsite",
    description: "Resource-centre name reported by the measurement producer, not CRIC.",
    tone: "producer",
  },
  raw_netsite: {
    short: "Producer netsite",
    description: "Network site name reported by the measurement producer, not CRIC.",
    tone: "producer",
  },
  raw_site: {
    short: "Producer site",
    description: "Site name reported by the measurement producer, not CRIC.",
    tone: "producer",
  },
  host: {
    short: "Host name only",
    description: "No CRIC, override, or producer site; identified by host name alone.",
    tone: "fallback",
  },
  ip: {
    short: "IP only",
    description: "No metadata at all; identified by IP address alone.",
    tone: "fallback",
  },
};

export function provenance(source: IdentitySource | null | undefined): ProvenanceLabel {
  return source ? LABELS[source] : {
    short: "Unresolved",
    description: "No measured endpoint matched this site in the window.",
    tone: "fallback",
  };
}

export function isFallbackIdentity(source: IdentitySource | null | undefined): boolean {
  return source === "host" || source === "ip" || !source;
}

/** Parent site(s) of a netsite-scoped side, for "within ..." text. */
export function netsiteParents(side: SiteResolutionSide | null | undefined): string | null {
  if (!side || side.selector !== "netsite") return null;
  if (side.site_name) return side.site_name;
  const parents = side.parent_site_ids ?? [];
  return parents.length > 0 ? parents.join(", ") : null;
}

/** The selector value the user asked for on one corridor side (netsite or site). */
export function requestedSide(filters: CorridorSideFilters, side: "source" | "destination"): string {
  return side === "source"
    ? filters.src_netsite || filters.src_site || ""
    : filters.dest_netsite || filters.dest_site || "";
}
