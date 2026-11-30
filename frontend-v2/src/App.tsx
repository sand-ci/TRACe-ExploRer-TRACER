import { FormEvent, useMemo, useState } from "react";

import { fetchAsnLabels, fetchAsnTopology, fetchTopology } from "./api";
import ContextInspector from "./ContextInspector";
import DrilldownPanel from "./DrilldownPanel";
import TopologyGraph from "./TopologyGraph";
import type {
  AddressFamily,
  SelectedTopologyEdge,
  TopologyEdge,
  TopologyResponse,
  TopologyView,
  TraceDetailResponse,
} from "./types";

const coverageOptions = [90, 95, 99, 100];
const quickRanges = [
  { label: "15m", start: "now-15m" },
  { label: "1h", start: "now-1h" },
  { label: "6h", start: "now-6h" },
  { label: "24h", start: "now-24h" },
] as const;

function validationEdgeRank(): number | null {
  const value = new URLSearchParams(window.location.search).get("validation_edge_rank");
  if (!value) return null;
  const rank = Number.parseInt(value, 10);
  return Number.isFinite(rank) && rank >= 1 ? rank : null;
}

function selectedEdgeFromTopology(
  edge: TopologyEdge,
  kind: TopologyView = "router",
): SelectedTopologyEdge {
  return {
    source: edge.source,
    target: edge.target,
    observations: edge.observations,
    adjacency: edge.adjacency ?? "observed",
    kind,
  };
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
  return edge ? selectedEdgeFromTopology(edge, kind) : null;
}

