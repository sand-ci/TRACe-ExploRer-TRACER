import { FormEvent, useState } from "react";

import { fetchTopology } from "./api";
import DrilldownPanel from "./DrilldownPanel";
import TopologyGraph from "./TopologyGraph";
import type { AddressFamily, SelectedTopologyEdge, TopologyResponse } from "./types";

const coverageOptions = [90, 95, 99, 100];

function validationEdgeRank(): number | null {
  const value = new URLSearchParams(window.location.search).get("validation_edge_rank");
  if (!value) return null;
  const rank = Number.parseInt(value, 10);
  return Number.isFinite(rank) && rank >= 1 ? rank : null;
}

function selectValidationEdge(
  data: TopologyResponse,
  rank: number,
): SelectedTopologyEdge | null {
  const ordered = [...data.edges].sort(
    (a, b) =>
      b.observations - a.observations ||
      a.source.localeCompare(b.source) ||
      a.target.localeCompare(b.target),
  );
  const edge = ordered[rank - 1];
  if (!edge) return null;
  return {
    source: edge.source,
    target: edge.target,
    observations: edge.observations,
    adjacency: edge.adjacency ?? "observed",
  };
}

export default function App() {
  const [start, setStart] = useState("now-1h");
  const [end, setEnd] = useState("now");
  const [coverage, setCoverage] = useState(90);
  const [family, setFamily] = useState<AddressFamily>("all");
  const [includeGaps, setIncludeGaps] = useState(false);
  const [data, setData] = useState<TopologyResponse | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<SelectedTopologyEdge | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function loadTopology(event?: FormEvent) {
    event?.preventDefault();
    setLoading(true);
    setError(null);
    setSelectedEdge(null);

    try {
      const result = await fetchTopology({ start, end, coverage, family, includeGaps });
      setData(result);

      const edgeRank = validationEdgeRank();
      if (edgeRank !== null) {
        setSelectedEdge(selectValidationEdge(result, edgeRank));
      }
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : "Topology request failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="app-shell">
      <header className="hero">
        <div className="brand-lockup">
          <img
            className="brand-mark"
            src="/tracer-v2-app-icon.svg"
            alt=""
            width="96"
            height="96"
          />
          <div>
            <p className="eyebrow">TRACER v2 · TRACe ExploRer</p>
            <h1>Research network topology explorer</h1>
            <p className="lede">
              Explore traceroute-derived topology without turning missing hops into
              invented links. Query by time range, traffic coverage, and address family.
            </p>
            <div className="semantic-key" aria-label="Network link semantics">
              <span>
                <i className="link-swatch observed" aria-hidden="true" />
                Observed link
              </span>
              <span>
                <i className="link-swatch gap" aria-hidden="true" />
                Gap relationship
              </span>
            </div>
          </div>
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

          <label className="checkbox-control">
            Gap overlay
            <span className="checkbox-row">
              <input
                type="checkbox"
                checked={includeGaps}
                onChange={(event) => setIncludeGaps(event.target.checked)}
              />
              <span>{includeGaps ? "Include gaps" : "Observed links only"}</span>
            </span>
          </label>

          <button type="submit" disabled={loading}>
            {loading ? "Loading topology..." : "Load topology"}
          </button>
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
              <span>Edges</span>
              <strong>
                {data.summary.returned_edges.toLocaleString()} /{" "}
                {data.summary.total_edges.toLocaleString()}
              </strong>
            </article>
            <article className="metric">
              <span>Nodes</span>
              <strong>{data.summary.returned_nodes.toLocaleString()}</strong>
            </article>
            <article className="metric">
              <span>Observations shown</span>
              <strong>{data.summary.returned_observations.toLocaleString()}</strong>
            </article>
          </section>

          <TopologyGraph data={data} onSelectEdge={setSelectedEdge} />

          {selectedEdge && (
            <DrilldownPanel
              edge={selectedEdge}
              start={data.window.start}
              end={data.window.end}
              onClose={() => setSelectedEdge(null)}
            />
          )}
        </>
      )}
    </main>
  );
}
