import { useEffect, useRef } from "react";

import type { HealthCheck, HealthResponse, HealthStatus } from "./types";

interface HealthDrawerProps {
  open: boolean;
  health: HealthResponse | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onRefresh: () => void;
}

const CHECK_LABELS: Record<string, string> = {
  worker_timer: "Worker timer",
  worker_state: "Worker state",
  transform: "One-minute transform",
  api_status: "API status",
  topology_latency: "Topology latency",
};

function statusLabel(status: HealthStatus): string {
  if (status === "ok") return "Healthy";
  if (status === "warning") return "Warning";
  if (status === "critical") return "Critical";
  return "Unknown";
}

function statusIcon(status: HealthStatus): string {
  if (status === "ok") return "✓";
  if (status === "warning") return "!";
  if (status === "critical") return "!";
  return "–";
}

function formatSeconds(value: unknown): string | null {
  return typeof value === "number" ? `${value.toFixed(1)} s` : null;
}

function formatValue(value: unknown): string | null {
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (typeof value === "boolean") return value ? "yes" : "no";
  return null;
}

function checkFacts(check: HealthCheck): Array<[string, string]> {
  const facts: Array<[string, string]> = [];

  const seconds = [
    ["Worker lag", formatSeconds(check.watermark_lag_seconds)],
    ["Transform lag", formatSeconds(check.checkpoint_lag_seconds)],
    ["Elapsed", formatSeconds(check.elapsed_seconds)],
    ["Warning", formatSeconds(check.warning_lag_seconds ?? check.warning_seconds)],
    ["Critical", formatSeconds(check.critical_lag_seconds ?? check.critical_seconds)],
  ] as Array<[string, string | null]>;

  for (const [label, value] of seconds) {
    if (value !== null) facts.push([label, value]);
  }

  const direct = [
    ["State", check.state],
    ["Health", check.health],
    ["Checkpoint", check.checkpoint],
    ["Index failures", check.index_failures],
    ["Search failures", check.search_failures],
    ["Cluster", check.cluster_name],
    ["Elasticsearch", check.elasticsearch_version],
    ["Coverage", check.coverage_actual],
    ["Edges", check.returned_edges],
    ["Nodes", check.returned_nodes],
    ["Resolution", check.response_resolution],
  ] as Array<[string, unknown]>;

  for (const [label, raw] of direct) {
    const value = formatValue(raw);
    if (value !== null) facts.push([label, value]);
  }

  if (Array.isArray(check.missing_indices) && check.missing_indices.length > 0) {
    facts.push(["Missing indices", check.missing_indices.join(", ")]);
  }

  return facts;
}

function checkedAtLabel(health: HealthResponse | null): string {
  if (!health?.checked_at) return "Not available";
  const date = new Date(health.checked_at);
  return Number.isNaN(date.getTime())
    ? health.checked_at
    : date.toLocaleString();
}

export default function HealthDrawer({
  open,
  health,
  loading,
  error,
  onClose,
  onRefresh,
}: HealthDrawerProps) {
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    closeButtonRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const status = health?.status ?? "unknown";

  return (
    <div
      className="health-drawer-backdrop"
      role="presentation"
      onMouseDown={onClose}
    >
      <aside
        className="health-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="health-drawer-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="health-drawer-header">
          <div>
            <p className="eyebrow">TRACER v2 operations</p>
            <h2 id="health-drawer-title">System health</h2>
          </div>
          <div className="health-drawer-actions">
            <button
              className="secondary-button"
              type="button"
              disabled={loading}
              onClick={onRefresh}
            >
              {loading ? "Refreshing..." : "Refresh"}
            </button>
            <button
              ref={closeButtonRef}
              className="secondary-button"
              type="button"
              onClick={onClose}
            >
              Close health
            </button>
          </div>
        </header>

        <div className="health-drawer-body">
          <section className={`health-overall health-${status}`}>
            <span className="health-status-icon" aria-hidden="true">
              {statusIcon(status)}
            </span>
            <div>
              <span className="metric-label">Overall status</span>
              <strong>{statusLabel(status)}</strong>
              <p>{health?.message ?? "Health snapshot has not been loaded."}</p>
            </div>
          </section>

          <dl className="health-freshness">
            <div>
              <dt>Last checked</dt>
              <dd>{checkedAtLabel(health)}</dd>
            </div>
            <div>
              <dt>Snapshot age</dt>
              <dd>
                {health?.age_seconds === null || health?.age_seconds === undefined
                  ? "Unknown"
                  : `${health.age_seconds.toFixed(0)} s`}
              </dd>
            </div>
            <div>
              <dt>Freshness</dt>
              <dd>{health?.stale ? "Stale" : health ? "Current" : "Unknown"}</dd>
            </div>
            {health?.stale && health.reported_status && (
              <div>
                <dt>Last reported</dt>
                <dd>{statusLabel(health.reported_status)}</dd>
              </div>
            )}
          </dl>

          {error && (
            <div className="health-error" role="alert">
              {error}
            </div>
          )}

          <section className="health-pipeline" aria-label="Health checks">
            <div className="health-pipeline-heading">
              <div>
                <p className="eyebrow">Pipeline</p>
                <h3>raw ingest → worker → transform → API → topology response</h3>
              </div>
            </div>

            {health?.checks.length ? (
              <div className="health-check-list">
                {health.checks.map((check) => {
                  const checkStatus = check.status;
                  const facts = checkFacts(check);
                  return (
                    <article
                      className={`health-check-card health-${checkStatus}`}
                      key={check.name}
                    >
                      <header>
                        <span
                          className="health-status-icon"
                          aria-hidden="true"
                        >
                          {statusIcon(checkStatus)}
                        </span>
                        <div>
                          <h4>{CHECK_LABELS[check.name] ?? check.name}</h4>
                          <span>{statusLabel(checkStatus)}</span>
                        </div>
                      </header>
                      <p>{check.message}</p>
                      {facts.length > 0 && (
                        <dl>
                          {facts.map(([label, value]) => (
                            <div key={label}>
                              <dt>{label}</dt>
                              <dd>{value}</dd>
                            </div>
                          ))}
                        </dl>
                      )}
                    </article>
                  );
                })}
              </div>
            ) : (
              <p className="context-help">
                No individual health checks are available in the current snapshot.
              </p>
            )}
          </section>
        </div>
      </aside>
    </div>
  );
}
