import { useId, useMemo, useState } from "react";

import CorridorTimeline, { asPathSeriesClass } from "./CorridorTimeline";
import { asPathLabel, corridorRouteOverlay } from "./corridorOverlay";
import { isFallbackIdentity, netsiteParents, provenance, requestedSide } from "./siteIdentity";
import TraceEvidence from "./TraceEvidence";
import type {
  CorridorRecentTrace,
  CorridorRoute,
  CorridorSummaryResponse,
  SiteResolutionSide,
  TraceDetailResponse,
} from "./types";

interface CorridorPanelProps {
  summary: CorridorSummaryResponse;
  asnHolders: Record<string, string>;
  selectedRouteId: string | null;
  selectedTraceId: string | null;
  traceDetail: TraceDetailResponse | null;
  traceLoading: boolean;
  traceError: string | null;
  onSelectRoute: (route: CorridorRoute | null) => void;
  onSelectTrace: (trace: CorridorRecentTrace | null) => void;
  /** Opens the before/after comparison; absent hides the control. */
  onCompare?: () => void;
  compareOpen?: boolean;
  onTimelineSplit?: (bucketStart: string) => void;
  compareSplitAt?: string | null;
}

function percent(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined ? "–" : `${(value * 100).toFixed(digits)}%`;
}

