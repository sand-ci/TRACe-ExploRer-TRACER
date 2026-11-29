import { FormEvent, useState } from "react";

import { fetchTopology } from "./api";
import type { AddressFamily, TopologyResponse } from "./types";

const coverageOptions = [90, 95, 99, 100];

export default function App() {
  const [start, setStart] = useState("now-1h");
  const [end, setEnd] = useState("now");
  const [coverage, setCoverage] = useState(90);
  const [family, setFamily] = useState<AddressFamily>("all");
  const [data, setData] = useState<TopologyResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function loadTopology(event?: FormEvent) {
    event?.preventDefault();
    setLoading(true);
    setError(null);

    try {
      const result = await fetchTopology({ start, end, coverage, family });
      setData(result);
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
        <div>
          <p className="eyebrow">TRACER v2</p>
          <h1>Research network topology explorer</h1>
          <p className="lede">
            Query the topology API by time range and traffic coverage. The graph renderer
            will plug into this shell after the API and drill-down contracts stabilize.
          </p>
        </div>
      </header>

      <section className="panel">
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

          <section className="panel graph-placeholder">
            <div>
              <p className="eyebrow">Renderer placeholder</p>
              <h2>Topology data is ready for visualization</h2>
              <p>
                {data.nodes.length.toLocaleString()} nodes and{" "}
                {data.edges.length.toLocaleString()} edges were returned. The final graph
                library and interaction model are intentionally not selected in this PR.
              </p>
            </div>
          </section>
        </>
      )}
    </main>
  );
}
