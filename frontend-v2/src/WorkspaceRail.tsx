import { FormEvent, useMemo, useState } from "react";

import SitePicker, { type SiteOption } from "./SitePicker";

import type {
  AddressFamily,
  SelectedTopologyEdge,
  TopologyEdge,
  TopologyResponse,
  TopologyView,
} from "./types";

const coverageOptions = [90, 95, 99, 100];

/**
 * A side selected by the producer's raw netsite (how ps-triage names
 * corridors). It is narrower than the normalized site that contains it.
 */
function NetsiteScope({
  side,
  netsite,
  parent,
  onWiden,
  onClear,
}: {
  side: "Source" | "Destination";
  netsite: string;
  parent: string | null;
  onWiden: () => void;
  onClear: () => void;
}) {
  return (
    <div className="netsite-scope" role="group" aria-label={`${side} netsite scope`}>
      <span className="netsite-scope-value">
        <span className="provenance-badge producer" title="Raw network-site label reported by the measurement producer">
          Netsite
        </span>
        <code>{netsite}</code>
        {parent && <small>within {parent}</small>}
      </span>
      <small>Only endpoints reporting this producer netsite, as named by ps-triage.</small>
      <span className="rail-subheading-actions">
        {parent && (
          <button className="text-button" type="button" onClick={onWiden}>
            Use whole site {parent}
          </button>
        )}
        <button className="text-button" type="button" onClick={onClear}>
          Clear netsite
        </button>
      </span>
    </div>
  );
}
const quickRanges = [
  { label: "15m", start: "now-15m" },
  { label: "1h", start: "now-1h" },
  { label: "6h", start: "now-6h" },
  { label: "24h", start: "now-24h" },
] as const;

interface WorkspaceRailProps {
  start: string;
  end: string;
  /** The fixed coverage choice, or null for automatic. */
  coverage: number | null;
  /** What automatic coverage resolves to for the current filters. */
  autoCoverage: number;
  view: TopologyView;
  family: AddressFamily;
  sourceFilter: string;
  destinationFilter: string;
  sourceSite: string;
  destinationSite: string;
  /** Set only when the side is scoped by netsite instead of a site. */
  sourceNetsite: string;
  destinationNetsite: string;
  /** Parent site to widen a netsite scope to, when exactly one is known. */
  sourceNetsiteParent: string | null;
  destinationNetsiteParent: string | null;
  siteOptions: SiteOption[];
  destinationOptions: SiteOption[];
  directoryStatus: string;
  destinationStatus: string;
  measuredDestinationsOnly: boolean;
  /** Observation-stream retention reported by the API, e.g. "10 days". */
  observationRetention: string | null;
  includeGaps: boolean;
  loading: boolean;
  data: TopologyResponse | null;
  focusedNode: string | null;
  selectedEdge: SelectedTopologyEdge | null;
  nodeSearch: string;
  asnHolders: Record<string, string>;
  onStartChange: (value: string) => void;
  onEndChange: (value: string) => void;
  onCoverageChange: (value: number | null) => void;
  onViewChange: (value: TopologyView) => void;
  onFamilyChange: (value: AddressFamily) => void;
  onSourceFilterChange: (value: string) => void;
  onDestinationFilterChange: (value: string) => void;
  onSourceSiteChange: (value: string) => void;
  onDestinationSiteChange: (value: string) => void;
  onSourceNetsiteChange: (value: string) => void;
  onDestinationNetsiteChange: (value: string) => void;
  onSwapSites: () => void;
  onMeasuredDestinationsOnlyChange: (value: boolean) => void;
  onIncludeGapsChange: (value: boolean) => void;
  onNodeSearchChange: (value: string) => void;
  onLoad: (event?: FormEvent) => void | Promise<void>;
  onFocusNode: (nodeId: string) => void;
  onSelectRelationship: (edge: SelectedTopologyEdge) => void;
  onClearExploration: () => void;
}

