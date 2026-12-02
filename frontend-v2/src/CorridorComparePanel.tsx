import { useEffect, useRef, useState } from "react";

import type { ComparePeriods } from "./api";
import TraceEvidence from "./TraceEvidence";
import type {
  CompareEvidence,
  CompareItemBase,
  CompareStatus,
  CorridorCompareResponse,
  TraceDetailResponse,
} from "./types";

interface CorridorComparePanelProps {
  periods: ComparePeriods;
  presets: { label: string; periods: ComparePeriods }[];
  result: CorridorCompareResponse | null;
  loading: boolean;
  error: string | null;
  asnHolders: Record<string, string>;
  selectedTraceId: string | null;
  traceDetail: TraceDetailResponse | null;
  traceLoading: boolean;
  traceError: string | null;
  onPeriodsChange: (periods: ComparePeriods) => void;
  onRun: () => void;
  onClose: () => void;
  onSelectEvidence: (evidence: CompareEvidence | null) => void;
}

const STATUS_LABEL: Record<CompareStatus, string> = {
  gained: "Gained",
  lost: "Lost",
  shifted: "Shifted",
  shared: "Unchanged",
  minor: "Minor",
};

const VERDICT_TEXT: Record<string, string> = {
  as_path_change: "AS-path change: the networks crossed differ between the periods.",
  router_change: "Router-level change inside the same networks: the AS path is unchanged.",
  share_shift: "No routers or networks appeared or disappeared; some traffic shares shifted.",
  stable: "Stable: nothing appeared, disappeared or shifted by the threshold.",
  insufficient_data: "Not enough comparable data.",
};

const EMPTY_TEXT: Record<string, string> = {
  source_site_unresolved: "The source site has no measured endpoints across these periods.",
  destination_site_unresolved: "The destination site has no measured endpoints across these periods.",
  no_common_host_pairs:
    "No host pair was measured in both periods, so a like-for-like comparison is not possible. Widen or move the periods.",
  no_traces_in_periods: "No traces were measured in these periods.",
};

function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function deltaPoints(value: number): string {
  const points = value * 100;
  return `${points >= 0 ? "+" : "−"}${Math.abs(points).toFixed(1)} pts`;
}

