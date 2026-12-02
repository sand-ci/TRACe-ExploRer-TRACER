import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  type ComparePeriods,
  fetchAsnLabels,
  fetchAsnTopology,
  fetchCorridorCompare,
  fetchCorridorSummary,
  fetchCorridors,
  fetchHealth,
  fetchSites,
  fetchTopology,
  fetchTraceDetail,
} from "./api";
import { compareTopology, splitPeriods, timelineBounds, trailingPeriods } from "./compareTopology";
import ContextInspector from "./ContextInspector";
import CorridorComparePanel from "./CorridorComparePanel";
import CorridorPanel from "./CorridorPanel";
import { corridorRouteOverlay } from "./corridorOverlay";
import DrilldownPanel from "./DrilldownPanel";
import HealthDrawer from "./HealthDrawer";
import HelpDrawer from "./HelpDrawer";
import { netsiteParents, provenance } from "./siteIdentity";
import type { SiteOption } from "./SitePicker";
import TopologyGraph from "./TopologyGraph";
import { effectiveCoverage, type InvestigationState, readInvestigationState, writeInvestigationState } from "./urlState";
import WorkspaceRail from "./WorkspaceRail";
import type {
  AddressFamily,
  CompareEvidence,
  CorridorCompareResponse,
  CorridorRecentTrace,
  CorridorRoute,
  CorridorRow,
  CorridorSummaryResponse,
  HealthResponse,
  HealthStatus,
  RouteSummary,
  SelectedTopologyEdge,
  SiteDirectoryEntry,
  SiteResolutionSide,
  SitesResponse,
  TopologyResponse,
  TopologyView,
  TraceDetailResponse,
} from "./types";

function validationEdgeRank(): number | null {
  const value = new URLSearchParams(window.location.search).get("validation_edge_rank");
  if (!value) return null;
  const rank = Number.parseInt(value, 10);
  return Number.isFinite(rank) && rank >= 1 ? rank : null;
}

function selectValidationEdge(
  data: TopologyResponse,
  rank: number,
  kind: TopologyView,
): SelectedTopologyEdge | null {
  const ordered = [...data.edges].sort(
    (a, b) =>
      b.observations - a.observations ||
      a.source.localeCompare(b.source) ||
      a.target.localeCompare(b.target),
  );
  const edge = ordered[rank - 1];
  return edge
    ? {
        source: edge.source,
        target: edge.target,
        observations: edge.observations,
        adjacency: edge.adjacency ?? "observed",
        kind,
      }
    : null;
}

function topologySnapshotFilename(view: TopologyView): string {
  const timestamp = new Date().toISOString().replace(/[:.]/g, "-");
  return `tracer-topology-${view}-${timestamp}.json`;
}

function directoryOption(site: SiteDirectoryEntry): SiteOption {
  return {
    site_id: site.site_id,
    site_name: site.site_name,
    identity_source: site.identity_source,
    search: [
      ...site.hosts,
      ...site.ips,
      ...site.institutes,
      ...site.countries,
      ...site.netsites,
      ...site.raw_rcsites,
      ...site.raw_sites,
    ],
    traces: site.trace_count,
    detail: `${site.hosts.length || site.ips.length} endpoint${(site.hosts.length || site.ips.length) === 1 ? "" : "s"}`,
  };
}

function corridorOption(row: CorridorRow, directory: Map<string, SiteOption>): SiteOption {
  const known = directory.get(row.destination.site_id);
  return {
    site_id: row.destination.site_id,
    site_name: row.destination.site_name,
    identity_source: row.destination.identity_source,
    search: known?.search ?? [],
    traces: row.trace_count,
    detail: `${row.host_pair_count} host pair${row.host_pair_count === 1 ? "" : "s"} · ${row.address_families.join(" + ")}`,
  };
}

function asnsFromCorridor(summary: CorridorSummaryResponse | null): number[] {
  if (!summary) return [];
  const values = new Set<number>();
  for (const group of summary.as_path_groups.slice(0, 12)) group.as_path.forEach((asn) => values.add(asn));
  for (const route of summary.routes) (route.as_path ?? []).forEach((asn) => values.add(asn));
  return [...values];
}

function asnsFromComparison(compare: CorridorCompareResponse | null): number[] {
  if (!compare) return [];
  const values = new Set<number>();
  for (const row of compare.asns) values.add(row.asn);
  for (const row of compare.as_transitions) {
    values.add(row.from_asn);
    values.add(row.to_asn);
  }
  for (const row of compare.routers) if (row.asn !== null) values.add(row.asn);
  return [...values];
}

