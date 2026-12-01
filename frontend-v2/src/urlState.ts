import type { ComparePeriods } from "./api";
import type { AddressFamily, TopologyView } from "./types";

/**
 * Deep-linkable investigation state.
 *
 * Stable parameter names (also intended for ps-triage / triage_dashboard links):
 *   src_site, dest_site, start, end, family, view, coverage, gaps, src, dest,
 *   before_start, before_end, after_start, after_end (corridor comparison)
 */
export interface InvestigationState {
  start: string;
  end: string;
  coverage: number;
  view: TopologyView;
  family: AddressFamily;
  includeGaps: boolean;
  srcSite: string;
  destSite: string;
  src: string;
  dest: string;
  /** Present only when all four comparison bounds are set. */
  compare?: ComparePeriods | null;
}

export const DEFAULT_STATE: InvestigationState = {
  start: "now-1h",
  end: "now",
  coverage: 90,
  view: "asn",
  family: "all",
  includeGaps: false,
  srcSite: "",
  destSite: "",
  src: "",
  dest: "",
};

const COVERAGES = new Set([90, 95, 99, 100]);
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
  // A site and an IP on the same side are ambiguous; the site wins.
  state.src = state.srcSite ? "" : text(params, "src") ?? "";
  state.dest = state.destSite ? "" : text(params, "dest") ?? "";

  const bounds = ["before_start", "before_end", "after_start", "after_end"].map((name) => text(params, name));
  state.compare =
    state.srcSite && state.destSite && bounds.every(Boolean)
      ? {
          beforeStart: bounds[0] as string,
          beforeEnd: bounds[1] as string,
          afterStart: bounds[2] as string,
          afterEnd: bounds[3] as string,
        }
      : null;

  return { state, hasCorridor: Boolean(state.srcSite && state.destSite) };
}

export function investigationSearch(state: InvestigationState, current: string): string {
  const params = new URLSearchParams(current);
  const managed = [
    "src_site", "dest_site", "start", "end", "family", "view", "coverage", "gaps", "src", "dest",
    "before_start", "before_end", "after_start", "after_end",
  ];
  for (const name of managed) params.delete(name);

  if (state.srcSite) params.set("src_site", state.srcSite);
  if (state.destSite) params.set("dest_site", state.destSite);
  if (!state.srcSite && state.src) params.set("src", state.src);
  if (!state.destSite && state.dest) params.set("dest", state.dest);
  params.set("start", state.start);
  params.set("end", state.end);
  if (state.family !== DEFAULT_STATE.family) params.set("family", state.family);
  params.set("view", state.view);
  if (state.coverage !== DEFAULT_STATE.coverage) params.set("coverage", String(state.coverage));
  if (state.includeGaps && state.view === "router") params.set("gaps", "1");
  if (state.compare && state.srcSite && state.destSite) {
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