function edgeMatchesSelection(
  edge: TopologyEdge,
  selected: SelectedTopologyEdge | null,
): boolean {
  if (!selected) return false;
  return (
    edge.source === selected.source &&
    edge.target === selected.target &&
    (edge.adjacency ?? "observed") === selected.adjacency
  );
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
  const [activeRouteDetail, setActiveRouteDetail] = useState<TraceDetailResponse | null>(null);
  const [activeTraceDetail, setActiveTraceDetail] = useState<TraceDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const rankedNodes = useMemo(
    () =>
      data
        ? [...data.nodes]
            .sort(
              (a, b) =>
                b.observations - a.observations || a.id.localeCompare(b.id),
            )
            .slice(0, 12)
        : [],
    [data],
  );

  const rankedEdges = useMemo(
    () =>
      data
        ? [...data.edges]
            .sort(
              (a, b) =>
                b.observations - a.observations ||
                a.source.localeCompare(b.source) ||
                a.target.localeCompare(b.target),
            )
            .slice(0, 12)
        : [],
    [data],
  );

  const routerMatches = useMemo(() => {
    if (!data) return [];
    const query = nodeSearch.trim().toLowerCase();
    if (!query) return rankedNodes;
    return data.nodes
      .filter(
        (node) =>
          node.id.toLowerCase().includes(query) ||
          (view === "asn" &&
            (asnHolders[node.id] ?? "").toLowerCase().includes(query)),
      )
      .sort(
        (a, b) =>
          b.observations - a.observations || a.id.localeCompare(b.id),
      )
      .slice(0, 12);
  }, [data, rankedNodes, nodeSearch, view, asnHolders]);

  function clearExploration() {
    setFocusedNode(null);
    setSelectedEdge(null);
    setActiveRouteDetail(null);
    setActiveTraceDetail(null);
  }

  function focusNode(nodeId: string) {
    setFocusedNode(nodeId);
    setSelectedEdge(null);
    setActiveRouteDetail(null);
    setActiveTraceDetail(null);
  }

  function selectRelationship(edge: SelectedTopologyEdge) {
    setFocusedNode(null);
    setSelectedEdge(edge);
    setActiveRouteDetail(null);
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

  function applyQuickRange(rangeStart: string) {
    setStart(rangeStart);
    setEnd("now");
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
      </header>

      <section className="panel control-panel">
        <form className="controls" onSubmit={loadTopology}>
          <label>
            Start
            <input value={start} onChange={(event) => setStart(event.target.value)} />
          </label>

          <label>
            End
            <input value={end} onChange={(event) => setEnd(event.target.value)} />
          </label>

          <div className="quick-range-control">
            <span className="control-label">Quick range</span>
            <div className="quick-range-buttons" aria-label="Quick time ranges">
              {quickRanges.map((range) => {
                const active = start === range.start && end === "now";
                return (
                  <button
                    key={range.label}
                    type="button"
                    className={`quick-range-button ${active ? "active" : ""}`}
                    aria-pressed={active}
                    onClick={() => applyQuickRange(range.start)}
                  >
                    {range.label}
                  </button>
                );
              })}
            </div>
          </div>

          <label>
            Coverage
            <select
              value={coverage}
              onChange={(event) => setCoverage(Number(event.target.value))}
            >
              {coverageOptions.map((value) => (
                <option key={value} value={value}>
                  {value}%
                </option>
              ))}
            </select>
          </label>

          <label>
            View
            <select
              value={view}
              onChange={(event) => {
                const next = event.target.value as TopologyView;
                setView(next);
                if (next === "asn") setIncludeGaps(false);
              }}
            >
              <option value="asn">ASN overview</option>
              <option value="router">Router topology</option>
            </select>
          </label>

          <label>
            Address family
            <select
              value={family}
              onChange={(event) => setFamily(event.target.value as AddressFamily)}
            >
              <option value="all">IPv4 + IPv6</option>
              <option value="ipv4">IPv4</option>
              <option value="ipv6">IPv6</option>
            </select>
          </label>

          {view === "asn" ? (
            <label className="checkbox-control">
              ASN semantics
              <span className="checkbox-row">
                Observed inter-AS transitions only
              </span>
            </label>
          ) : (
            <label className="checkbox-control">
              Gap overlay
              <span className="checkbox-row">
                <input
                  type="checkbox"
                  checked={includeGaps}
                  onChange={(event) => setIncludeGaps(event.target.checked)}
                />
                <span>
                  {includeGaps ? "Include gaps" : "Observed links only"}
                </span>
              </span>
            </label>
          )}

          <button type="submit" disabled={loading}>
            {loading ? "Loading topology..." : "Load topology"}
          </button>

          <div className="path-context-controls">
            <div className="path-context-heading">
              <div>
                <span className="metric-label">Optional path context</span>
                <strong>Filter topology by traceroute source and destination</strong>
              </div>
              {(sourceFilter || destinationFilter) && (
                <button
                  className="secondary-button"
                  type="button"
                  onClick={() => {
                    setSourceFilter("");
                    setDestinationFilter("");
                  }}
                >
                  Clear path filters
                </button>
              )}
            </div>

            <label>
              Source IP
              <input
                value={sourceFilter}
                placeholder="Any source"
                onChange={(event) => setSourceFilter(event.target.value)}
              />
            </label>

            <span className="path-context-arrow" aria-hidden="true">→</span>

            <label>
              Destination IP
              <input
                value={destinationFilter}
                placeholder="Any destination"
                onChange={(event) => setDestinationFilter(event.target.value)}
              />
            </label>
          </div>
        </form>
      </section>

      {error && (
        <section className="panel error-panel" role="alert">
          <h2>Request failed</h2>
          <p>{error}</p>
        </section>
      )}

      {data && (
        <>
          <section className="metrics" aria-label="Topology summary">
            <article className="metric">
              <span>Resolution</span>
              <strong>{data.resolution}</strong>
            </article>
            <article className="metric">
              <span>Actual coverage</span>
              <strong>{data.coverage_actual.toFixed(3)}%</strong>
            </article>
            <article className="metric">
              <span>{view === "asn" ? "Inter-AS edges" : "Edges"}</span>
              <strong>
                {data.summary.returned_edges.toLocaleString()} /{" "}
                {data.summary.total_edges.toLocaleString()}
              </strong>
            </article>
            <article className="metric">
              <span>{view === "asn" ? "ASNs" : "Nodes"}</span>
              <strong>{data.summary.returned_nodes.toLocaleString()}</strong>
            </article>
            <article className="metric">
              <span>
                {view === "asn"
                  ? "Inter-AS observations shown"
                  : "Observations shown"}
              </span>
              <strong>{data.summary.returned_observations.toLocaleString()}</strong>
            </article>
          </section>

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
            <aside className="panel exploration-panel">
              <div className="exploration-heading">
                <div>
                  <p className="eyebrow">Explore topology</p>
                  <h2>Find a useful starting point</h2>
                </div>
                {(focusedNode || selectedEdge || activeRouteDetail || activeTraceDetail) && (
                  <button
                    className="secondary-button"
                    type="button"
                    onClick={clearExploration}
                  >
                    Clear focus
                  </button>
                )}
              </div>

              <p className="exploration-help">
                {view === "asn"
                  ? "Start from the busiest autonomous systems and observed inter-AS transitions. Select a transition to inspect the real routes and traces that crossed it."
                  : "Search for a router or start from the busiest routers and relationships. The graph will isolate the selection instead of making you hunt through the full topology."}
              </p>

              <label className="router-search">
                {view === "asn" ? "Search ASN" : "Search router / IP"}
                <input
                  type="search"
                  value={nodeSearch}
                  placeholder={view === "asn" ? "AS number, e.g. AS7922" : "IPv4 or IPv6 address"}
                  onChange={(event) => setNodeSearch(event.target.value)}
                />
              </label>

              <section
                className="exploration-section"
                aria-label={view === "asn" ? "ASN choices" : "Router choices"}
              >
                <div className="exploration-section-heading">
                  <h3>
                    {nodeSearch.trim()
                      ? view === "asn"
                        ? "Matching ASNs"
                        : "Matching routers"
                      : view === "asn"
                        ? "Top ASNs"
                        : "Top routers"}
                  </h3>
                  <span>observations</span>
                </div>
                <div className="exploration-list">
                  {routerMatches.map((node) => (
                    <button
                      className={`exploration-item ${focusedNode === node.id ? "selected" : ""}`}
                      type="button"
                      key={node.id}
                      onClick={() => focusNode(node.id)}
                    >
                      <span className="exploration-node-identity">
                        <code>{node.id}</code>
                        {view === "asn" && asnHolders[node.id] && (
                          <small>{asnHolders[node.id]}</small>
                        )}
                      </span>
                      <strong>{node.observations.toLocaleString()}</strong>
                    </button>
                  ))}
                  {routerMatches.length === 0 && (
                    <p className="exploration-empty">
                      No returned {view === "asn" ? "ASN" : "router"} matches this search.
                    </p>
                  )}
                </div>
              </section>

              <section className="exploration-section" aria-label="Top relationships">
                <div className="exploration-section-heading">
                  <h3>Top relationships</h3>
                  <span>observations</span>
                </div>
                <div className="exploration-list">
                  {rankedEdges.map((edge) => {
                    const adjacency = edge.adjacency ?? "observed";
                    const selected = edgeMatchesSelection(edge, selectedEdge);
                    return (
                      <button
                        className={`exploration-item relationship-item ${selected ? "selected" : ""}`}
                        type="button"
                        key={`${edge.source}|${edge.target}|${adjacency}`}
                        onClick={() =>
                          selectRelationship(selectedEdgeFromTopology(edge, view))
                        }
                      >
                        <span className="relationship-addresses">
                          <code>{edge.source}</code>
                          <span aria-hidden="true">→</span>
                          <code>{edge.target}</code>
                        </span>
                        <span className="relationship-meta">
                          <span className={`adjacency-badge ${adjacency}`}>{adjacency}</span>
                          <strong>{edge.observations.toLocaleString()}</strong>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </section>
            </aside>

            <TopologyGraph
              data={data}
              focusedNodeId={focusedNode}
              selectedEdge={selectedEdge}
              routeDetail={activeRouteDetail}
              traceDetail={activeTraceDetail}
              asnHolders={asnHolders}
              onSelectNode={(node) => {
                setFocusedNode(node);
                setSelectedEdge(null);
                setActiveRouteDetail(null);
                setActiveTraceDetail(null);
              }}
              onSelectEdge={(edge) => {
                setSelectedEdge(edge ? { ...edge, kind: view } : null);
                setFocusedNode(null);
                setActiveRouteDetail(null);
                setActiveTraceDetail(null);
              }}
            />

            <ContextInspector
              data={data}
              view={view}
              focusedNodeId={focusedNode}
              selectedEdge={selectedEdge}
              routeDetail={activeRouteDetail}
              traceDetail={activeTraceDetail}
              asnHolders={asnHolders}
              onClear={clearExploration}
            />
          </section>

          {selectedEdge && (
            <DrilldownPanel
              edge={selectedEdge}
              start={data.window.start}
              end={data.window.end}
              sourceFilter={data.filters.src ?? undefined}
              destinationFilter={data.filters.dest ?? undefined}
              onRouteDetailChange={setActiveRouteDetail}
              onTraceDetailChange={setActiveTraceDetail}
              onClose={() => {
                setSelectedEdge(null);
                setActiveRouteDetail(null);
                setActiveTraceDetail(null);
              }}
            />
          )}
        </>
      )}
    </main>
  );
}