function timestampLabel(value: string | null): string {
  if (!value) return "unknown time";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function SiteHeading({ side, fallbackId }: { side: SiteResolutionSide | null; fallbackId: string }) {
  const label = provenance(side?.identity_source ?? null);
  if (side?.selector === "netsite") {
    const parents = netsiteParents(side);
    return (
      <span className="corridor-site">
        <strong>{side.netsite ?? fallbackId}</strong>
        <span
          className="provenance-badge producer"
          title="Selected by the producer's raw netsite label, as ps-triage names corridors"
        >
          Netsite
        </span>
        {parents && (
          <small>
            within {parents}{" "}
            {side.site_id && (
              <span className={`provenance-badge ${label.tone}`} title={label.description}>
                {label.short}
              </span>
            )}
          </small>
        )}
        {side.resolved && (
          <small>
            {side.endpoints.length} endpoint{side.endpoints.length === 1 ? "" : "s"} ·{" "}
            {side.address_families.join(" + ") || "no address family"}
          </small>
        )}
      </span>
    );
  }
  return (
    <span className="corridor-site">
      <strong>{side?.site_name ?? fallbackId}</strong>
      <span className={`provenance-badge ${label.tone}`} title={label.description}>
        {label.short}
      </span>
      {side && side.resolved && (
        <small>
          {side.endpoints.length} endpoint{side.endpoints.length === 1 ? "" : "s"} ·{" "}
          {side.address_families.join(" + ") || "no address family"}
        </small>
      )}
    </span>
  );
}

function sideName(
  side: SiteResolutionSide | null,
  summary: CorridorSummaryResponse,
  direction: "source" | "destination",
): string {
  const netsite = direction === "source" ? summary.filters.src_netsite : summary.filters.dest_netsite;
  if (netsite) return `netsite ${netsite}`;
  return side?.site_id ?? requestedSide(summary.filters, direction);
}

function emptyMessage(summary: CorridorSummaryResponse): string | null {
  const src = summary.site_resolution.source;
  const dest = summary.site_resolution.destination;
  switch (summary.empty_reason) {
    case "source_site_unresolved":
      return `No measured traceroute in this window has ${sideName(src, summary, "source")} as its source. Some sites only appear as destinations; try the reverse direction or another window.`;
    case "destination_site_unresolved":
      return `No measured traceroute in this window has ${sideName(dest, summary, "destination")} as its destination.`;
    case "no_traces_in_window":
      return "Both sites were measured in this window, but not toward each other. Choose a destination from the measured list or widen the window.";
    default:
      return null;
  }
}

function ResolutionDetails({ title, side }: { title: string; side: SiteResolutionSide | null }) {
  if (!side) return null;
  return (
    <div className="corridor-resolution-side">
      <h4>{title}</h4>
      {side.endpoints.length === 0 ? (
        <p className="corridor-note">No endpoints resolved in this window.</p>
      ) : (
        <ul>
          {side.endpoints.map((endpoint) => {
            const label = provenance(endpoint.identity_source);
            return (
              <li key={endpoint.ip}>
                <span className={`provenance-badge ${label.tone}`} title={label.description}>
                  {label.short}
                </span>{" "}
                <strong>{endpoint.host ?? "no host name"}</strong> <code>{endpoint.ip}</code>
                <small>
                  {endpoint.trace_count.toLocaleString()} traces
                  {endpoint.raw.rcsite ? ` · producer rcsite ${endpoint.raw.rcsite}` : ""}
                  {endpoint.raw.netsite ? ` · netsite ${endpoint.raw.netsite}` : ""}
                  {endpoint.historical_null_metadata ? " · includes observations recorded before site metadata existed" : ""}
                  {endpoint.override?.applied
                    ? ` · override reviewed by ${endpoint.override.reviewed_by} (${endpoint.override.reviewed_at}): ${endpoint.override.reason}`
                    : ""}
                </small>
              </li>
            );
          })}
        </ul>
      )}
      {side.diagnostics.scan_truncated && (
        <p className="corridor-note warning">Endpoint resolution hit its scan limit; some endpoints may be missing.</p>
      )}
    </div>
  );
}

export default function CorridorPanel({
  summary,
  asnHolders,
  selectedRouteId,
  selectedTraceId,
  traceDetail,
  traceLoading,
  traceError,
  onSelectRoute,
  onSelectTrace,
  onCompare,
  compareOpen = false,
  onTimelineSplit,
  compareSplitAt = null,
}: CorridorPanelProps) {
  const [groupFilter, setGroupFilter] = useState<string | null>(null);
  // Collapsing keeps the topology (with any highlighted route) in view; the
  // body is hidden, not unmounted, so filters and view choices survive.
  const [expanded, setExpanded] = useState(true);
  const bodyId = useId();
  const src = summary.site_resolution.source;
  const dest = summary.site_resolution.destination;
  const empty = emptyMessage(summary);
  const totals = summary.summary;
  const groups = summary.as_path_groups;
  const groupIndex = useMemo(
    () => new Map(groups.map((group, index) => [group.as_path_key, index])),
    [groups],
  );
  const visibleRoutes = groupFilter
    ? summary.routes.filter((route) => route.as_path_key === groupFilter)
    : summary.routes;
  const selectedRoute = summary.routes.find((route) => route.route_id === selectedRouteId) ?? null;
  const selectedRoutePath = selectedRoute ? corridorRouteOverlay(selectedRoute) : null;
  const fallback = isFallbackIdentity(src?.identity_source) || isFallbackIdentity(dest?.identity_source);

  function groupLabel(key: string): string {
    const group = groups.find((item) => item.as_path_key === key);
    return group ? asPathLabel(group.as_path, asnHolders) : key;
  }

  return (
    <section className="panel corridor-panel" aria-label="Site corridor investigation">
      <header className="corridor-header">
        <div>
          <p className="eyebrow">Site corridor</p>
          <h2 className="corridor-title">
            <SiteHeading side={src} fallbackId={requestedSide(summary.filters, "source")} />
            <span aria-hidden="true" className="corridor-arrow">→</span>
            <SiteHeading side={dest} fallbackId={requestedSide(summary.filters, "destination")} />
          </h2>
          <p className="corridor-window">
            {summary.window.start} → {summary.window.end}
            {summary.filters.ipv6 === true ? " · IPv6" : summary.filters.ipv6 === false ? " · IPv4" : ""}
          </p>
        </div>
        {!empty && onCompare && (
          <button
            className="secondary-button corridor-compare-button"
            type="button"
            aria-pressed={compareOpen}
            onClick={onCompare}
          >
            Compare periods
          </button>
        )}
        {!empty && (
          <button
            className="secondary-button corridor-toggle"
            type="button"
            aria-expanded={expanded}
            aria-controls={bodyId}
            onClick={() => setExpanded((current) => !current)}
          >
            {expanded ? "Collapse summary" : "Expand summary"}
          </button>
        )}
        {!empty && (
          <dl className="corridor-metrics">
            <div><dt>Traces</dt><dd>{totals.traces.toLocaleString()}</dd></div>
            <div><dt>Host pairs</dt><dd>{totals.host_pairs.toLocaleString()}</dd></div>
            <div><dt>AS paths</dt><dd>{totals.as_path_variants.toLocaleString()}</dd></div>
            <div><dt>Router-level variants</dt><dd>{totals.route_variants.toLocaleString()}</dd></div>
            <div><dt>Reached destination</dt><dd>{percent(totals.destination_reached_fraction)}</dd></div>
          </dl>
        )}
      </header>

      {!empty && !expanded && (
        <div className="corridor-collapsed" aria-label="Collapsed corridor summary">
          {selectedRoute ? (
            <>
              <span>
                <span className="metric-label">Highlighted on topology</span>{" "}
                <strong>Route #{selectedRoute.rank}</strong> · {percent(selectedRoute.share)} of traces ·{" "}
                {asPathLabel(selectedRoute.as_path, asnHolders)}
                {selectedTraceId ? (
                  <>
                    {" "}· raw trace <code>{selectedTraceId}</code>
                  </>
                ) : null}
              </span>
              <button className="text-button" type="button" onClick={() => onSelectRoute(null)}>
                Clear highlight
              </button>
            </>
          ) : (
            <span>
              Summary collapsed. Expand it to choose an AS path or route variant to highlight on the topology.
            </span>
          )}
        </div>
      )}

      <div id={bodyId} className="corridor-body" hidden={!empty && !expanded}>

        {summary.retention.exceeds_retention && (
          <p className="corridor-note warning" role="note">
            The window starts before the 48 h observation retention; older evidence is not available.
          </p>
        )}
        {fallback && !empty && (
          <p className="corridor-note" role="note">
            At least one site is identified only by host name or IP (no CRIC or reviewed mapping), so it may be one of several endpoints of the same institution.
          </p>
        )}

        {empty ? (
          <p className="corridor-empty" role="status">{empty}</p>
        ) : (
          <>
            {!summary.ranking.complete && (
              <p className="corridor-note warning" role="note">
                Ranking incomplete: only the newest {summary.ranking.traces_scanned.toLocaleString()} traces (scan limit) were ranked; traces before {timestampLabel(summary.ranking.oldest_scanned)} are excluded.
              </p>
            )}
            {totals.destination_reached_traces === 0 && (
              <p className="corridor-note" role="note">
                No trace reached the destination host in this window. Paths end where replies stopped (for example filtered or non-responding final hops); TRACER never draws an inferred link to the destination.
              </p>
            )}

            <section className="corridor-section" aria-label="AS paths">
              <div className="corridor-section-heading">
                <h3>AS paths</h3>
                <span>
                  {percent(summary.as_path_grouping.coverage, 0)} of traces grouped
                  {groupFilter && (
                    <button className="text-button" type="button" onClick={() => setGroupFilter(null)}>
                      Show all paths
                    </button>
                  )}
                </span>
              </div>
              <ol className="as-path-groups">
                {groups.slice(0, 8).map((group, index) => (
                  <li key={group.as_path_key}>
                    <button
                      type="button"
                      className={`as-path-group ${groupFilter === group.as_path_key ? "selected" : ""}`}
                      aria-pressed={groupFilter === group.as_path_key}
                      onClick={() =>
                        setGroupFilter((current) => (current === group.as_path_key ? null : group.as_path_key))
                      }
                    >
                      <i className={`timeline-swatch ${asPathSeriesClass(index)}`} aria-hidden="true" />
                      <span className="as-path-chain">{asPathLabel(group.as_path, asnHolders)}</span>
                      <span className="as-path-share">
                        <span className="share-bar" aria-hidden="true"><i style={{ width: `${group.share * 100}%` }} /></span>
                        {percent(group.share)} · {group.traces.toLocaleString()} traces
                      </span>
                      <small>
                        {group.router_level_variation
                          ? `${group.route_variants} router-level variants on this AS path`
                          : "single router-level path"}
                        {group.destination_reached_traces === 0 ? " · destination never reached" : ""}
                      </small>
                    </button>
                  </li>
                ))}
              </ol>
            </section>

            {summary.timeline && (
              <CorridorTimeline
                timeline={summary.timeline}
                groupKeys={groups.map((group) => group.as_path_key)}
                groupLabel={groupLabel}
                selectedGroupKey={groupFilter}
                onSplit={compareOpen ? onTimelineSplit : undefined}
                splitAt={compareOpen ? compareSplitAt : null}
              />
            )}

            <section className="corridor-section" aria-label="Route variants">
              <div className="corridor-section-heading">
                <h3>Router-level route variants</h3>
                <span>
                  ranked by distinct traces{summary.ranking.complete ? " (complete)" : " (incomplete)"} ·
                  top {summary.routes.length} of {totals.route_variants.toLocaleString()}
                </span>
              </div>
              {visibleRoutes.length === 0 && (
                <p className="corridor-note">No listed variant uses this AS path; it appears only among lower-ranked variants.</p>
              )}
              <ol className="corridor-routes">
                {visibleRoutes.map((route) => {
                  const selected = route.route_id === selectedRouteId;
                  const index = route.as_path_key ? groupIndex.get(route.as_path_key) ?? 99 : 99;
                  return (
                    <li key={route.route_id} className={selected ? "selected" : ""}>
                      <button
                        type="button"
                        className="corridor-route"
                        aria-pressed={selected}
                        aria-label={`Route variant rank ${route.rank}`}
                        onClick={() => onSelectRoute(selected ? null : route)}
                      >
                        <span className="route-variant-rank">#{route.rank}</span>
                        <span className="corridor-route-hosts">
                          {route.src_host ?? route.src} <span aria-hidden="true">→</span> {route.dest_host ?? route.dest}
                          <small>{route.address_family}</small>
                        </span>
                        <span className="as-path-share">
                          <span className="share-bar" aria-hidden="true"><i style={{ width: `${route.share * 100}%` }} /></span>
                          {percent(route.share)} · {route.traces.toLocaleString()} traces
                        </span>
                        <span className="corridor-route-path">
                          <i className={`timeline-swatch ${asPathSeriesClass(index)}`} aria-hidden="true" />
                          {asPathLabel(route.as_path, asnHolders)}
                          {route.path && route.path.gap_relationships > 0 &&
                            ` · ${route.path.gap_relationships} gap${route.path.gap_relationships === 1 ? "" : "s"} (${route.path.missing_hops} TTL${route.path.missing_hops === 1 ? "" : "s"} without reply)`}
                          {route.destination_reached_traces === 0 ? " · incomplete" : ""}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            </section>

            {selectedRoute && (
              <section className="corridor-section corridor-evidence" aria-label="Selected route evidence">
                <div className="corridor-section-heading">
                  <h3>Route #{selectedRoute.rank}: representative path</h3>
                  <span>highlighted on the topology</span>
                </div>
                {selectedRoutePath ? (
                  <TraceEvidence detail={selectedRoutePath} />
                ) : (
                  <p className="corridor-note">No reconstructed path is available for this variant.</p>
                )}

                <h4>Recent traces on this route</h4>
                <ol className="corridor-recent-traces">
                  {selectedRoute.recent_traces.map((trace) => (
                    <li key={trace.trace_id}>
                      <button
                        type="button"
                        className={`drilldown-item ${selectedTraceId === trace.trace_id ? "selected" : ""}`}
                        aria-pressed={selectedTraceId === trace.trace_id}
                        onClick={() => onSelectTrace(selectedTraceId === trace.trace_id ? null : trace)}
                      >
                        <span className="drilldown-item-title">{timestampLabel(trace.timestamp)}</span>
                        <span>{trace.destination_reached ? "Destination reached" : "Destination not reached"}</span>
                        <code title={trace.trace_id}>{trace.trace_id}</code>
                      </button>
                    </li>
                  ))}
                </ol>
                {traceLoading && <p className="drilldown-empty">Loading raw trace…</p>}
                {traceError && <p className="drilldown-error" role="alert">{traceError}</p>}
                {traceDetail && (
                  <div aria-label="Raw trace evidence">
                    <h4>Raw trace {traceDetail.trace_id}</h4>
                    <TraceEvidence detail={traceDetail} />
                  </div>
                )}
              </section>
            )}

            <details className="corridor-section corridor-host-pairs">
              <summary>Host pairs ({summary.host_pairs.length})</summary>
              <div className="timeline-table-wrap">
                <table className="timeline-table">
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Destination</th>
                      <th scope="col">Family</th>
                      <th scope="col">Traces</th>
                      <th scope="col">Route variants</th>
                      <th scope="col">Reached</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.host_pairs.map((pair) => (
                      <tr key={`${pair.src_ip}|${pair.dest_ip}|${pair.address_family}`}>
                        <td>{pair.src_host ?? "–"} <code>{pair.src_ip}</code></td>
                        <td>{pair.dest_host ?? "–"} <code>{pair.dest_ip}</code></td>
                        <td>{pair.address_family}</td>
                        <td>{pair.traces.toLocaleString()}</td>
                        <td>{pair.route_variants.toLocaleString()}</td>
                        <td>{pair.destination_reached_traces.toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </>
        )}

        <details className="corridor-section corridor-resolution">
          <summary>How these sites were resolved</summary>
          <ResolutionDetails title="Source endpoints" side={src} />
          <ResolutionDetails title="Destination endpoints" side={dest} />
        </details>
      </div>
    </section>
  );
}
