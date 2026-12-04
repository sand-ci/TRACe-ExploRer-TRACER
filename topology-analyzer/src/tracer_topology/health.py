from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

from .client import ElasticsearchConfig, build_client
from .edge_worker import DEFAULT_STATE_FILE, load_state


DEFAULT_TRANSFORM_ID = "tracer-edges-1m"
DEFAULT_WORKER_TIMER = "tracer-edge-worker.timer"
DEFAULT_WORKER_SERVICE = "tracer-edge-worker.service"
DEFAULT_WORKER_WARNING_LAG_SECONDS = 240
DEFAULT_WORKER_CRITICAL_LAG_SECONDS = 600
DEFAULT_TRANSFORM_WARNING_LAG_SECONDS = 300
DEFAULT_TRANSFORM_CRITICAL_LAG_SECONDS = 900
DEFAULT_TOPOLOGY_WARNING_SECONDS = 1.0
DEFAULT_TOPOLOGY_CRITICAL_SECONDS = 5.0

LEVELS = {"ok": 0, "warning": 1, "critical": 2}

# The edge worker is a Type=oneshot unit, so while an interval is being
# processed systemd reports it as "activating", not "active". Every state in
# which the unit's process may still be running counts as running.
WORKER_RUNNING_STATES = frozenset({
    "active",
    "activating",
    "deactivating",
    "reloading",
    "refreshing",
})


def write_health_snapshot(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o640)
    os.replace(temporary, path)