function selectedEdgeFromTopology(
  edge: TopologyEdge,
  kind: TopologyView,
): SelectedTopologyEdge {
  return {
    source: edge.source,
    target: edge.target,
    observations: edge.observations,
    adjacency: edge.adjacency ?? "observed",
    kind,
  };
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

export default function WorkspaceRail({
  start,
  end,
  coverage,
  autoCoverage,
  view,
  family,
  sourceFilter,
  destinationFilter,
  sourceSite,
  destinationSite,
  sourceNetsite,
  destinationNetsite,
  sourceNetsiteParent,
  destinationNetsiteParent,
  siteOptions,
  destinationOptions,
  directoryStatus,
  destinationStatus,
  measuredDestinationsOnly,
  observationRetention,
  includeGaps,
  loading,
  data,
  focusedNode,
  selectedEdge,
  nodeSearch,
  asnHolders,
  onStartChange,
  onEndChange,
  onCoverageChange,
  onViewChange,
  onFamilyChange,
  onSourceFilterChange,
  onDestinationFilterChange,
  onSourceSiteChange,
  onDestinationSiteChange,
  onSourceNetsiteChange,
  onDestinationNetsiteChange,
  onSwapSites,
  onMeasuredDestinationsOnlyChange,
  onIncludeGapsChange,
  onNodeSearchChange,
  onLoad,
  onFocusNode,
  onSelectRelationship,
  onClearExploration,
}: WorkspaceRailProps) {
  const [compactOpen, setCompactOpen] = useState(false);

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

  const nodeMatches = useMemo(() => {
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

  const hasExploration = Boolean(focusedNode || selectedEdge);
  const hasPathFilters = Boolean(sourceFilter || destinationFilter);
  const hasSourceSide = Boolean(sourceSite || sourceNetsite);
  const hasDestinationSide = Boolean(destinationSite || destinationNetsite);
  const hasSites = hasSourceSide || hasDestinationSide;

  function applyQuickRange(rangeStart: string) {
    onStartChange(rangeStart);
    onEndChange("now");
  }

  function submit(event: FormEvent) {
    void onLoad(event);
  }

  return (
    <aside
      className="panel workspace-rail"
      aria-label="Query and topology exploration controls"
    >
      <button
        className="responsive-panel-toggle"
        type="button"
        aria-expanded={compactOpen}
        aria-controls="workspace-rail-content"
        onClick={() => setCompactOpen((current) => !current)}
      >
        <span>
          <span className="metric-label">Filters & exploration</span>
          <strong>{view === "asn" ? "ASN overview" : "Router topology"} · {start} → {end}</strong>
        </span>
        <span aria-hidden="true">{compactOpen ? "−" : "+"}</span>
      </button>

      <div
        id="workspace-rail-content"
        className={`responsive-panel-content ${compactOpen ? "compact-open" : ""}`}
      >
      <form className="rail-controls" onSubmit={submit}>
        <div className="rail-section-heading">
          <div>
            <p className="eyebrow">Query</p>
            <h2>Topology window</h2>
          </div>
          {hasExploration && (
            <button
              className="secondary-button rail-clear-button"
              type="button"
              onClick={onClearExploration}
            >
              Clear focus
            </button>
          )}
        </div>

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
          Start
          <input
            value={start}
            onChange={(event) => onStartChange(event.target.value)}
          />
        </label>

        <label>
          End
          <input
            value={end}
            onChange={(event) => onEndChange(event.target.value)}
          />
        </label>

        <div className="rail-control-pair">
          <label>
            Coverage
            <select
              value={coverage ?? "auto"}
              onChange={(event) =>
                onCoverageChange(event.target.value === "auto" ? null : Number(event.target.value))
              }
              title="Auto shows every observed link once a site, netsite or IP is selected, and the busiest links carrying 90% of observations for the unscoped overview."
            >
              <option value="auto">Auto ({autoCoverage}%)</option>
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
              onChange={(event) =>
                onViewChange(event.target.value as TopologyView)
              }
            >
              <option value="asn">ASN overview</option>
              <option value="router">Router topology</option>
            </select>
          </label>
        </div>

        <label>
          Address family
          <select
            value={family}
            onChange={(event) =>
              onFamilyChange(event.target.value as AddressFamily)
            }
          >
            <option value="all">IPv4 + IPv6</option>
            <option value="ipv4">IPv4</option>
            <option value="ipv6">IPv6</option>
          </select>
        </label>

        {view === "asn" ? (
          <div className="rail-static-control">
            <span className="control-label">ASN semantics</span>
            <span className="checkbox-row">Observed inter-AS transitions only</span>
          </div>
        ) : (
          <label className="checkbox-control">
            Gap overlay
            <span className="checkbox-row">
              <input
                type="checkbox"
                checked={includeGaps}
                onChange={(event) =>
                  onIncludeGapsChange(event.target.checked)
                }
              />
              <span>
                {includeGaps ? "Include gaps" : "Observed links only"}
              </span>
            </span>
          </label>
        )}

        <div className="rail-path-context rail-corridor" aria-label="Site corridor">
          <div className="rail-subheading">
            <span className="metric-label">Site corridor</span>
            {hasSites && (
              <span className="rail-subheading-actions">
                <button
                  className="text-button"
                  type="button"
                  onClick={onSwapSites}
                  aria-label="Swap source and destination sites"
                >
                  Swap
                </button>
                <button
                  className="text-button"
                  type="button"
                  onClick={() => {
                    onSourceSiteChange("");
                    onDestinationSiteChange("");
                    onSourceNetsiteChange("");
                    onDestinationNetsiteChange("");
                  }}
                >
                  Clear
                </button>
              </span>
            )}
          </div>

          <SitePicker
            label="Source site"
            value={sourceSite}
            options={siteOptions}
            onChange={onSourceSiteChange}
            placeholder="Site, institution, host or IP"
            hint={directoryStatus}
          />
          {sourceNetsite && (
            <NetsiteScope
              side="Source"
              netsite={sourceNetsite}
              parent={sourceNetsiteParent}
              onWiden={() => sourceNetsiteParent && onSourceSiteChange(sourceNetsiteParent)}
              onClear={() => onSourceNetsiteChange("")}
            />
          )}

          <SitePicker
            label="Destination site"
            value={destinationSite}
            options={measuredDestinationsOnly && destinationOptions.length > 0 ? destinationOptions : siteOptions}
            onChange={onDestinationSiteChange}
            placeholder={hasSourceSide ? "Measured destinations first" : "Site, institution, host or IP"}
            hint={destinationStatus}
          />
          {destinationNetsite && (
            <NetsiteScope
              side="Destination"
              netsite={destinationNetsite}
              parent={destinationNetsiteParent}
              onWiden={() => destinationNetsiteParent && onDestinationSiteChange(destinationNetsiteParent)}
              onClear={() => onDestinationNetsiteChange("")}
            />
          )}

          {hasSourceSide && (
            <label className="checkbox-control rail-inline-checkbox">
              <span className="checkbox-row">
                <input
                  type="checkbox"
                  checked={measuredDestinationsOnly}
                  onChange={(event) => onMeasuredDestinationsOnlyChange(event.target.checked)}
                />
                <span>Only destinations measured from the source</span>
              </span>
            </label>
          )}

          {hasSites && (
            <p className="rail-note">
              Site, route and trace evidence comes from the observation stream
              {observationRetention ? `, which keeps the last ${observationRetention}` : ""}.
            </p>
          )}

          <details className="rail-advanced" open={hasPathFilters}>
            <summary>Advanced: endpoint IPs</summary>
            <div className="rail-subheading">
              <span className="metric-label">Exact endpoint IP</span>
              {hasPathFilters && (
                <button
                  className="text-button"
                  type="button"
                  onClick={() => {
                    onSourceFilterChange("");
                    onDestinationFilterChange("");
                  }}
                >
                  Clear
                </button>
              )}
            </div>

            <label>
              Source IP
              <input
                value={sourceFilter}
                placeholder={hasSourceSide ? "Using source site" : "Any source"}
                disabled={hasSourceSide}
                onChange={(event) => onSourceFilterChange(event.target.value)}
              />
            </label>

            <label>
              Destination IP
              <input
                value={destinationFilter}
                placeholder={hasDestinationSide ? "Using destination site" : "Any destination"}
                disabled={hasDestinationSide}
                onChange={(event) =>
                  onDestinationFilterChange(event.target.value)
                }
              />
            </label>
          </details>
        </div>

        <button className="rail-load-button" type="submit" disabled={loading}>
          {loading
            ? "Loading..."
            : hasSourceSide && hasDestinationSide
              ? "Load corridor"
              : "Load topology"}
        </button>
      </form>

      <section className="rail-exploration" aria-label="Explore topology">
        <div className="rail-section-heading">
          <div>
            <p className="eyebrow">Explore</p>
            <h2>{data ? "Find a starting point" : "Load topology first"}</h2>
          </div>
        </div>

        {!data ? (
          <p className="exploration-help">
            Choose a time window and topology view, then load the graph. Router,
            ASN, and relationship exploration will appear here.
          </p>
        ) : (
          <>
            <p className="exploration-help">
              {view === "asn"
                ? "Start from a busy autonomous system or observed inter-AS transition."
                : "Search for a router or start from a busy router or relationship."}
            </p>

            <label className="router-search">
              {view === "asn" ? "Search ASN" : "Search router / IP"}
              <input
                type="search"
                value={nodeSearch}
                placeholder={
                  view === "asn"
                    ? "AS number or holder name"
                    : "IPv4 or IPv6 address"
                }
                onChange={(event) => onNodeSearchChange(event.target.value)}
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
                {nodeMatches.map((node) => (
                  <button
                    className={`exploration-item ${
                      focusedNode === node.id ? "selected" : ""
                    }`}
                    type="button"
                    key={node.id}
                    onClick={() => onFocusNode(node.id)}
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
                {nodeMatches.length === 0 && (
                  <p className="exploration-empty">
                    No returned {view === "asn" ? "ASN" : "router"} matches this
                    search.
                  </p>
                )}
              </div>
            </section>

            <section
              className="exploration-section"
              aria-label="Top relationships"
            >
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
                      className={`exploration-item relationship-item ${
                        selected ? "selected" : ""
                      }`}
                      type="button"
                      key={`${edge.source}|${edge.target}|${adjacency}`}
                      onClick={() =>
                        onSelectRelationship(
                          selectedEdgeFromTopology(edge, view),
                        )
                      }
                    >
                      <span className="relationship-addresses">
                        <code>{edge.source}</code>
                        <span aria-hidden="true">→</span>
                        <code>{edge.target}</code>
                      </span>
                      <span className="relationship-meta">
                        <span
                          className={`adjacency-badge ${adjacency}`}
                        >
                          {adjacency}
                        </span>
                        <strong>{edge.observations.toLocaleString()}</strong>
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          </>
        )}
      </section>
      </div>
    </aside>
  );
}
