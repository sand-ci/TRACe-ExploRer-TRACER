import type { ComparePeriods } from "./api";
import type { AddressFamily, TopologyView } from "./types";

/**
 * Deep-linkable investigation state.
 *
 * Stable parameter names (also intended for ps-triage / triage_dashboard links):
 *   src_site, dest_site, src_netsite, dest_netsite, start, end, family, view,
 *   coverage (omitted = automatic), gaps, src, dest,
 *   before_start, before_end, after_start, after_end (corridor comparison)
 *
 * Each side takes one selector; precedence is site > netsite > IP.
 */
export interface InvestigationState {
  start: string;
  end: string;
  /** A fixed coverage percentage, or null for automatic (see effectiveCoverage). */
  coverage: number | null;
  view: TopologyView;
  family: AddressFamily;
  includeGaps: boolean;
  srcSite: string;
  destSite: string;
  /** Raw producer netsite (ps-triage corridor names), used when no site is set. */
  srcNetsite: string;
  destNetsite: string;
  src: string;
  dest: string;
  /** Present only when all four comparison bounds are set. */
  compare?: ComparePeriods | null;
}

export const DEFAULT_STATE: InvestigationState = {
  start: "now-1h",
  end: "now",
  coverage: null,
  view: "asn",
  family: "all",
  includeGaps: false,
  srcSite: "",
  destSite: "",
  srcNetsite: "",
  destNetsite: "",
  src: "",
  dest: "",
};

const COVERAGES = new Set([90, 95, 99, 100]);

/** Automatic coverage for the unscoped overview: the long tail of rare links is trimmed. */
export const OVERVIEW_COVERAGE = 90;
/** Automatic coverage once a site, netsite or IP is selected: the graph is small, and
 * rare links (a minority route, a reroute) are often what is being investigated. */
export const SCOPED_COVERAGE = 100;

/** The coverage to request: the fixed choice, else the automatic one for the scope. */
export function effectiveCoverage(choice: number | null, scoped: boolean): number {
  if (choice !== null) return choice;
  return scoped ? SCOPED_COVERAGE : OVERVIEW_COVERAGE;
}
const MAX_PARAM_LENGTH = 253;

function text(params: URLSearchParams, name: string): string | null {
  const value = params.get(name);
  if (value === null) return null;
  const trimmed = value.trim();
  return trimmed && trimmed.length <= MAX_PARAM_LENGTH ? trimmed : null;
}

export function readInvestigationState(search: string): {
  state: InvestigationState;
  hasCorridor: boolean;
} {
  const params = new URLSearchParams(search);
  const state: InvestigationState = { ...DEFAULT_STATE };

  state.start = text(params, "start") ?? state.start;
  state.end = text(params, "end") ?? state.end;

  const coverage = Number.parseInt(params.get("coverage") ?? "", 10);
  if (COVERAGES.has(coverage)) state.coverage = coverage;

  const view = params.get("view");
  if (view === "asn" || view === "router") state.view = view;

  const family = params.get("family");
  if (family === "all" || family === "ipv4" || family === "ipv6") state.family = family;

  state.includeGaps = params.get("gaps") === "1" && state.view === "router";
  state.srcSite = text(params, "src_site") ?? "";
  state.destSite = text(params, "dest_site") ?? "";
  // Several selectors on one side are ambiguous: site > netsite > IP.
  state.srcNetsite = state.srcSite ? "" : text(params, "src_netsite") ?? "";
  state.destNetsite = state.destSite ? "" : text(params, "dest_netsite") ?? "";
  state.src = state.srcSite || state.srcNetsite ? "" : text(params, "src") ?? "";
  state.dest = state.destSite || state.destNetsite ? "" : text(params, "dest") ?? "";
  const corridor = Boolean((state.srcSite || state.srcNetsite) && (state.destSite || state.destNetsite));

  const bounds = ["before_start", "before_end", "after_start", "after_end"].map((name) => text(params, name));
  state.compare =
    corridor && bounds.every(Boolean)
      ? {
          beforeStart: bounds[0] as string,
          beforeEnd: bounds[1] as string,
          afterStart: bounds[2] as string,
          afterEnd: bounds[3] as string,
        }
      : null;

  return { state, hasCorridor: corridor };
}

export function investigationSearch(state: InvestigationState, current: string): string {
  const params = new URLSearchParams(current);
  const managed = [
    "src_site", "dest_site", "src_netsite", "dest_netsite", "start", "end", "family", "view", "coverage", "gaps",
    "src", "dest", "before_start", "before_end", "after_start", "after_end",
  ];
  for (const name of managed) params.delete(name);

  if (state.srcSite) params.set("src_site", state.srcSite);
  else if (state.srcNetsite) params.set("src_netsite", state.srcNetsite);
  else if (state.src) params.set("src", state.src);
  if (state.destSite) params.set("dest_site", state.destSite);
  else if (state.destNetsite) params.set("dest_netsite", state.destNetsite);
  else if (state.dest) params.set("dest", state.dest);
  params.set("start", state.start);
  params.set("end", state.end);
  if (state.family !== DEFAULT_STATE.family) params.set("family", state.family);
  params.set("view", state.view);
  if (state.coverage !== null) params.set("coverage", String(state.coverage));
  if (state.includeGaps && state.view === "router") params.set("gaps", "1");
  if (state.compare && (state.srcSite || state.srcNetsite) && (state.destSite || state.destNetsite)) {
    params.set("before_start", state.compare.beforeStart);
    params.set("before_end", state.compare.beforeEnd);
    params.set("after_start", state.compare.afterStart);
    params.set("after_end", state.compare.afterEnd);
  }

  const result = params.toString();
  return result ? `?${result}` : "";
}

/** Record the loaded investigation in the address bar without adding history entries. */
export function writeInvestigationState(state: InvestigationState): void {
  const search = investigationSearch(state, window.location.search);
  if (search !== window.location.search) {
    window.history.replaceState(null, "", `${window.location.pathname}${search}${window.location.hash}`);
  }
}
