import { useState } from "react";

import type { CorridorSummaryResponse } from "./types";

/**
 * Corridor timeline: one stacked column per time bucket, segmented by AS-path
 * group. Identity uses three validated categorical hues (top AS paths) plus a
 * neutral "Other" for remaining AS paths and traces whose path was not
 * reconstructed. Palette validated against the TRACER panel surface (#0a214b):
 * worst all-pairs CVD dE 14.6, normal-vision dE 22.0, contrast >= 3:1.
 */
export const AS_PATH_SERIES_LIMIT = 3;
const SERIES_CLASS = ["as-path-1", "as-path-2", "as-path-3"];
const OTHER_CLASS = "as-path-other";

export function asPathSeriesClass(index: number): string {
  return index < AS_PATH_SERIES_LIMIT ? SERIES_CLASS[index] : OTHER_CLASS;
}

interface CorridorTimelineProps {
  timeline: NonNullable<CorridorSummaryResponse["timeline"]>;
  groupKeys: string[];
  groupLabel: (key: string) => string;
  selectedGroupKey: string | null;
  /** When set, columns become "split comparison here" controls. */
  onSplit?: (bucketStart: string) => void;
  splitAt?: string | null;
}

interface Segment {
  key: string;
  label: string;
  className: string;
  value: number;
}

function timeLabel(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export default function CorridorTimeline({
  timeline,
  groupKeys,
  groupLabel,
  selectedGroupKey,
  onSplit,
  splitAt = null,
}: CorridorTimelineProps) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);

  const seriesKeys = groupKeys.slice(0, AS_PATH_SERIES_LIMIT);
  const buckets = timeline.buckets.map((bucket) => {
    const segments: Segment[] = seriesKeys.map((key, index) => ({
      key,
      label: groupLabel(key),
      className: SERIES_CLASS[index],
      value: bucket.as_paths[key] ?? 0,
    }));
    const listed = seriesKeys.reduce((total, key) => total + (bucket.as_paths[key] ?? 0), 0);
    segments.push({
      key: "other",
      label: "Other AS paths / path not reconstructed",
      className: OTHER_CLASS,
      value: Math.max(0, bucket.traces - listed),
    });
    return { bucket, segments };
  });
  const maxTotal = Math.max(1, ...timeline.buckets.map((bucket) => bucket.traces));
  const legend = [
    ...seriesKeys.map((key, index) => ({ key, label: groupLabel(key), className: SERIES_CLASS[index] })),
    { key: "other", label: "Other AS paths / path not reconstructed", className: OTHER_CLASS },
  ];
  const hoveredBucket = hovered !== null ? buckets[hovered] : null;
  const first = timeline.buckets[0];
  const last = timeline.buckets[timeline.buckets.length - 1];

  return (
    <section className="corridor-timeline" aria-label="Traces over time by AS path">
      <div className="corridor-section-heading">
        <h3>When each AS path was observed</h3>
        <button className="text-button" type="button" aria-pressed={showTable} onClick={() => setShowTable((v) => !v)}>
          {showTable ? "Show chart" : "Show table"}
        </button>
      </div>

      <ul className="timeline-legend" aria-label="AS path legend">
        {legend.map((item) => (
          <li key={item.key} className={selectedGroupKey && item.key !== selectedGroupKey ? "dimmed" : ""}>
            <i className={`timeline-swatch ${item.className}`} aria-hidden="true" />
            <span>{item.label}</span>
          </li>
        ))}
      </ul>

      {showTable ? (
        <div className="timeline-table-wrap">
          <table className="timeline-table">
            <caption className="visually-hidden">Traces per time bucket by AS path</caption>
            <thead>
              <tr>
                <th scope="col">Bucket start</th>
                <th scope="col">Traces</th>
                {legend.map((item) => (
                  <th scope="col" key={item.key}>{item.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {buckets.map(({ bucket, segments }) => (
                <tr key={bucket.start}>
                  <th scope="row">{timeLabel(bucket.start)}</th>
                  <td>{bucket.traces.toLocaleString()}</td>
                  {segments.map((segment) => (
                    <td key={segment.key}>{segment.value.toLocaleString()}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="timeline-plot">
          <span className="timeline-ymax" aria-hidden="true">
            {maxTotal.toLocaleString()} traces
          </span>
          <div className="timeline-columns" onMouseLeave={() => setHovered(null)}>
            {buckets.map(({ bucket, segments }, index) => (
              <div
                key={bucket.start}
                className={`timeline-column ${hovered === index ? "hovered" : ""} ${
                  onSplit ? "splittable" : ""
                } ${splitAt && Date.parse(splitAt) === Date.parse(bucket.start) ? "split-marker" : ""}`}
                tabIndex={0}
                role={onSplit ? "button" : "img"}
                aria-label={`${onSplit ? `Split comparison at ${timeLabel(bucket.start)}. ` : ""}${timeLabel(
                  bucket.start,
                )}: ${bucket.traces} traces; ${segments
                  .filter((s) => s.value > 0)
                  .map((s) => `${s.label} ${s.value}`)
                  .join(", ") || "no traces"}`}
                onClick={onSplit ? () => onSplit(bucket.start) : undefined}
                onKeyDown={
                  onSplit
                    ? (event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          onSplit(bucket.start);
                        }
                      }
                    : undefined
                }
                onMouseEnter={() => setHovered(index)}
                onFocus={() => setHovered(index)}
                onBlur={() => setHovered(null)}
              >
                <div className="timeline-stack" style={{ height: `${(bucket.traces / maxTotal) * 100}%` }}>
                  {segments
                    .filter((segment) => segment.value > 0)
                    .map((segment) => (
                      <span
                        key={segment.key}
                        className={`timeline-segment ${segment.className} ${
                          selectedGroupKey && segment.key !== selectedGroupKey ? "dimmed" : ""
                        }`}
                        style={{ flexGrow: segment.value }}
                      />
                    ))}
                </div>
              </div>
            ))}
          </div>
          <div className="timeline-axis" aria-hidden="true">
            <span>{first ? timeLabel(first.start) : ""}</span>
            <span>{Math.round(timeline.bucket_seconds / 60)} min buckets</span>
            <span>{last ? timeLabel(last.end) : ""}</span>
          </div>
          {hoveredBucket && (
            <div className="timeline-tooltip" role="status">
              <strong>
                {timeLabel(hoveredBucket.bucket.start)} – {timeLabel(hoveredBucket.bucket.end)}
              </strong>
              <span>{hoveredBucket.bucket.traces.toLocaleString()} traces</span>
              {hoveredBucket.segments.map((segment) => (
                <span key={segment.key} className="timeline-tooltip-row">
                  <i className={`timeline-swatch ${segment.className}`} aria-hidden="true" />
                  {segment.label}: {segment.value.toLocaleString()}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      {timeline.basis === "observed_span" && (
        <p className="corridor-note">Time axis spans the observed traces because the window could not be parsed.</p>
      )}
    </section>
  );
}