function siteContextLabel(side: SiteResolutionSide | null | undefined, fallback: string | null): string {
  if (!side) return fallback || "";
  if (side.selector === "netsite") {
    const parents = netsiteParents(side);
    return `${side.netsite} (netsite${parents ? ` of ${parents}` : ""})`;
  }
  const label = provenance(side.identity_source);
  return `${side.site_name ?? side.site_id} (${label.short})`;
}

/** The parent site to widen a netsite scope to, when exactly one is known. */
function soleParent(side: SiteResolutionSide | null | undefined): string | null {
  if (!side || side.selector !== "netsite") return null;
  const parents = side.parent_site_ids ?? [];
  return parents.length === 1 ? parents[0] : null;
}

export default function App() {
  const initial = useMemo(() => readInvestigationState(window.location.search), []);
  const [start, setStart] = useState(initial.state.start);
  const [end, setEnd] = useState(initial.state.end);
  const [coverage, setCoverage] = useState<number | null>(initial.state.coverage);
  const [view, setView] = useState<TopologyView>(initial.state.view);
  const [family, setFamily] = useState<AddressFamily>(initial.state.family);
  const [sourceFilter, setSourceFilter] = useState(initial.state.src);
  const [destinationFilter, setDestinationFilter] = useState(initial.state.dest);
  const [sourceSite, setSourceSite] = useState(initial.state.srcSite);
  const [destinationSite, setDestinationSite] = useState(initial.state.destSite);
  const [sourceNetsite, setSourceNetsite] = useState(initial.state.srcNetsite);
  const [destinationNetsite, setDestinationNetsite] = useState(initial.state.destNetsite);
  const [includeGaps, setIncludeGaps] = useState(initial.state.includeGaps);
  const [data, setData] = useState<TopologyResponse | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<SelectedTopologyEdge | null>(null);
  const [focusedNode, setFocusedNode] = useState<string | null>(null);
  const [nodeSearch, setNodeSearch] = useState("");
  const [asnHolders, setAsnHolders] = useState<Record<string, string>>({});
  const [selectedRouteSummary, setSelectedRouteSummary] = useState<RouteSummary | null>(null);
  const [activeRouteDetail, setActiveRouteDetail] = useState<TraceDetailResponse | null>(null);
  const [comparisonRouteDetail, setComparisonRouteDetail] = useState<TraceDetailResponse | null>(null);
  const [activeTraceDetail, setActiveTraceDetail] = useState<TraceDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [healthOpen, setHealthOpen] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState<string | null>(null);

  // Site directory (recent window, cached server-side) and measured destinations.
  const [directory, setDirectory] = useState<SitesResponse | null>(null);
  const [directoryError, setDirectoryError] = useState<string | null>(null);
  const [measured, setMeasured] = useState<CorridorRow[] | null>(null);
  const [measuredLoading, setMeasuredLoading] = useState(false);
  const [measuredError, setMeasuredError] = useState<string | null>(null);
  const [measuredOnly, setMeasuredOnly] = useState(true);

  // Corridor investigation.
  const [corridor, setCorridor] = useState<CorridorSummaryResponse | null>(null);
  const [corridorError, setCorridorError] = useState<string | null>(null);
  const [corridorRoute, setCorridorRoute] = useState<CorridorRoute | null>(null);
  const [corridorTraceId, setCorridorTraceId] = useState<string | null>(null);
  const [corridorTraceDetail, setCorridorTraceDetail] = useState<TraceDetailResponse | null>(null);
  const [corridorTraceLoading, setCorridorTraceLoading] = useState(false);
  const [corridorTraceError, setCorridorTraceError] = useState<string | null>(null);
  const corridorTraceGeneration = useRef(0);
  const autoLoaded = useRef(false);

  // Before/after comparison.
  const [compareOpen, setCompareOpen] = useState(false);
  const [comparePeriods, setComparePeriods] = useState<ComparePeriods | null>(initial.state.compare ?? null);
  const [comparison, setComparison] = useState<CorridorCompareResponse | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [compareTraceId, setCompareTraceId] = useState<string | null>(null);
  const [compareTraceDetail, setCompareTraceDetail] = useState<TraceDetailResponse | null>(null);
  const [compareTraceLoading, setCompareTraceLoading] = useState(false);
  const [compareTraceError, setCompareTraceError] = useState<string | null>(null);
  const compareGeneration = useRef(0);
  const pendingCompare = useRef<ComparePeriods | null>(initial.state.compare ?? null);

  async function refreshHealth() {
    setHealthLoading(true);
    setHealthError(null);
    try {
      setHealth(await fetchHealth());
    } catch (err) {
      setHealth(null);
      setHealthError(
        err instanceof Error ? err.message : "Health request failed",
      );
    } finally {
      setHealthLoading(false);
    }
  }

  useEffect(() => {
    void refreshHealth();
    const interval = window.setInterval(() => {
      void refreshHealth();
    }, 300_000);
    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    let cancelled = false;
    setDirectoryError(null);
    fetchSites({ family })
      .then((response) => {
        if (!cancelled) setDirectory(response);
      })
      .catch((err) => {
        if (cancelled) return;
        setDirectory(null);
        setDirectoryError(err instanceof Error ? err.message : "Site directory unavailable");
      });
    return () => {
      cancelled = true;
    };
  }, [family]);

  useEffect(() => {
    if (!sourceSite && !sourceNetsite) {
      setMeasured(null);
      setMeasuredError(null);
      return;
    }
    let cancelled = false;
    setMeasuredLoading(true);
    setMeasuredError(null);
    // Debounced: the window inputs change on every keystroke.
    const timer = window.setTimeout(() => {
      fetchCorridors({
        start,
        end,
        family,
        srcSite: sourceSite || undefined,
        srcNetsite: sourceSite ? undefined : sourceNetsite || undefined,
      })
        .then((response) => {
          if (!cancelled) setMeasured(response.corridors);
        })
        .catch((err) => {
          if (cancelled) return;
          setMeasured(null);
          setMeasuredError(err instanceof Error ? err.message : "Corridor discovery failed");
        })
        .finally(() => {
          if (!cancelled) setMeasuredLoading(false);
        });
    }, 400);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [sourceSite, sourceNetsite, start, end, family]);

  const siteOptions = useMemo(
    () => (directory?.sites ?? []).map(directoryOption),
    [directory],
  );
  const siteOptionMap = useMemo(
    () => new Map(siteOptions.map((option) => [option.site_id, option])),
    [siteOptions],
  );
  const destinationOptions = useMemo(
    () => (measured ?? []).map((row) => corridorOption(row, siteOptionMap)),
    [measured, siteOptionMap],
  );

  const directoryStatus = directoryError
    ? "Site directory unavailable; a known site ID can still be typed."
    : directory
      ? `${directory.sites.length.toLocaleString()} sites measured in the last 2 h${
          directory.diagnostics.scan_truncated || directory.diagnostics.limit_truncated
            ? " (directory truncated)"
            : ""
        }; any site ID can be typed.`
      : "Loading recent site directory…";
  const destinationStatus = !sourceSite
    ? "Choose a source to list measured destinations."
    : measuredLoading
      ? "Finding destinations measured from the source…"
      : measuredError
        ? "Measured destinations unavailable; all recent sites are listed."
        : measured && measured.length > 0
          ? `${measured.length.toLocaleString()} destination${measured.length === 1 ? "" : "s"} measured from the source in this window.`
          : "No destinations measured from this source in this window.";

  const effectiveHealthStatus: HealthStatus =
    health?.status ?? "unknown";
  const healthLabel =
    effectiveHealthStatus === "ok"
      ? "Healthy"
      : effectiveHealthStatus === "warning"
        ? "Warning"
        : effectiveHealthStatus === "critical"
          ? "Critical"
          : "Unknown";

  function clearCorridorSelection() {
    corridorTraceGeneration.current += 1;
    setCorridorRoute(null);
    setCorridorTraceId(null);
    setCorridorTraceDetail(null);
    setCorridorTraceLoading(false);
    setCorridorTraceError(null);
  }

  function clearGraphSelection() {
    setFocusedNode(null);
    setSelectedEdge(null);
    setSelectedRouteSummary(null);
    setActiveRouteDetail(null);
    setComparisonRouteDetail(null);
    setActiveTraceDetail(null);
  }

  function clearCompareEvidence() {
    compareGeneration.current += 1;
    setCompareTraceId(null);
    setCompareTraceDetail(null);
    setCompareTraceLoading(false);
    setCompareTraceError(null);
  }

  function clearExploration() {
    clearGraphSelection();
    clearCorridorSelection();
    clearCompareEvidence();
  }

  /** The selected corridor sides: a site, else a netsite, per side. */
  function corridorSides() {
    const srcSite = sourceSite.trim();
    const destSite = destinationSite.trim();
    const srcNetsite = srcSite ? "" : sourceNetsite.trim();
    const destNetsite = destSite ? "" : destinationNetsite.trim();
    return {
      srcSite,
      destSite,
      srcNetsite,
      destNetsite,
      hasSource: Boolean(srcSite || srcNetsite),
      hasDestination: Boolean(destSite || destNetsite),
    };
  }

  /** Whether any side is narrowed to a site, netsite or exact IP (automatic coverage uses 100%). */
  function topologyScoped(): boolean {
    const sides = corridorSides();
    return sides.hasSource || sides.hasDestination || Boolean(sourceFilter.trim() || destinationFilter.trim());
  }

  function investigationState(compare: ComparePeriods | null): InvestigationState {
    const sides = corridorSides();
    return {
      start,
      end,
      coverage,
      view,
      family,
      includeGaps: view === "router" ? includeGaps : false,
      srcSite: sides.srcSite,
      destSite: sides.destSite,
      srcNetsite: sides.srcNetsite,
      destNetsite: sides.destNetsite,
      src: sides.hasSource ? "" : sourceFilter.trim(),
      dest: sides.hasDestination ? "" : destinationFilter.trim(),
      compare,
    };
  }

  async function runComparison(periods: ComparePeriods, corridorSummary: CorridorSummaryResponse | null = corridor) {
    if (!corridorSummary) return;
    const generation = ++compareGeneration.current;
    clearGraphSelection();
    clearCorridorSelection();
    setCompareTraceId(null);
    setCompareTraceDetail(null);
    setCompareTraceError(null);
    setComparePeriods(periods);
    setCompareOpen(true);
    setCompareLoading(true);
    setCompareError(null);
    writeInvestigationState(investigationState(periods));
    try {
      const result = await fetchCorridorCompare({
        ...periods,
        family,
        srcSite: corridorSummary.filters.src_site ?? undefined,
        destSite: corridorSummary.filters.dest_site ?? undefined,
        srcNetsite: corridorSummary.filters.src_netsite ?? undefined,
        destNetsite: corridorSummary.filters.dest_netsite ?? undefined,
      });
      if (compareGeneration.current !== generation) return;
      setComparison(result);
      const missing = asnsFromComparison(result).filter((asn) => !asnHolders[`AS${asn}`]);
      if (missing.length > 0) {
        void fetchAsnLabels(missing.slice(0, 100))
          .then((response) => {
            const holders = Object.fromEntries(
              response.labels
                .filter((label) => Boolean(label.holder))
                .map((label) => [`AS${label.asn}`, label.holder as string]),
            );
            setAsnHolders((current) => ({ ...current, ...holders }));
          })
          .catch(() => {
            // Holder names are supplementary.
          });
      }
    } catch (err) {
      if (compareGeneration.current !== generation) return;
      setComparison(null);
      setCompareError(err instanceof Error ? err.message : "Corridor comparison failed");
    } finally {
      if (compareGeneration.current === generation) setCompareLoading(false);
    }
  }

  function comparePresets(summary: CorridorSummaryResponse | null) {
    const bounds = timelineBounds(summary?.timeline?.buckets ?? []);
    const endMs = bounds?.end ?? Date.now();
    const presets: { label: string; periods: ComparePeriods }[] = [];
    if (bounds) {
      presets.push({
        label: "Split at midpoint",
        periods: splitPeriods(bounds.start, bounds.end, (bounds.start + bounds.end) / 2),
      });
    }
    presets.push({ label: "Last 6 h vs previous 6 h", periods: trailingPeriods(endMs, 6) });
    presets.push({ label: "Last 1 h vs previous 1 h", periods: trailingPeriods(endMs, 1) });
    return presets;
  }

  function openComparison() {
    if (compareOpen) {
      closeComparison();
      return;
    }
    const periods = comparePeriods ?? comparePresets(corridor)[0].periods;
    setComparePeriods(periods);
    void runComparison(periods);
  }

  function closeComparison() {
    compareGeneration.current += 1;
    setCompareOpen(false);
    setComparison(null);
    setCompareLoading(false);
    setCompareError(null);
    clearCompareEvidence();
    writeInvestigationState(investigationState(null));
  }

  function splitComparisonAt(bucketStart: string) {
    const bounds = timelineBounds(corridor?.timeline?.buckets ?? []);
    if (!bounds) return;
    void runComparison(splitPeriods(bounds.start, bounds.end, Date.parse(bucketStart)));
  }

  async function selectCompareEvidence(evidence: CompareEvidence | null) {
    const generation = ++compareGeneration.current;
    setCompareTraceId(evidence?.trace_id ?? null);
    setCompareTraceDetail(null);
    setCompareTraceError(null);
    if (!evidence) {
      setCompareTraceLoading(false);
      return;
    }
    setCompareTraceLoading(true);
    try {
      const detail = await fetchTraceDetail(evidence.trace_id);
      if (compareGeneration.current === generation) setCompareTraceDetail(detail);
    } catch (err) {
      if (compareGeneration.current === generation) {
        setCompareTraceError(err instanceof Error ? err.message : "Trace detail request failed");
      }
    } finally {
      if (compareGeneration.current === generation) setCompareTraceLoading(false);
    }
  }

  function focusNode(nodeId: string) {
    clearExploration();
    setFocusedNode(nodeId);
  }

  function selectRelationship(edge: SelectedTopologyEdge) {
    clearExploration();
    setSelectedEdge(edge);
  }

  function selectCorridorRoute(route: CorridorRoute | null) {
    clearGraphSelection();
    clearCorridorSelection();
    setCorridorRoute(route);
  }

  async function selectCorridorTrace(trace: CorridorRecentTrace | null) {
    const generation = ++corridorTraceGeneration.current;
    setCorridorTraceId(trace?.trace_id ?? null);
    setCorridorTraceDetail(null);
    setCorridorTraceError(null);
    if (!trace) {
      setCorridorTraceLoading(false);
      return;
    }
    setCorridorTraceLoading(true);
    try {
      const detail = await fetchTraceDetail(trace.trace_id);
      if (corridorTraceGeneration.current === generation) setCorridorTraceDetail(detail);
    } catch (err) {
      if (corridorTraceGeneration.current === generation) {
        setCorridorTraceError(err instanceof Error ? err.message : "Trace detail request failed");
      }
    } finally {
      if (corridorTraceGeneration.current === generation) setCorridorTraceLoading(false);
    }
  }

  function changeSourceSite(value: string) {
    setSourceSite(value);
    if (value) {
      setSourceFilter("");
      setSourceNetsite("");
    }
  }

  function changeDestinationSite(value: string) {
    setDestinationSite(value);
    if (value) {
      setDestinationFilter("");
      setDestinationNetsite("");
    }
  }

  function swapSites() {
    setSourceSite(destinationSite);
    setDestinationSite(sourceSite);
    setSourceNetsite(destinationNetsite);
    setDestinationNetsite(sourceNetsite);
  }

  async function loadTopology(event?: FormEvent) {
    event?.preventDefault();
    setLoading(true);
    setError(null);
    setCorridorError(null);
    clearExploration();
    // A new load replaces any comparison; a deep-linked one is re-run below.
    compareGeneration.current += 1;
    setCompareOpen(false);
    setComparison(null);
    setCompareError(null);
    const deepLinkedCompare = pendingCompare.current;
    pendingCompare.current = null;

    const sides = corridorSides();
    const isCorridor = sides.hasSource && sides.hasDestination;
    writeInvestigationState(investigationState(isCorridor ? deepLinkedCompare : null));

    try {
      const selectors = {
        srcSite: sides.srcSite || undefined,
        destSite: sides.destSite || undefined,
        srcNetsite: sides.srcNetsite || undefined,
        destNetsite: sides.destNetsite || undefined,
      };
      const query = {
        start,
        end,
        coverage: effectiveCoverage(coverage, topologyScoped()),
        family,
        includeGaps: view === "router" ? includeGaps : false,
        src: sides.hasSource ? undefined : sourceFilter.trim() || undefined,
        dest: sides.hasDestination ? undefined : destinationFilter.trim() || undefined,
        ...selectors,
      };
      const corridorRequest =
        isCorridor
          ? fetchCorridorSummary({ start, end, family, ...selectors }).catch((err) => {
              setCorridorError(err instanceof Error ? err.message : "Corridor summary request failed");
              return null;
            })
          : Promise.resolve(null);
      const [result, corridorResult] = await Promise.all([
        view === "asn" ? fetchAsnTopology(query) : fetchTopology(query),
        corridorRequest,
      ]);
      setData(result);
      setCorridor(corridorResult);
      setAsnHolders({});
      if (deepLinkedCompare && corridorResult && !corridorResult.empty_reason) {
        void runComparison(deepLinkedCompare, corridorResult);
      }

      const asns = new Set<number>(asnsFromCorridor(corridorResult));
      if (view === "asn") {
        for (const node of result.nodes) {
          const value = node.id.startsWith("AS") ? Number.parseInt(node.id.slice(2), 10) : Number.NaN;
          if (Number.isFinite(value) && value > 0) asns.add(value);
        }
      }
      if (asns.size > 0) {
        void fetchAsnLabels([...asns].slice(0, 100))
          .then((response) => {
            const holders = Object.fromEntries(
              response.labels
                .filter((label) => Boolean(label.holder))
                .map((label) => [`AS${label.asn}`, label.holder as string]),
            );
            setAsnHolders(holders);
          })
          .catch(() => {
            // ASN holder names are supplementary; topology remains usable without them.
          });
      }

      const edgeRank = validationEdgeRank();
      if (edgeRank !== null) {
        setSelectedEdge(selectValidationEdge(result, edgeRank, view));
      }
    } catch (err) {
      setData(null);
      setCorridor(null);
      setError(err instanceof Error ? err.message : "Topology request failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    // Deep links (for example from ps-triage) load immediately.
    if (autoLoaded.current) return;
    autoLoaded.current = true;
    const { state } = initial;
    if (state.srcSite || state.destSite || state.srcNetsite || state.destNetsite || state.src || state.dest) {
      void loadTopology();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function exportTopologySnapshot() {
    if (!data) return;

    const snapshot = {
      format: "tracer-topology-snapshot",
      version: 1,
      exported_at: new Date().toISOString(),
      query: {
        start,
        end,
        coverage: data.coverage_requested,
        coverage_mode: coverage === null ? "auto" : "fixed",
        view,
        family,
        include_gaps: view === "router" ? includeGaps : false,
        source: sourceFilter.trim() || null,
        destination: destinationFilter.trim() || null,
        source_site: data.filters.src_site ?? null,
        destination_site: data.filters.dest_site ?? null,
      },
      selection: {
        focused_node: focusedNode,
        edge: selectedEdge,
        route_id: selectedRouteSummary?.route_id ?? activeRouteDetail?.route_id ?? corridorRoute?.route_id ?? null,
        trace_id: activeTraceDetail?.trace_id ?? corridorTraceDetail?.trace_id ?? null,
      },
      topology: data,
    };

    const blob = new Blob([JSON.stringify(snapshot, null, 2) + "\n"], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = topologySnapshotFilename(view);
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }

  const corridorRouteDetail = corridorRoute ? corridorRouteOverlay(corridorRoute) : null;
  const graphRouteDetail = activeRouteDetail ?? corridorRouteDetail;
  const graphTraceDetail = activeTraceDetail ?? compareTraceDetail ?? corridorTraceDetail;
  const comparisonGraph = useMemo(
    () => (compareOpen && comparison && !comparison.empty_reason ? compareTopology(comparison) : null),
    [compareOpen, comparison],
  );
  const graphData = comparisonGraph ?? data;
  const siteContext = data?.site_resolution ?? null;
  // Parent sites for a netsite scope come from the loaded corridor or topology.
  const netsiteScope = corridor?.site_resolution ?? siteContext;

  function renderWorkspaceRail() {
    return (
      <WorkspaceRail
        start={start}
        end={end}
        coverage={coverage}
        autoCoverage={effectiveCoverage(null, topologyScoped())}
        view={view}
        family={family}
        sourceFilter={sourceFilter}
        destinationFilter={destinationFilter}
        sourceSite={sourceSite}
        destinationSite={destinationSite}
        sourceNetsite={sourceSite ? "" : sourceNetsite}
        destinationNetsite={destinationSite ? "" : destinationNetsite}
        sourceNetsiteParent={soleParent(netsiteScope?.source)}
        destinationNetsiteParent={soleParent(netsiteScope?.destination)}
        onSourceNetsiteChange={setSourceNetsite}
        onDestinationNetsiteChange={setDestinationNetsite}
        siteOptions={siteOptions}
        destinationOptions={destinationOptions}
        directoryStatus={directoryStatus}
        destinationStatus={destinationStatus}
        measuredDestinationsOnly={measuredOnly}
        observationRetention={directory?.retention?.retention_label ?? null}
        includeGaps={includeGaps}
        loading={loading}
        data={data}
        focusedNode={focusedNode}
        selectedEdge={selectedEdge}
        nodeSearch={nodeSearch}
        asnHolders={asnHolders}
        onStartChange={setStart}
        onEndChange={setEnd}
        onCoverageChange={setCoverage}
        onViewChange={(next) => {
          setView(next);
          if (next === "asn") setIncludeGaps(false);
        }}
        onFamilyChange={setFamily}
        onSourceFilterChange={setSourceFilter}
        onDestinationFilterChange={setDestinationFilter}
        onSourceSiteChange={changeSourceSite}
        onDestinationSiteChange={changeDestinationSite}
        onSwapSites={swapSites}
        onMeasuredDestinationsOnlyChange={setMeasuredOnly}
        onIncludeGapsChange={setIncludeGaps}
        onNodeSearchChange={setNodeSearch}
        onLoad={loadTopology}
        onFocusNode={focusNode}
        onSelectRelationship={selectRelationship}
        onClearExploration={clearExploration}
      />
    );
  }

  return (
    <main className="app-shell">
      <header className="app-header">
        <div className="brand-lockup">
          <img
            className="brand-mark"
            src="/tracer-v2-app-icon.svg"
            alt=""
            width="56"
            height="56"
          />
          <div>
            <p className="eyebrow">TRACER v2 · TRACe ExploRer</p>
            <div className="header-title-row">
              <h1>Topology explorer</h1>
              <span className="mode-badge">
                {corridor
                  ? "Site corridor"
                  : view === "asn"
                    ? "ASN overview"
                    : "Router topology"}
              </span>
            </div>
          </div>
        </div>
        <div className="header-meta">
          <div className="semantic-key" aria-label="Network link semantics">
            {view === "asn" ? (
              <>
                <span>
                  <i className="link-swatch observed" aria-hidden="true" />
                  Observed inter-AS transition
                </span>
                <span>Arrows show direction</span>
              </>
            ) : (
              <>
                <span>
                  <i className="link-swatch observed" aria-hidden="true" />
                  Observed link
                </span>
                <span>
                  <i className="link-swatch gap" aria-hidden="true" />
                  Gap relationship
                </span>
              </>
            )}
          </div>
          <div className="header-actions" aria-label="Workspace actions">
            <button
              className={`health-badge health-${effectiveHealthStatus}`}
              type="button"
              aria-haspopup="dialog"
              aria-expanded={healthOpen}
              title={
                healthError
                  ? `Health unavailable: ${healthError}`
                  : health?.checked_at
                    ? `System health checked ${health.checked_at}`
                    : "Open system health"
              }
              onClick={() => setHealthOpen(true)}
            >
              <span className="health-badge-icon" aria-hidden="true">
                {effectiveHealthStatus === "ok"
                  ? "✓"
                  : effectiveHealthStatus === "unknown"
                    ? "–"
                    : "!"}
              </span>
              <span>
                <span className="health-badge-label">System health</span>
                <strong>{healthLoading && !health ? "Checking…" : healthLabel}</strong>
              </span>
            </button>
            <button
              className="secondary-button"
              type="button"
              disabled={!data}
              title={
                data
                  ? "Download the current query and returned topology as JSON"
                  : "Load topology before exporting"
              }
              onClick={exportTopologySnapshot}
            >
              Export JSON
            </button>
            <button
              className="secondary-button"
              type="button"
              aria-haspopup="dialog"
              aria-expanded={helpOpen}
              onClick={() => setHelpOpen(true)}
            >
              Help
            </button>
          </div>
        </div>
      </header>

      {!data && (
        <section className="topology-workspace topology-workspace-empty" aria-label="Topology exploration workspace">
          {renderWorkspaceRail()}
          <section className="panel topology-empty-state" aria-label="Topology canvas">
            <div>
              <p className="eyebrow">Topology canvas</p>
              <h2>Choose sites or a window and load</h2>
              <p>
                Pick a source and destination site to investigate the measured corridor
                between them, or start from the one-hour, 90% ASN overview for a
                network-level view.
              </p>
            </div>
          </section>
          <aside className="panel context-inspector context-inspector-empty" aria-label="Selection inspector">
            <header className="context-inspector-header">
              <div>
                <p className="eyebrow">Context inspector</p>
                <h2>No topology loaded</h2>
              </div>
            </header>
            <div className="context-inspector-body">
              <p className="context-help">
                Selection details, route context, and trace evidence will appear here
                after a topology query is loaded.
              </p>
            </div>
          </aside>
        </section>
      )}

      {error && (
        <section className="panel error-panel" role="alert">
          <h2>Request failed</h2>
          <p>{error}</p>
        </section>
      )}

      {data && (
        <>
          {(data.filters.src || data.filters.dest || siteContext) && (
            <section className="path-context-banner" aria-label="Active path context">
              <span className="metric-label">Active path context</span>
              <strong>
                {siteContext?.source
                  ? siteContextLabel(siteContext.source, data.filters.src_site ?? data.filters.src_netsite ?? null)
                  : data.filters.src || "Any source"}{" "}
                <span aria-hidden="true">→</span>{" "}
                {siteContext?.destination
                  ? siteContextLabel(
                      siteContext.destination,
                      data.filters.dest_site ?? data.filters.dest_netsite ?? null,
                    )
                  : data.filters.dest || "Any destination"}
              </strong>
              <span>
                {siteContext
                  ? "Topology and drill-down use every endpoint resolved for the selected sites or netsites in this window."
                  : "Topology and route drill-down are constrained to traceroutes matching this context."}
              </span>
            </section>
          )}

          <section className="topology-workspace" aria-label="Topology exploration workspace">
            {renderWorkspaceRail()}

            <div className="topology-center-stack">
              {corridorError && (
                <section className="panel error-panel" role="alert">
                  <h2>Corridor summary failed</h2>
                  <p>{corridorError}</p>
                </section>
              )}
              {corridor && (
                <CorridorPanel
                  summary={corridor}
                  asnHolders={asnHolders}
                  selectedRouteId={corridorRoute?.route_id ?? null}
                  selectedTraceId={corridorTraceId}
                  traceDetail={corridorTraceDetail}
                  traceLoading={corridorTraceLoading}
                  traceError={corridorTraceError}
                  onSelectRoute={selectCorridorRoute}
                  onSelectTrace={(trace) => void selectCorridorTrace(trace)}
                  onCompare={openComparison}
                  compareOpen={compareOpen}
                  onTimelineSplit={splitComparisonAt}
                  compareSplitAt={compareOpen ? comparePeriods?.afterStart ?? null : null}
                />
              )}
              {corridor && compareOpen && comparePeriods && (
                <CorridorComparePanel
                  periods={comparePeriods}
                  presets={comparePresets(corridor)}
                  result={comparison}
                  loading={compareLoading}
                  error={compareError}
                  asnHolders={asnHolders}
                  selectedTraceId={compareTraceId}
                  traceDetail={compareTraceDetail}
                  traceLoading={compareTraceLoading}
                  traceError={compareTraceError}
                  onPeriodsChange={setComparePeriods}
                  onRun={() => void runComparison(comparePeriods)}
                  onClose={closeComparison}
                  onSelectEvidence={(evidence) => void selectCompareEvidence(evidence)}
                />
              )}

              <TopologyGraph
                data={graphData!}
                focusedNodeId={focusedNode}
                selectedEdge={selectedEdge}
                routeDetail={graphRouteDetail}
                comparisonRouteDetail={comparisonRouteDetail}
                traceDetail={graphTraceDetail}
                asnHolders={asnHolders}
                onSelectNode={(node) => {
                  clearExploration();
                  setFocusedNode(node);
                }}
                onSelectEdge={(edge) => {
                  clearExploration();
                  setSelectedEdge(edge ? { ...edge, kind: view } : null);
                }}
              />

              {selectedEdge && (
                <DrilldownPanel
                  edge={selectedEdge}
                  start={data.window.start}
                  end={data.window.end}
                  sourceFilter={data.filters.src ?? undefined}
                  destinationFilter={data.filters.dest ?? undefined}
                  sourceSite={data.filters.src_site ?? undefined}
                  destinationSite={data.filters.dest_site ?? undefined}
                  sourceNetsite={data.filters.src_netsite ?? undefined}
                  destinationNetsite={data.filters.dest_netsite ?? undefined}
                  onRouteSelectionChange={setSelectedRouteSummary}
                  onRouteDetailChange={setActiveRouteDetail}
                  onComparisonDetailChange={setComparisonRouteDetail}
                  onTraceDetailChange={setActiveTraceDetail}
                  onClose={() => {
                    setSelectedEdge(null);
                    setSelectedRouteSummary(null);
                    setActiveRouteDetail(null);
                    setComparisonRouteDetail(null);
                    setActiveTraceDetail(null);
                  }}
                />
              )}
            </div>

            <ContextInspector
              data={graphData!}
              view={view}
              focusedNodeId={focusedNode}
              selectedEdge={selectedEdge}
              routeSummary={selectedRouteSummary}
              routeDetail={graphRouteDetail}
              traceDetail={graphTraceDetail}
              asnHolders={asnHolders}
              onSelectRelationship={selectRelationship}
              onClear={clearExploration}
            />
          </section>
        </>
      )}
      <HealthDrawer
        open={healthOpen}
        health={health}
        loading={healthLoading}
        error={healthError}
        onClose={() => setHealthOpen(false)}
        onRefresh={() => void refreshHealth()}
      />
      <HelpDrawer
        open={helpOpen}
        onClose={() => setHelpOpen(false)}
        retention={directory?.retention?.retention_label ?? null}
      />
    </main>
  );
}