def _parse_utc(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _level_for_lag(lag: float, warning: float, critical: float) -> str:
    if lag >= critical:
        return "critical"
    if lag >= warning:
        return "warning"
    return "ok"


def _max_level(*levels: str) -> str:
    return max(levels, key=lambda value: LEVELS[value])


def evaluate_worker_state(
    state: dict[str, Any],
    *,
    now: datetime,
    worker_service_active: bool,
    warning_lag_seconds: float,
    critical_lag_seconds: float,
    worker_service_state: str | None = None,
) -> dict[str, Any]:
    watermark = state.get("watermark")
    if not watermark:
        return {
            "name": "worker_state",
            "status": "critical",
            "message": "worker watermark is missing",
            "in_progress": state.get("in_progress"),
        }

    watermark_dt = _parse_utc(str(watermark))
    lag = max(0.0, (now.astimezone(timezone.utc) - watermark_dt).total_seconds())
    level = _level_for_lag(lag, warning_lag_seconds, critical_lag_seconds)

    in_progress = state.get("in_progress")
    message = "worker watermark is current"
    if level == "warning":
        message = "worker watermark lag exceeds warning threshold"
    elif level == "critical":
        message = "worker watermark lag exceeds critical threshold"

    if in_progress and not worker_service_active:
        level = "critical"
        message = (
            "worker has an in-progress interval while service is "
            f"{worker_service_state or 'inactive'}"
        )
    elif in_progress and worker_service_active:
        message += "; worker service is currently processing an interval"

    return {
        "name": "worker_state",
        "status": level,
        "message": message,
        "watermark": str(watermark),
        "watermark_lag_seconds": round(lag, 3),
        "warning_lag_seconds": warning_lag_seconds,
        "critical_lag_seconds": critical_lag_seconds,
        "in_progress": in_progress,
        "worker_service_active": worker_service_active,
        "worker_service_state": worker_service_state,
    }


# A continuous transform reports "indexing" while it processes a checkpoint and
# "started" between checkpoints; both are healthy. A stuck "indexing" transform
# is still caught by the checkpoint-lag thresholds below. Every other state
# (stopped, stopping, aborting, failed) is critical.
RUNNING_TRANSFORM_STATES = frozenset({"started", "indexing"})


def evaluate_transform_stats(
    stats: dict[str, Any],
    *,
    now: datetime,
    warning_lag_seconds: float,
    critical_lag_seconds: float,
) -> dict[str, Any]:
    state = str(stats.get("state") or "")
    health = stats.get("health") or {}
    health_status = str(health.get("status") or "")
    counters = stats.get("stats") or {}
    checkpointing = stats.get("checkpointing") or {}
    last = checkpointing.get("last") or {}
    upper_bound_ms = last.get("time_upper_bound_millis")

    level = "ok"
    messages = []

    if state not in RUNNING_TRANSFORM_STATES:
        level = "critical"
        messages.append(f"transform state is {state or 'unknown'}")
    if health_status != "green":
        level = "critical"
        messages.append(f"transform health is {health_status or 'unknown'}")

    transform_lag = None
    if upper_bound_ms is not None:
        upper_bound = datetime.fromtimestamp(float(upper_bound_ms) / 1000.0, tz=timezone.utc)
        transform_lag = max(0.0, (now.astimezone(timezone.utc) - upper_bound).total_seconds())
        lag_level = _level_for_lag(
            transform_lag,
            warning_lag_seconds,
            critical_lag_seconds,
        )
        level = _max_level(level, lag_level)
        if lag_level == "warning":
            messages.append("transform checkpoint lag exceeds warning threshold")
        elif lag_level == "critical":
            messages.append("transform checkpoint lag exceeds critical threshold")
    else:
        level = "critical"
        messages.append("transform checkpoint time upper bound is missing")

    index_failures = int(counters.get("index_failures") or 0)
    search_failures = int(counters.get("search_failures") or 0)
    if index_failures:
        level = "critical"
        messages.append(f"transform has {index_failures} index failures")
    if search_failures:
        level = "critical"
        messages.append(f"transform has {search_failures} search failures")

    if not messages:
        messages.append("transform is started, green, and current")

    return {
        "name": "transform",
        "status": level,
        "message": "; ".join(messages),
        "state": state,
        "health": health_status,
        "checkpoint": last.get("checkpoint"),
        "checkpoint_lag_seconds": round(transform_lag, 3) if transform_lag is not None else None,
        "warning_lag_seconds": warning_lag_seconds,
        "critical_lag_seconds": critical_lag_seconds,
        "index_failures": index_failures,
        "search_failures": search_failures,
    }


def evaluate_api_status(payload: dict[str, Any]) -> dict[str, Any]:
    missing = []
    indices = payload.get("indices") or {}
    for name, detail in indices.items():
        if not bool((detail or {}).get("exists")):
            missing.append(name)

    level = "ok"
    message = "API status is healthy"
    if payload.get("status") != "ok":
        level = "critical"
        message = "API status is not ok"
    if missing:
        level = "critical"
        message = "API reports required indices missing"

    return {
        "name": "api_status",
        "status": level,
        "message": message,
        "missing_indices": missing,
        "cluster_name": (payload.get("elasticsearch") or {}).get("cluster_name"),
        "elasticsearch_version": (payload.get("elasticsearch") or {}).get("version"),
    }


def evaluate_topology_latency(
    elapsed_seconds: float,
    *,
    warning_seconds: float,
    critical_seconds: float,
) -> dict[str, Any]:
    level = _level_for_lag(elapsed_seconds, warning_seconds, critical_seconds)
    messages = {
        "ok": "topology request latency is within target",
        "warning": "topology request latency exceeds warning threshold",
        "critical": "topology request latency exceeds critical threshold",
    }
    return {
        "name": "topology_latency",
        "status": level,
        "message": messages[level],
        "elapsed_seconds": round(elapsed_seconds, 3),
        "warning_seconds": warning_seconds,
        "critical_seconds": critical_seconds,
    }


def _systemctl_active(unit: str) -> bool:
    result = subprocess.run(
        ["systemctl", "is-active", "--quiet", unit],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _systemctl_state(unit: str) -> str:
    """Return the unit's ActiveState as printed by ``systemctl is-active``.

    ``is-active`` exits nonzero for every state except "active" but still
    prints the state, so the exit code is deliberately ignored.
    """
    result = subprocess.run(
        ["systemctl", "is-active", unit],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() or "unknown"


def _read_worker_snapshot(
    state_path: Path,
    worker_service: str,
    *,
    attempts: int = 3,
    settle_seconds: float = 0.2,
) -> tuple[dict[str, Any], str]:
    """Read worker state and the worker unit's ActiveState with a race-retry window.

    The worker writes an in-progress marker before bulk indexing and clears it
    after a successful interval. An in-progress marker is only suspicious when
    the oneshot unit is not running (see ``WORKER_RUNNING_STATES``); retrying
    covers the instant between the marker being cleared and the unit exiting.
    """
    if attempts <= 0:
        raise ValueError("attempts must be > 0")

    state: dict[str, Any] = {}
    unit_state = "unknown"
    for attempt in range(attempts):
        state = load_state(state_path)
        unit_state = _systemctl_state(worker_service)

        if not state.get("in_progress") or unit_state in WORKER_RUNNING_STATES:
            return state, unit_state

        if attempt + 1 < attempts:
            time.sleep(settle_seconds)

    return state, unit_state


def _fetch_json(url: str, timeout: float) -> tuple[dict[str, Any], float]:
    started = time.monotonic()
    with urlopen(url, timeout=timeout) as response:
        payload = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} from {url}")
    return payload, time.monotonic() - started


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracer-health-check",
        description="Check TRACER v2 worker, transform, and optional API production health.",
    )
    parser.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    parser.add_argument("--worker-timer", default=DEFAULT_WORKER_TIMER)
    parser.add_argument("--worker-service", default=DEFAULT_WORKER_SERVICE)
    parser.add_argument("--transform-id", default=DEFAULT_TRANSFORM_ID)
    parser.add_argument(
        "--worker-warning-lag-seconds",
        type=float,
        default=DEFAULT_WORKER_WARNING_LAG_SECONDS,
    )
    parser.add_argument(
        "--worker-critical-lag-seconds",
        type=float,
        default=DEFAULT_WORKER_CRITICAL_LAG_SECONDS,
    )
    parser.add_argument(
        "--transform-warning-lag-seconds",
        type=float,
        default=DEFAULT_TRANSFORM_WARNING_LAG_SECONDS,
    )
    parser.add_argument(
        "--transform-critical-lag-seconds",
        type=float,
        default=DEFAULT_TRANSFORM_CRITICAL_LAG_SECONDS,
    )
    parser.add_argument(
        "--api-url",
        default=os.getenv("TRACER_API_URL"),
        help="FastAPI base URL. If omitted, API checks are skipped.",
    )
    parser.add_argument("--api-timeout", type=float, default=10.0)
    parser.add_argument(
        "--skip-topology",
        action="store_true",
        help="When API checks are enabled, skip the representative 1-hour topology request.",
    )
    parser.add_argument(
        "--topology-warning-seconds",
        type=float,
        default=DEFAULT_TOPOLOGY_WARNING_SECONDS,
    )
    parser.add_argument(
        "--topology-critical-seconds",
        type=float,
        default=DEFAULT_TOPOLOGY_CRITICAL_SECONDS,
    )
    parser.add_argument(
        "--output",
        help="Optional path for an atomically replaced JSON health snapshot.",
    )
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    now = datetime.now(timezone.utc)
    checks: list[dict[str, Any]] = []

    timer_active = _systemctl_active(args.worker_timer)
    checks.append({
        "name": "worker_timer",
        "status": "ok" if timer_active else "critical",
        "message": "worker timer is active" if timer_active else "worker timer is not active",
        "unit": args.worker_timer,
    })

    try:
        state, worker_unit_state = _read_worker_snapshot(
            Path(args.state_file),
            args.worker_service,
        )
        checks.append(evaluate_worker_state(
            state,
            now=now,
            worker_service_active=worker_unit_state in WORKER_RUNNING_STATES,
            worker_service_state=worker_unit_state,
            warning_lag_seconds=args.worker_warning_lag_seconds,
            critical_lag_seconds=args.worker_critical_lag_seconds,
        ))
    except Exception as exc:
        checks.append({
            "name": "worker_state",
            "status": "critical",
            "message": f"unable to read worker state: {exc}",
            "state_file": args.state_file,
        })

    try:
        config = ElasticsearchConfig.from_env()
        es = build_client(config)
        response = es.transform.get_transform_stats(transform_id=args.transform_id)
        transforms = response.get("transforms") or []
        if len(transforms) != 1:
            raise RuntimeError(
                f"expected one transform named {args.transform_id}, got {len(transforms)}"
            )
        checks.append(evaluate_transform_stats(
            transforms[0],
            now=now,
            warning_lag_seconds=args.transform_warning_lag_seconds,
            critical_lag_seconds=args.transform_critical_lag_seconds,
        ))
    except Exception as exc:
        checks.append({
            "name": "transform",
            "status": "critical",
            "message": f"unable to read transform health: {exc}",
            "transform_id": args.transform_id,
        })

    if args.api_url:
        base = args.api_url.rstrip("/")
        try:
            payload, elapsed = _fetch_json(f"{base}/api/v2/status", args.api_timeout)
            api_check = evaluate_api_status(payload)
            api_check["elapsed_seconds"] = round(elapsed, 3)
            checks.append(api_check)
        except Exception as exc:
            checks.append({
                "name": "api_status",
                "status": "critical",
                "message": f"API status request failed: {exc}",
                "api_url": base,
            })

        if not args.skip_topology:
            params = urlencode({
                "start": "now-1h",
                "end": "now",
                "coverage": 90,
            })
            try:
                payload, elapsed = _fetch_json(
                    f"{base}/api/v2/topology?{params}",
                    args.api_timeout,
                )
                topology_check = evaluate_topology_latency(
                    elapsed,
                    warning_seconds=args.topology_warning_seconds,
                    critical_seconds=args.topology_critical_seconds,
                )
                summary = payload.get("summary") or {}
                topology_check.update({
                    "coverage_actual": payload.get("coverage_actual"),
                    "returned_edges": summary.get("returned_edges"),
                    "returned_nodes": summary.get("returned_nodes"),
                    "response_resolution": payload.get("resolution"),
                })
                checks.append(topology_check)
            except Exception as exc:
                checks.append({
                    "name": "topology_latency",
                    "status": "critical",
                    "message": f"topology request failed: {exc}",
                    "api_url": base,
                })

    overall = "ok"
    for check in checks:
        overall = _max_level(overall, str(check["status"]))

    payload = {
        "status": overall,
        "checked_at": _format_utc(now),
        "checks": checks,
    }
    print(json.dumps(payload, indent=2))

    if args.output:
        write_health_snapshot(Path(args.output), payload)

    return LEVELS[overall]


if __name__ == "__main__":
    raise SystemExit(main())
