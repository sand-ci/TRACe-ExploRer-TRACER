import { useState } from "react";

import type {
  SelectedTopologyEdge,
  TopologyResponse,
  TopologyView,
  TraceDetailResponse,
} from "./types";

interface ContextInspectorProps {
  data: TopologyResponse;
  view: TopologyView;
  focusedNodeId?: string | null;
  selectedEdge?: SelectedTopologyEdge | null;
  routeDetail?: TraceDetailResponse | null;
  traceDetail?: TraceDetailResponse | null;
  asnHolders?: Record<string, string>;
  onClear: () => void;
}

function shortId(value: string): string {
  return value.length > 26 ? `${value.slice(0, 14)}…${value.slice(-8)}` : value;
}

function rttRangeLabel(min: number | null, max: number | null): string {
  if (min === null && max === null) return "Not available";
  if (min !== null && max !== null) {
    return min === max
      ? `${min.toFixed(3)} ms`
      : `${min.toFixed(3)}–${max.toFixed(3)} ms`;
  }
  const value = min ?? max;
  return value === null ? "Not available" : `${value.toFixed(3)} ms`;
}

export default function ContextInspector({
  data,
  view,
  focusedNodeId = null,
  selectedEdge = null,
  routeDetail = null,
  traceDetail = null,
  asnHolders = {},
  onClear,
}: ContextInspectorProps) {
  const [compactOpen, setCompactOpen] = useState(false);

  const focusedNode = focusedNodeId
    ? data.nodes.find((node) => node.id === focusedNodeId) ?? null
    : null;

  const selectedEdgeData = selectedEdge
    ? data.edges.find(
        (edge) =>
          edge.source === selectedEdge.source &&
          edge.target === selectedEdge.target &&
          (edge.adjacency ?? "observed") === selectedEdge.adjacency,
      ) ?? null
    : null;

  const hasSelection = Boolean(
    focusedNode || selectedEdge || routeDetail || traceDetail,
  );

  return (
    <aside
      className="panel context-inspector"
      aria-label="Selection inspector"
      aria-live="polite"
    >
      <button
        className="responsive-panel-toggle"
        type="button"
        aria-expanded={compactOpen}
        aria-controls="context-inspector-content"
        onClick={() => setCompactOpen((current) => !current)}
      >
        <span>
          <span className="metric-label">Context</span>
          <strong>
            {traceDetail
              ? "Selected trace"
              : routeDetail
                ? "Selected route"
                : selectedEdge
                  ? "Selected relationship"
                  : focusedNode
                    ? view === "asn"
                      ? "Focused ASN"
                      : "Focused router"
                    : "Topology overview"}
          </strong>
        </span>
        <span aria-hidden="true">{compactOpen ? "−" : "+"}</span>
      </button>

      <div
        id="context-inspector-content"
        className={`responsive-panel-content ${compactOpen ? "compact-open" : ""}`}
      >
      <header className="context-inspector-header">
        <div>
          <p className="eyebrow">Context inspector</p>
          <h2>
            {traceDetail
              ? "Selected trace"
              : routeDetail
                ? "Selected route"
                : selectedEdge
                  ? "Selected relationship"
                  : focusedNode
                    ? view === "asn"
                      ? "Focused ASN"
                      : "Focused router"
                    : "Topology overview"}
          </h2>
        </div>
        {hasSelection && (
          <button
            className="secondary-button context-clear-button"
            type="button"
            onClick={onClear}
          >
            Clear
          </button>
        )}
      </header>

      {traceDetail ? (
        <div className="context-inspector-body">
          <div className="context-primary">
            <span className="metric-label">Trace</span>
            <code title={traceDetail.trace_id}>{shortId(traceDetail.trace_id)}</code>
          </div>
          <div className="context-path">
            <code>{traceDetail.src}</code>
            <span aria-hidden="true">→</span>
            <code>{traceDetail.dest}</code>
          </div>
          <dl className="context-facts">
            <div>
              <dt>Hop replies</dt>
              <dd>{traceDetail.hops.length.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Destination</dt>
              <dd>{traceDetail.destination_reached ? "Reached" : "Not reached"}</dd>
            </div>
            <div>
              <dt>Address family</dt>
              <dd>{traceDetail.ipv6 ? "IPv6" : "IPv4"}</dd>
            </div>
            <div>
              <dt>Raw source</dt>
              <dd>{traceDetail.source.authoritative ? "Authoritative" : "Derived"}</dd>
            </div>
          </dl>
          {!traceDetail.destination_reached && (
            <p className="context-warning">
              Incomplete trace: no final hop-to-destination relationship is inferred.
            </p>
          )}
        </div>
      ) : routeDetail ? (
        <div className="context-inspector-body">
          <div className="context-primary">
            <span className="metric-label">Canonical route</span>
            <code title={routeDetail.route_id}>{shortId(routeDetail.route_id)}</code>
          </div>
          <div className="context-path">
            <code>{routeDetail.src}</code>
            <span aria-hidden="true">→</span>
            <code>{routeDetail.dest}</code>
          </div>
          <dl className="context-facts">
            <div>
              <dt>Representative hop replies</dt>
              <dd>{routeDetail.hops.length.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Destination</dt>
              <dd>{routeDetail.destination_reached ? "Reached" : "Not reached"}</dd>
            </div>
          </dl>
          <p className="context-help">
            The highlighted path uses the route's representative raw trace. Choose a
            specific trace below to inspect authoritative hop detail.
          </p>
        </div>
      ) : selectedEdge ? (
        <div className="context-inspector-body">
          <div className="context-path">
            <code>{selectedEdge.source}</code>
            <span aria-hidden="true">→</span>
            <code>{selectedEdge.target}</code>
          </div>
          <div className="context-badges">
            <span className={`adjacency-badge ${selectedEdge.adjacency}`}>
              {selectedEdge.adjacency}
            </span>
            <span>{selectedEdge.observations.toLocaleString()} observations</span>
          </div>
          {view === "router" && selectedEdgeData && (
            <dl className="context-facts">
              <div>
                <dt>Source RTT to target</dt>
                <dd>
                  {rttRangeLabel(
                    selectedEdgeData.rtt_to_ms.min,
                    selectedEdgeData.rtt_to_ms.max,
                  )}
                </dd>
              </div>
              <div>
                <dt>Window</dt>
                <dd>
                  {data.window.start} → {data.window.end}
                </dd>
              </div>
            </dl>
          )}
          {selectedEdge.adjacency === "gap" && (
            <p className="context-warning">
              Intermediate hops are unknown. This relationship is not claimed as a
              physical adjacency.
            </p>
          )}
          {view === "router" && selectedEdgeData && (
            <p className="context-help">
              RTT values are source-to-hop measurements, not physical link latency.
            </p>
          )}
          <p className="context-help">
            Route and trace evidence for this relationship is available in the
            evidence drawer directly below the topology graph.
          </p>
        </div>
      ) : focusedNode ? (
        <div className="context-inspector-body">
          <div className="context-primary">
            <span className="metric-label">
              {view === "asn" ? "Autonomous system" : "Router / IP"}
            </span>
            <code>{focusedNode.id}</code>
            {view === "asn" && asnHolders[focusedNode.id] && (
              <strong className="context-holder">{asnHolders[focusedNode.id]}</strong>
            )}
          </div>
          <dl className="context-facts">
            <div>
              <dt>Observations</dt>
              <dd>{focusedNode.observations.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Visible context</dt>
              <dd>One-hop neighborhood</dd>
            </div>
          </dl>
          <p className="context-help">
            Select a relationship touching this node to inspect the routes and
            traceroutes that support it.
          </p>
        </div>
      ) : (
        <div className="context-inspector-body">
          <dl className="context-facts overview-facts">
            <div>
              <dt>Coverage</dt>
              <dd>{data.coverage_actual.toFixed(3)}%</dd>
            </div>
            <div>
              <dt>{view === "asn" ? "ASNs" : "Nodes"}</dt>
              <dd>{data.summary.returned_nodes.toLocaleString()}</dd>
            </div>
            <div>
              <dt>{view === "asn" ? "Inter-AS edges" : "Edges"}</dt>
              <dd>{data.summary.returned_edges.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Resolution</dt>
              <dd>{data.resolution}</dd>
            </div>
          </dl>
          <p className="context-help">
            Select a node or relationship from the graph or exploration rail. Route
            selection will highlight the representative path; trace selection will
            replace it with the authoritative raw trace.
          </p>
        </div>
      )}
      </div>
    </aside>
  );
}