function rtt(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${value.toFixed(1)} ms`;
}

function asnLabel(asn: number | null | undefined, holders: Record<string, string>): string {
  if (asn === null || asn === undefined) return "unknown ASN";
  const holder = holders[`AS${asn}`];
  return holder ? `AS${asn} ${holder.length > 28 ? `${holder.slice(0, 27)}…` : holder}` : `AS${asn}`;
}

function StatusBadge({ status }: { status: CompareStatus }) {
  return (
    <span className={`change-badge ${status}`}>
      <i className={`change-swatch ${status}`} aria-hidden="true" />
      {STATUS_LABEL[status]}
    </span>
  );
}

interface Column<T> {
  header: string;
  cell: (row: T) => React.ReactNode;
}

function ChangeTable<T extends CompareItemBase>({
  title,
  rows,
  label,
  extra = [],
  selectedTraceId,
  onSelectEvidence,
}: {
  title: string;
  rows: T[];
  label: (row: T) => React.ReactNode;
  extra?: Column<T>[];
  selectedTraceId: string | null;
  onSelectEvidence: (evidence: CompareEvidence | null) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const changed = rows.filter((row) => row.status === "gained" || row.status === "lost" || row.status === "shifted");
  const unchanged = rows.length - changed.length;
  const visible = showAll ? rows : changed;
  return (
    <section className="compare-section" aria-label={title}>
      <div className="corridor-section-heading">
        <h3>{title}</h3>
        <span>
          {changed.length} changed
          {unchanged > 0 && (
            <button className="text-button" type="button" aria-pressed={showAll} onClick={() => setShowAll((v) => !v)}>
              {showAll ? "Hide unchanged" : `Show unchanged (${unchanged})`}
            </button>
          )}
        </span>
      </div>
      {visible.length === 0 ? (
        <p className="corridor-note">No changes.</p>
      ) : (
        <div className="timeline-table-wrap">
          <table className="timeline-table compare-table">
            <thead>
              <tr>
                <th scope="col">Item</th>
                <th scope="col">Status</th>
                <th scope="col">Before</th>
                <th scope="col">After</th>
                <th scope="col">Change</th>
                {extra.map((column) => (
                  <th scope="col" key={column.header}>{column.header}</th>
                ))}
                <th scope="col">Raw evidence</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => (
                <tr key={row.id} className={`compare-row ${row.status}`}>
                  <th scope="row">{label(row)}</th>
                  <td><StatusBadge status={row.status} /></td>
                  <td>{pct(row.before.share)}</td>
                  <td>{pct(row.after.share)}</td>
                  <td>{deltaPoints(row.share_delta)}</td>
                  {extra.map((column) => (
                    <td key={column.header}>{column.cell(row)}</td>
                  ))}
                  <td>
                    {(row.evidence ?? []).map((evidence) => (
                      <button
                        key={evidence.trace_id}
                        type="button"
                        className={`text-button evidence-link ${selectedTraceId === evidence.trace_id ? "selected" : ""}`}
                        aria-pressed={selectedTraceId === evidence.trace_id}
                        title={`${evidence.period} period · ${evidence.timestamp ?? ""}`}
                        onClick={() => onSelectEvidence(selectedTraceId === evidence.trace_id ? null : evidence)}
                      >
                        {evidence.period} trace {evidence.trace_id.slice(0, 8)}
                      </button>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function PeriodInput({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="compare-period-input">
      {label}
      <input value={value} spellCheck={false} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

export default function CorridorComparePanel({
  periods,
  presets,
  result,
  loading,
  error,
  asnHolders,
  selectedTraceId,
  traceDetail,
  traceLoading,
  traceError,
  onPeriodsChange,
  onRun,
  onClose,
  onSelectEvidence,
}: CorridorComparePanelProps) {
  const set = (key: keyof ComparePeriods) => (value: string) => onPeriodsChange({ ...periods, [key]: value });
  const verdict = result?.verdict;
  const panelRef = useRef<HTMLElement>(null);

  // The panel opens below the corridor summary; bring it into view once.
  useEffect(() => {
    panelRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, []);

  return (
    <section ref={panelRef} className="panel corridor-panel compare-panel" aria-label="Corridor comparison">
      <header className="corridor-header">
        <div>
          <p className="eyebrow">Before / after comparison</p>
          <h2 className="corridor-title">Did the route change?</h2>
          <p className="corridor-window">
            Compares host pairs measured in both periods; an item is gained or lost when it carries at least{" "}
            {pct(result?.parameters.min_share ?? 0.05)} of one period's traces and is absent from the other.
          </p>
        </div>
        <button className="secondary-button corridor-toggle" type="button" onClick={onClose}>
          Close comparison
        </button>
      </header>

      <form
        className="compare-periods"
        onSubmit={(event) => {
          event.preventDefault();
          onRun();
        }}
      >
        <fieldset>
          <legend>Before</legend>
          <PeriodInput label="Before start" value={periods.beforeStart} onChange={set("beforeStart")} />
          <PeriodInput label="Before end" value={periods.beforeEnd} onChange={set("beforeEnd")} />
        </fieldset>
        <fieldset>
          <legend>After</legend>
          <PeriodInput label="After start" value={periods.afterStart} onChange={set("afterStart")} />
          <PeriodInput label="After end" value={periods.afterEnd} onChange={set("afterEnd")} />
        </fieldset>
        <div className="compare-actions">
          <span className="compare-presets" aria-label="Comparison presets">
            {presets.map((preset) => (
              <button key={preset.label} className="secondary-button" type="button" onClick={() => onPeriodsChange(preset.periods)}>
                {preset.label}
              </button>
            ))}
          </span>
          <button className="rail-load-button" type="submit" disabled={loading}>
            {loading ? "Comparing…" : "Compare periods"}
          </button>
        </div>
        <p className="corridor-note">Tip: click a column of the corridor timeline to split the window there.</p>
      </form>

      {error && <p className="drilldown-error" role="alert">{error}</p>}

      {result && (
        <>
          {result.empty_reason ? (
            <p className="corridor-empty" role="status">{EMPTY_TEXT[result.empty_reason] ?? result.empty_reason}</p>
          ) : (
            <>
              <div className={`compare-verdict ${verdict?.kind}`} role="status" aria-label="Comparison verdict">
                <strong>{VERDICT_TEXT[verdict?.kind ?? "insufficient_data"]}</strong>
                <span>
                  {verdict?.as_level_changes ?? 0} network-level and {verdict?.router_level_changes ?? 0} router-level
                  {" "}items gained or lost · {verdict?.shifted_items ?? 0} shifted
                </span>
                <button
                  className="text-button"
                  type="button"
                  onClick={() =>
                    document.getElementById("topology-graph")?.scrollIntoView({ behavior: "smooth", block: "start" })
                  }
                >
                  Show diff graph
                </button>
              </div>
              {(verdict?.caveats ?? []).map((caveat) => (
                <p key={`${caveat.code}-${caveat.period ?? ""}`} className="corridor-note warning" role="note">
                  {caveat.message}
                </p>
              ))}
              {(["before", "after"] as const)
                .filter((name) => result.retention[name].exceeds_retention)
                .map((name) => (
                  <p key={name} className="corridor-note warning" role="note">
                    {name === "before" ? "Before" : "After"} period: {result.retention[name].message}
                  </p>
                ))}

              <div className="timeline-table-wrap">
                <table className="timeline-table" aria-label="Compared periods">
                  <thead>
                    <tr>
                      <th scope="col">Period</th>
                      <th scope="col">Window</th>
                      <th scope="col">Traces compared</th>
                      <th scope="col">Host pairs</th>
                      <th scope="col">Excluded host pairs</th>
                      <th scope="col">Reached destination</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(["before", "after"] as const).map((name) => {
                      const period = result.periods[name];
                      if (!period) return null;
                      return (
                        <tr key={name}>
                          <th scope="row">{name === "before" ? "Before" : "After"}</th>
                          <td className="compare-window">
                            {period.start}
                            <br />→ {period.end}
                          </td>
                          <td>
                            {(period.traces ?? period.traces_compared).toLocaleString()}
                            {period.compared_fraction !== null && ` (${pct(period.compared_fraction)} of measured)`}
                          </td>
                          <td>{(period.host_pairs_compared ?? []).length}</td>
                          <td>
                            {period.excluded_host_pairs.length === 0
                              ? "none"
                              : period.excluded_host_pairs
                                  .map((pair) => `${pair.src_host ?? pair.src_ip} → ${pair.dest_host ?? pair.dest_ip}`)
                                  .join(", ")}
                          </td>
                          <td>
                            {period.destination_reached_fraction === null || period.destination_reached_fraction === undefined
                              ? "–"
                              : pct(period.destination_reached_fraction)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <ChangeTable
                title="Networks (ASNs)"
                rows={result.asns}
                label={(row) => asnLabel(row.asn, asnHolders)}
                selectedTraceId={selectedTraceId}
                onSelectEvidence={onSelectEvidence}
              />
              <ChangeTable
                title="AS transitions"
                rows={result.as_transitions}
                label={(row) => `${asnLabel(row.from_asn, asnHolders)} → ${asnLabel(row.to_asn, asnHolders)}`}
                selectedTraceId={selectedTraceId}
                onSelectEvidence={onSelectEvidence}
              />
              <ChangeTable
                title="Routers"
                rows={result.routers}
                label={(row) => (
                  <>
                    <code>{row.ip}</code> <small>{asnLabel(row.asn, asnHolders)}</small>
                  </>
                )}
                extra={[
                  {
                    header: "Median source RTT",
                    cell: (row) => `${rtt(row.before.median_source_rtt_ms)} → ${rtt(row.after.median_source_rtt_ms)}`,
                  },
                ]}
                selectedTraceId={selectedTraceId}
                onSelectEvidence={onSelectEvidence}
              />
              <ChangeTable
                title="Links (observed)"
                rows={result.relationships}
                label={(row) => (
                  <>
                    <code>{row.from_ip}</code> → <code>{row.to_ip}</code>
                  </>
                )}
                selectedTraceId={selectedTraceId}
                onSelectEvidence={onSelectEvidence}
              />
              <ChangeTable
                title="Gaps (missing replies)"
                rows={result.gaps}
                label={(row) => (
                  <>
                    <code>{row.from_ip}</code> ⇢ <code>{row.to_ip}</code>
                  </>
                )}
                selectedTraceId={selectedTraceId}
                onSelectEvidence={onSelectEvidence}
              />

              {traceLoading && <p className="drilldown-empty">Loading raw trace…</p>}
              {traceError && <p className="drilldown-error" role="alert">{traceError}</p>}
              {traceDetail && (
                <div aria-label="Comparison raw trace evidence">
                  <h4>Raw trace {traceDetail.trace_id}</h4>
                  <TraceEvidence detail={traceDetail} />
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
