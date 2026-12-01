import { FormEvent, useEffect, useState } from "react";

import { fetchAsnLabels, fetchAsnTopology, fetchHealth, fetchTopology } from "./api";
import ContextInspector from "./ContextInspector";
import DrilldownPanel from "./DrilldownPanel";
import HealthDrawer from "./HealthDrawer";
import HelpDrawer from "./HelpDrawer";
import TopologyGraph from "./TopologyGraph";
import WorkspaceRail from "./WorkspaceRail";
import type {
  AddressFamily,
  HealthResponse,
  HealthStatus,
  RouteSummary,
  SelectedTopologyEdge,
  TopologyEdge,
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

export default function App() {
  const [start, setStart] = useState("now-1h");
  const [end, setEnd] = useState("now");
  const [coverage, setCoverage] = useState(90);
  const [view, setView] = useState<TopologyView>("asn");
  const [family, setFamily] = useState<AddressFamily>("all");
  const [sourceFilter, setSourceFilter] = useState("");
  const [destinationFilter, setDestinationFilter] = useState("");
  const [includeGaps, setIncludeGaps] = useState(false);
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

  function clearExploration() {
    setFocusedNode(null);
    setSelectedEdge(null);
    setSelectedRouteSummary(null);
    setActiveRouteDetail(null);
    setComparisonRouteDetail(null);
    setActiveTraceDetail(null);
  }

  function focusNode(nodeId: string) {
    setFocusedNode(nodeId);
    setSelectedEdge(null);
    setSelectedRouteSummary(null);
    setActiveRouteDetail(null);
    setComparisonRouteDetail(null);
    setActiveTraceDetail(null);
  }

  function selectRelationship(edge: SelectedTopologyEdge) {
    setFocusedNode(null);
    setSelectedEdge(edge);
    setSelectedRouteSummary(null);
    setActiveRouteDetail(null);
    setComparisonRouteDetail(null);
    setActiveTraceDetail(null);
  }

  async function loadTopology(event?: FormEvent) {
    event?.preventDefault();
    setLoading(true);
    setError(null);
    clearExploration();

    try {
      const query = {
        start,
        end,
        coverage,
        family,
        includeGaps: view === "router" ? includeGaps : false,
        src: sourceFilter.trim() || undefined,
        dest: destinationFilter.trim() || undefined,
      };
      const result =
        view === "asn" ? await fetchAsnTopology(query) : await fetchTopology(query);
      setData(result);
      setAsnHolders({});

      if (view === "asn") {
        const asns = result.nodes
          .map((node) =>
            node.id.startsWith("AS")
              ? Number.parseInt(node.id.slice(2), 10)
              : Number.NaN,
          )
          .filter((value) => Number.isFinite(value) && value > 0);

        if (asns.length > 0) {
          void fetchAsnLabels(asns)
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
      }

      const edgeRank = validationEdgeRank();
      if (edgeRank !== null) {
        setSelectedEdge(selectValidationEdge(result, edgeRank, view));
      }
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : "Topology request failed");
    } finally {
      setLoading(false);
    }
  }

  function exportTopologySnapshot() {
    if (!data) return;

    const snapshot = {
      format: "tracer-topology-snapshot",
      version: 1,
      exported_at: new Date().toISOString(),
      query: {
        start,
        end,
        coverage,
        view,
        family,
        include_gaps: view === "router" ? includeGaps : false,
        source: sourceFilter.trim() || null,
        destination: destinationFilter.trim() || null,
      },
      selection: {
        focused_node: focusedNode,
        edge: selectedEdge,
        route_id: selectedRouteSummary?.route_id ?? activeRouteDetail?.route_id ?? null,
        trace_id: activeTraceDetail?.trace_id ?? null,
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

  function renderWorkspaceRail() {
    return (
      <WorkspaceRail
        start={start}
        end={end}
        coverage={coverage}
        view={view}
        family={family}
        sourceFilter={sourceFilter}
        destinationFilter={destinationFilter}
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
                {view === "asn" ? "ASN overview" : "Router topology"}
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
              <h2>Choose a window and load topology</h2>
              <p>
                Start with the one-hour, 90% ASN overview for a compact network-level
                view, or switch to router topology for hop-level investigation.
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
          {(data.filters.src || data.filters.dest) && (
            <section className="path-context-banner" aria-label="Active path context">
              <span className="metric-label">Active path context</span>
              <strong>
                {data.filters.src || "Any source"}{" "}
                <span aria-hidden="true">→</span>{" "}
                {data.filters.dest || "Any destination"}
              </strong>
              <span>
                Topology and route drill-down are constrained to traceroutes matching this context.
              </span>
            </section>
          )}

          <section className="topology-workspace" aria-label="Topology exploration workspace">
            {renderWorkspaceRail()}

            <div className="topology-center-stack">
              <TopologyGraph
                data={data}
                focusedNodeId={focusedNode}
                selectedEdge={selectedEdge}
                routeDetail={activeRouteDetail}
                comparisonRouteDetail={comparisonRouteDetail}
                traceDetail={activeTraceDetail}
                asnHolders={asnHolders}
                onSelectNode={(node) => {
                  setFocusedNode(node);
                  setSelectedEdge(null);
                  setSelectedRouteSummary(null);
                  setActiveRouteDetail(null);
                  setComparisonRouteDetail(null);
                  setActiveTraceDetail(null);
                }}
                onSelectEdge={(edge) => {
                  setSelectedEdge(edge ? { ...edge, kind: view } : null);
                  setFocusedNode(null);
                  setSelectedRouteSummary(null);
                  setActiveRouteDetail(null);
                  setComparisonRouteDetail(null);
                  setActiveTraceDetail(null);
                }}
              />

              {selectedEdge && (
                <DrilldownPanel
                  edge={selectedEdge}
                  start={data.window.start}
                  end={data.window.end}
                  sourceFilter={data.filters.src ?? undefined}
                  destinationFilter={data.filters.dest ?? undefined}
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
              data={data}
              view={view}
              focusedNodeId={focusedNode}
              selectedEdge={selectedEdge}
              routeSummary={selectedRouteSummary}
              routeDetail={activeRouteDetail}
              traceDetail={activeTraceDetail}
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
      <HelpDrawer open={helpOpen} onClose={() => setHelpOpen(false)} />
    </main>
  );
}
