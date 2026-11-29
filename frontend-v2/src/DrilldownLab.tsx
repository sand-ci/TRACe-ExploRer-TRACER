import DrilldownPanel from "./DrilldownPanel";
import type { SelectedTopologyEdge } from "./types";

const edge: SelectedTopologyEdge = {
  source: "192.0.2.1",
  target: "192.0.2.2",
  observations: 318,
  adjacency: "observed",
};

export default function DrilldownLab() {
  return (
    <main className="app-shell">
      <header className="hero">
        <div>
          <p className="eyebrow">TRACER v2 browser validation</p>
          <h1>Drill-down acceptance harness</h1>
          <p className="lede">
            Exercises route, trace-list, pagination, and raw-trace detail behavior
            without requiring a live Elasticsearch backend.
          </p>
        </div>
      </header>

      <DrilldownPanel
        edge={edge}
        start="2026-11-29T19:00:00Z"
        end="2026-11-29T20:00:00Z"
        onClose={() => undefined}
      />
    </main>
  );
}
