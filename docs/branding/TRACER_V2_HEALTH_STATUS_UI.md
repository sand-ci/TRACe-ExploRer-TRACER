# TRACER v2 operational health visual language

This document defines the visual treatment for the structured `tracer-health-check` results introduced by PR #85.

It is an **operations/status language**, not a topology-semantic language. The existing topology rules remain unchanged: cyan indicates active path/source emphasis, orange indicates destination emphasis, solid links are observed adjacency, and dashed links are gap relationships.

## Status levels

The health command returns three service states:

| Status | Exit code | Visual treatment | Meaning |
| --- | ---: | --- | --- |
| `ok` | 0 | green/teal + check | healthy / within target |
| `warning` | 1 | amber + triangle | degraded / threshold exceeded |
| `critical` | 2 | red + octagon/exclamation | service-impacting failure |

Always render the status word or a text equivalent. Color must never be the only cue.

## Operational palette

These colors are intentionally separate from topology semantics.

- Healthy: `#3DDC97`
- Warning: `#F6C453`
- Critical: `#FF5C6C`
- Neutral / unknown: `#8EA3BE`
- Panel background: `#081D3F`
- Panel border: `#234A78`

Do not use destination orange (`#FF8A00`) as the warning color. Orange remains reserved for network destinations inside topology views.

## Status iconography

Use both shape and text:

- **OK** — circle with check mark
- **Warning** — triangle with exclamation mark
- **Critical** — octagon or stop-like badge with exclamation mark
- **Unknown / skipped** — neutral circle with dash

For compact indicators, the icon may be followed by the word `Healthy`, `Warning`, or `Critical`.

## Overall status

The overall health state should be the most severe state among individual checks, matching the command behavior.

Recommended header treatment:

```text
System health   ✓ Healthy
Last checked    20:05:00Z
```

If warning or critical, surface the count of affected checks:

```text
System health   ! Warning · 1 check
System health   ! Critical · 2 checks
```

Do not hide healthy checks when an incident exists; keep the full pipeline visible so operators can identify the failure boundary.

## Check ordering

Use the same logical order as the data path:

1. worker timer;
2. worker state / watermark;
3. one-minute transform;
4. API status;
5. representative topology latency.

This lets the status panel read left-to-right or top-to-bottom as:

```text
raw ingest -> worker -> transform -> API -> topology response
```

## Worker lag

Baseline and thresholds:

```text
measured healthy lag        ~123 s
warning                     >= 240 s
critical                    >= 600 s
configured safety delay      120 s
```

Recommended visualization: a horizontal threshold bar with distinct healthy, warning, and critical bands.

Display both:

- current lag;
- configured thresholds.

Do not label the 120-second safety delay as a failure threshold.

## Transform lag

Thresholds:

```text
warning   >= 300 s
critical  >= 900 s
```

Also surface:

- transform state;
- transform health;
- checkpoint;
- index failures;
- search failures.

Any non-started state, non-green health, or non-zero index/search failure count is critical regardless of checkpoint lag.

## API status

The API status check is critical if:

- the status request fails;
- the API status is not `ok`;
- a required index is missing.

Display index availability as a concise list rather than a dense table unless troubleshooting details are expanded.

## Representative topology latency

Thresholds:

```text
healthy   < 1 s
warning   >= 1 s
critical  >= 5 s
```

The health probe uses a representative one-hour, 90%-coverage topology request.

When available, display:

- elapsed seconds;
- actual coverage;
- returned edges;
- returned nodes;
- response resolution.

A single health-probe latency is not a latency distribution. Avoid trend claims without a time series.

## Data-quality signals

Source-record skip counts and skip reasons are observability signals, but PR #85 deliberately does not make skipped records an automatic service failure.

Recommended treatment:

- neutral informational badge by default;
- elevate to warning only when a future operational policy explicitly defines a threshold;
- show the top skip reasons in drill-down details.

Do not visually mark every skipped record as a critical failure.

## Application placement

The main topology workspace may show one compact overall health badge in the application header.

Recommended behavior:

- healthy: quiet indicator;
- warning: visible amber badge;
- critical: persistent red badge;
- selecting the badge opens an operations drawer/panel.

Do not place full health-card detail permanently beside the topology canvas; operational detail should not compete with network analysis.

## Accessibility

- pair status colors with icon shape and text;
- ensure warning and critical badges meet contrast requirements in both themes;
- do not rely on red/green discrimination alone;
- provide textual current value and threshold values;
- ensure expanded health details are keyboard reachable.

## Reference assets

- `health-status-tokens.css` — operational-status semantic tokens
- `tracer-v2-health-status-language.svg` — OK/warning/critical states and threshold references
- `tracer-v2-operations-panel.svg` — example operations drawer based on PR #85 health checks
