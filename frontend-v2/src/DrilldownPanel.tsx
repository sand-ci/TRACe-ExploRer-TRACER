import { useEffect, useRef, useState } from "react";

import { fetchRoutes, fetchTraceDetail, fetchTraces } from "./api";
import TraceEvidence from "./TraceEvidence";
import type {
  RouteRanking,
  RouteSummary,
  SelectedTopologyEdge,
  TraceDetailResponse,
  TraceSummary,
} from "./types";

interface DrilldownPanelProps {
  edge: SelectedTopologyEdge;
  start: string;
  end: string;
  sourceFilter?: string;
  destinationFilter?: string;
  sourceSite?: string;
  destinationSite?: string;
  sourceNetsite?: string;
  destinationNetsite?: string;
  onRouteSelectionChange?: (route: RouteSummary | null) => void;
  onRouteDetailChange?: (detail: TraceDetailResponse | null) => void;
  onComparisonDetailChange?: (detail: TraceDetailResponse | null) => void;
  onTraceDetailChange?: (detail: TraceDetailResponse | null) => void;
  onClose: () => void;
}

function shortId(value: string): string {
  return value.length > 18 ? `${value.slice(0, 10)}…${value.slice(-6)}` : value;
}

function timestampLabel(value: string | null): string {
  if (!value) return "unknown time";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function asnNumber(value: string): number {
  if (!value.startsWith("AS")) throw new Error(`Invalid ASN node label: ${value}`);
  const parsed = Number.parseInt(value.slice(2), 10);
  if (!Number.isFinite(parsed) || parsed < 1) {
    throw new Error(`Invalid ASN node label: ${value}`);
  }
  return parsed;
}

function routeRelationshipQuery(edge: SelectedTopologyEdge) {
  if (edge.kind === "asn") {
    return {
      fromAsn: asnNumber(edge.source),
      toAsn: asnNumber(edge.target),
      adjacency: "observed" as const,
    };
  }
  return {
    fromIp: edge.source,
    toIp: edge.target,
    adjacency: edge.adjacency,
  };
}

export default function DrilldownPanel({
  edge,
  start,
  end,
  sourceFilter,
  destinationFilter,
  sourceSite,
  destinationSite,
  sourceNetsite,
  destinationNetsite,
  onRouteSelectionChange,
  onRouteDetailChange,
  onComparisonDetailChange,
  onTraceDetailChange,
  onClose,
}: DrilldownPanelProps) {
  const [routes, setRoutes] = useState<RouteSummary[]>([]);
  const [ranking, setRanking] = useState<RouteRanking | null>(null);
  const [selectedRoute, setSelectedRoute] = useState<RouteSummary | null>(null);
  const [comparisonRoute, setComparisonRoute] = useState<RouteSummary | null>(null);
  const [loadingComparison, setLoadingComparison] = useState(false);

  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [traceCursor, setTraceCursor] = useState<string | null>(null);
  const [selectedTrace, setSelectedTrace] = useState<TraceSummary | null>(null);
  const [traceDetail, setTraceDetail] = useState<TraceDetailResponse | null>(null);

  const [expanded, setExpanded] = useState(true);
  const [loadingRoutes, setLoadingRoutes] = useState(false);
  const [loadingTraces, setLoadingTraces] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestGeneration = useRef(0);

  useEffect(() => {
    const generation = ++requestGeneration.current;
    setExpanded(true);
    setRoutes([]);
    setRanking(null);
    setSelectedRoute(null);
    setComparisonRoute(null);
    setLoadingComparison(false);
    onRouteSelectionChange?.(null);
    onComparisonDetailChange?.(null);
    setTraces([]);
    setTraceCursor(null);
    setSelectedTrace(null);
    setTraceDetail(null);
    onRouteDetailChange?.(null);
    onTraceDetailChange?.(null);
    setError(null);
    setLoadingRoutes(true);

    // Ranked by distinct-trace count across the whole bounded result, so the
    // first row really is the most-observed route (route-ID pages are not).
    void fetchRoutes({
      start,
      end,
      ...routeRelationshipQuery(edge),
      src: sourceSite || sourceNetsite ? undefined : sourceFilter || undefined,
      dest: destinationSite || destinationNetsite ? undefined : destinationFilter || undefined,
      srcSite: sourceSite || undefined,
      destSite: destinationSite || undefined,
      srcNetsite: sourceSite ? undefined : sourceNetsite || undefined,
      destNetsite: destinationSite ? undefined : destinationNetsite || undefined,
      sort: "observations",
      limit: 25,
    })
      .then((response) => {
        if (requestGeneration.current !== generation) return;
        setRoutes(response.routes);
        setRanking(response.ranking ?? null);
      })
      .catch((err) => {
        if (requestGeneration.current !== generation) return;
        setError(err instanceof Error ? err.message : "Route drill-down request failed");
      })
      .finally(() => {
        if (requestGeneration.current === generation) setLoadingRoutes(false);
      });
  }, [
    edge.source,
    edge.target,
    edge.adjacency,
    start,
    end,
    sourceFilter,
    destinationFilter,
    sourceSite,
    destinationSite,
    sourceNetsite,
    destinationNetsite,
  ]);

  async function selectRoute(route: RouteSummary) {
    const generation = ++requestGeneration.current;
    setSelectedRoute(route);
    setComparisonRoute(null);
    setLoadingComparison(false);
    onRouteSelectionChange?.(route);
    onComparisonDetailChange?.(null);
    setTraces([]);
    setTraceCursor(null);
    setSelectedTrace(null);
    setTraceDetail(null);
    onRouteDetailChange?.(null);
    onTraceDetailChange?.(null);
    setError(null);
    setLoadingTraces(true);

    if (route.representative_trace_id) {
      void fetchTraceDetail(route.representative_trace_id)
        .then((detail) => {
          if (requestGeneration.current !== generation) return;
          onRouteDetailChange?.(detail);
        })
        .catch(() => {
          // Route overlay is supplementary; route/trace drill-down remains usable.
        });
    }

    try {
      const response = await fetchTraces({
        start,
        end,
        routeId: route.route_id,
        limit: 50,
      });
      if (requestGeneration.current !== generation) return;
      setTraces(response.traces);
      setTraceCursor(response.next_cursor);
    } catch (err) {
      if (requestGeneration.current === generation) {
        setError(err instanceof Error ? err.message : "Trace list request failed");
      }
    } finally {
      if (requestGeneration.current === generation) setLoadingTraces(false);
    }
  }

  async function loadMoreTraces() {
    if (!selectedRoute || !traceCursor || loadingTraces) return;
    const generation = requestGeneration.current;
    setLoadingTraces(true);
    setError(null);

    try {
      const response = await fetchTraces({
        start,
        end,
        routeId: selectedRoute.route_id,
        cursor: traceCursor,
        limit: 50,
      });
      if (requestGeneration.current !== generation) return;
      setTraces((current) => [...current, ...response.traces]);
      setTraceCursor(response.next_cursor);
    } catch (err) {
      if (requestGeneration.current === generation) {
        setError(err instanceof Error ? err.message : "Trace continuation failed");
      }
    } finally {
      if (requestGeneration.current === generation) setLoadingTraces(false);
    }
  }

  // The API returns routes already ranked; sorting again only keeps ties stable.
  const rankedRoutes = [...routes].sort(
    (a, b) =>
      (a.rank ?? Number.MAX_SAFE_INTEGER) - (b.rank ?? Number.MAX_SAFE_INTEGER) ||
      b.observations - a.observations ||
      a.route_id.localeCompare(b.route_id),
  );
  const maxRouteObservations = rankedRoutes[0]?.observations ?? 0;

  async function compareRoute(route: RouteSummary) {
    if (!selectedRoute || loadingComparison || route.route_id === selectedRoute.route_id) return;

    if (comparisonRoute?.route_id === route.route_id) {
      setComparisonRoute(null);
      onComparisonDetailChange?.(null);
      return;
    }

    if (!route.representative_trace_id) {
      setError("This route has no representative trace available for comparison.");
      return;
    }

    const generation = requestGeneration.current;
    setLoadingComparison(true);
    setError(null);
    try {
      const detail = await fetchTraceDetail(route.representative_trace_id);
      if (requestGeneration.current !== generation) return;
      setComparisonRoute(route);
      onComparisonDetailChange?.(detail);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Comparison route detail request failed",
      );
    } finally {
      if (requestGeneration.current === generation) {
        setLoadingComparison(false);
      }
    }
  }

  async function selectTrace(trace: TraceSummary) {
    const generation = ++requestGeneration.current;
    setSelectedTrace(trace);
    setComparisonRoute(null);
    onComparisonDetailChange?.(null);
    setTraceDetail(null);
    onRouteDetailChange?.(null);
    onTraceDetailChange?.(null);
    setError(null);
    setLoadingDetail(true);

    try {
      const detail = await fetchTraceDetail(trace.trace_id);
      if (requestGeneration.current !== generation) return;
      setTraceDetail(detail);
      onTraceDetailChange?.(detail);
    } catch (err) {
      if (requestGeneration.current === generation) {
        setError(err instanceof Error ? err.message : "Trace detail request failed");
      }
    } finally {
      if (requestGeneration.current === generation) setLoadingDetail(false);
    }
  }

  return (
    <section className="panel drilldown-panel" aria-label="Topology drill-down">
      <header className="drilldown-header">
        <div>
          <p className="eyebrow">Topology drill-down</p>
          <h2>
            {edge.source} <span aria-hidden="true">→</span> {edge.target}
          </h2>
          <p>
            <span className={`adjacency-badge ${edge.adjacency}`}>{edge.adjacency}</span>
            {" "}
            {edge.observations.toLocaleString()} topology observations · routes and trace
            summaries are limited by the 48-hour observation retention window.
          </p>
        </div>
        <div className="drilldown-header-actions">
          <button
            className="secondary-button"
            type="button"
            aria-expanded={expanded}
            aria-controls="topology-evidence-body"
            onClick={() => setExpanded((current) => !current)}
          >
            {expanded ? "Collapse evidence" : "Expand evidence"}
          </button>
          <button className="secondary-button" type="button" onClick={onClose}>
            Close drill-down
          </button>
        </div>
      </header>

      {expanded && (
        <div id="topology-evidence-body" className="drilldown-evidence-body">
          {error && (
            <div className="drilldown-error" role="alert">
              {error}
            </div>
          )}

          <div className="drilldown-columns">
        <section className="drilldown-column" aria-label="Routes">
          <div className="drilldown-column-heading">
            <div>
              <span className="metric-label">Step 1</span>
              <h3>Routes</h3>
            </div>
            <span>
              {ranking
                ? `${routes.length.toLocaleString()} of ${ranking.routes_found.toLocaleString()} ranked`
                : `${routes.length.toLocaleString()} loaded`}
            </span>
          </div>

          {ranking && (
            <p
              className={`drilldown-ranking-note ${ranking.complete ? "" : "incomplete"}`}
              aria-label="Route ranking basis"
            >
              {ranking.complete
                ? `Ranked by distinct traces across all ${ranking.traces_scanned.toLocaleString()} matching traces.`
                : `Ranking incomplete: only the first ${ranking.traces_scanned.toLocaleString()} traces (scan limit) were ranked, so these are not necessarily the most-observed routes.`}
            </p>
          )}

          {loadingRoutes && routes.length === 0 && <p className="drilldown-empty">Loading routes…</p>}
          {!loadingRoutes && routes.length === 0 && !error && (
            <p className="drilldown-empty">No routes matched this relationship in the selected window.</p>
          )}

          <div className="drilldown-list">
            {rankedRoutes.map((route, index) => {
              const rank = route.rank ?? index + 1;
              const relativePercent =
                maxRouteObservations > 0
                  ? Math.round((route.observations / maxRouteObservations) * 100)
                  : 0;
              const selected = selectedRoute?.route_id === route.route_id;
              const compared = comparisonRoute?.route_id === route.route_id;
              return (
                <div
                  className={`route-variant-row ${compared ? "compared" : ""}`}
                  key={route.route_id}
                >
                  <button
                    className={`drilldown-item route-variant-item ${selected ? "selected" : ""}`}
                    type="button"
                    onClick={() => void selectRoute(route)}
                  >
                    <span className="route-variant-rank" aria-label={`Route rank ${rank}`}>
                      #{rank}
                    </span>
                    <span className="drilldown-item-title">
                      {route.src ?? "unknown source"} <span aria-hidden="true">→</span>{" "}
                      {route.dest ?? "unknown destination"}
                    </span>
                    <span className="route-variant-count">
                      {route.observations.toLocaleString()} trace observations
                      {route.share_of_scanned_traces !== undefined &&
                        ` · ${(route.share_of_scanned_traces * 100).toFixed(1)}%`}
                    </span>
                    <span
                      className="route-variant-bar"
                      role="progressbar"
                      aria-label={`Relative observations for ${route.route_id}`}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={relativePercent}
                      title={`${relativePercent}% of the busiest loaded route`}
                    >
                      <i style={{ width: `${relativePercent}%` }} aria-hidden="true" />
                    </span>
                    <span>
                      {timestampLabel(route.first_seen)} – {timestampLabel(route.last_seen)}
                    </span>
                    <code title={route.route_id}>{shortId(route.route_id)}</code>
                  </button>
                  <button
                    className="secondary-button route-compare-button"
                    type="button"
                    disabled={!selectedRoute || selected || loadingComparison}
                    aria-pressed={compared}
                    onClick={() => void compareRoute(route)}
                  >
                    {compared ? "Clear comparison" : "Compare route"}
                  </button>
                </div>
              );
            })}
          </div>

        </section>

        <section className="drilldown-column" aria-label="Traces">
          <div className="drilldown-column-heading">
            <div>
              <span className="metric-label">Step 2</span>
              <h3>Traces</h3>
            </div>
            <span>{traces.length.toLocaleString()} loaded</span>
          </div>

          {!selectedRoute && (
            <p className="drilldown-empty">Select a route to list matching traceroutes.</p>
          )}
          {selectedRoute && loadingTraces && traces.length === 0 && (
            <p className="drilldown-empty">Loading traces…</p>
          )}
          {selectedRoute && !loadingTraces && traces.length === 0 && !error && (
            <p className="drilldown-empty">No trace summaries were returned for this route.</p>
          )}

          <div className="drilldown-list">
            {traces.map((trace) => (
              <button
                className={`drilldown-item ${selectedTrace?.trace_id === trace.trace_id ? "selected" : ""}`}
                type="button"
                key={trace.trace_id}
                onClick={() => void selectTrace(trace)}
              >
                <span className="drilldown-item-title">{timestampLabel(trace.timestamp)}</span>
                <span>
                  {trace.src ?? "unknown source"} <span aria-hidden="true">→</span>{" "}
                  {trace.dest ?? "unknown destination"}
                </span>
                <span>{trace.destination_reached ? "Destination reached" : "Destination not reached"}</span>
                <code title={trace.trace_id}>{shortId(trace.trace_id)}</code>
              </button>
            ))}
          </div>

          {traceCursor && selectedRoute && (
            <button
              className="secondary-button drilldown-more"
              type="button"
              disabled={loadingTraces}
              onClick={() => void loadMoreTraces()}
            >
              {loadingTraces ? "Loading…" : "Load more traces"}
            </button>
          )}
        </section>

        <section className="drilldown-column trace-detail-column" aria-label="Trace detail">
          <div className="drilldown-column-heading">
            <div>
              <span className="metric-label">Step 3</span>
              <h3>Raw trace</h3>
            </div>
            {traceDetail && <span>{traceDetail.hops.length.toLocaleString()} replies</span>}
          </div>

          {!selectedTrace && (
            <p className="drilldown-empty">Select a trace to inspect authoritative raw hop data.</p>
          )}
          {selectedTrace && loadingDetail && (
            <p className="drilldown-empty">Loading raw trace…</p>
          )}

          {traceDetail && <TraceEvidence detail={traceDetail} />}
        </section>
          </div>
        </div>
      )}
    </section>
  );
}
