from __future__ import annotations

import argparse
import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from .client import ElasticsearchConfig, build_client
from .edge_extractor import write_edge_observations
from .stream import iter_traces


STATE_VERSION = 1
DEFAULT_TARGET = "tracer-edge-observations"
DEFAULT_STATE_FILE = "/var/lib/tracer/tracer-edge-worker.json"
DEFAULT_SAFETY_DELAY_SECONDS = 120
DEFAULT_MAX_WINDOW_SECONDS = 300


def _parse_utc(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _lag_seconds(reference: datetime, watermark: datetime) -> float:
    return round(max(0.0, (reference - watermark).total_seconds()), 3)


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": STATE_VERSION, "watermark": None, "in_progress": None}
    with path.open() as handle:
        state = json.load(handle)
    if state.get("version") != STATE_VERSION:
        raise RuntimeError(f"unsupported state version in {path}")
    state.setdefault("watermark", None)
    state.setdefault("in_progress", None)
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


@contextmanager
def state_lock(path: Path) -> Iterator[None]:
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"another tracer-edge-worker is using {path}") from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def target_write_index(es: Any, target: str) -> str:
    response = es.indices.get_data_stream(name=target)
    streams = response.get("data_streams") or []
    if len(streams) != 1:
        raise RuntimeError(f"expected exactly one data stream named {target}")
    indices = streams[0].get("indices") or []
    if not indices:
        raise RuntimeError(f"data stream {target} has no backing indices")
    return str(indices[-1]["index_name"])


def select_window(
    state: dict[str, Any],
    *,
    now: datetime,
    initial_start: str | None,
    safety_delay_seconds: int,
    max_window_seconds: int,
) -> tuple[datetime, datetime] | None:
    cutoff = now.astimezone(timezone.utc) - timedelta(seconds=safety_delay_seconds)

    in_progress = state.get("in_progress")
    if in_progress:
        return _parse_utc(in_progress["start"]), _parse_utc(in_progress["end"])

    watermark = state.get("watermark")
    if watermark:
        start = _parse_utc(watermark)
    elif initial_start:
        start = _parse_utc(initial_start)
    else:
        raise RuntimeError(
            "state has no watermark; initialize the worker with --initial-start "
            "using a raw ingest_timestamp boundary"
        )

    if start >= cutoff:
        return None

    end = min(start + timedelta(seconds=max_window_seconds), cutoff)
    return start, end


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracer-edge-worker",
        description=(
            "Process one bounded raw-ingest interval into edge observations and "
            "advance a durable watermark only after a successful write."
        ),
    )
    parser.add_argument("--source-index", help="Override TRACER_ES_INDEX")
    parser.add_argument("--target", default=DEFAULT_TARGET)
    parser.add_argument(
        "--state-file",
        default=os.getenv("TRACER_EDGE_STATE_FILE", DEFAULT_STATE_FILE),
    )
    parser.add_argument(
        "--initial-start",
        help=(
            "Required only when the state file has no watermark. This is a "
            "raw ingest_timestamp boundary, not traceroute @timestamp."
        ),
    )
    parser.add_argument(
        "--safety-delay-seconds",
        type=int,
        default=DEFAULT_SAFETY_DELAY_SECONDS,
    )
    parser.add_argument(
        "--max-window-seconds",
        type=int,
        default=DEFAULT_MAX_WINDOW_SECONDS,
    )
    parser.add_argument("--page-size", type=int, default=1000)
    parser.add_argument("--chunk-size", type=int, default=1000)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.safety_delay_seconds < 0:
        raise SystemExit("--safety-delay-seconds must be >= 0")
    if args.max_window_seconds <= 0:
        raise SystemExit("--max-window-seconds must be > 0")

    state_path = Path(args.state_file)
    run_started_at = datetime.now(timezone.utc)
    run_started_monotonic = time.monotonic()

    try:
        with state_lock(state_path):
            state = load_state(state_path)
            window = select_window(
                state,
                now=run_started_at,
                initial_start=args.initial_start,
                safety_delay_seconds=args.safety_delay_seconds,
                max_window_seconds=args.max_window_seconds,
            )
            if window is None:
                completed_at = datetime.now(timezone.utc)
                watermark = state.get("watermark")
                output = {
                    "status": "idle",
                    "watermark": watermark,
                    "state_file": str(state_path),
                    "run_started_at": _format_utc(run_started_at),
                    "completed_at": _format_utc(completed_at),
                    "elapsed_seconds": round(time.monotonic() - run_started_monotonic, 3),
                    "safety_delay_seconds": args.safety_delay_seconds,
                }
                if watermark:
                    output["watermark_lag_seconds"] = _lag_seconds(
                        completed_at,
                        _parse_utc(watermark),
                    )
                print(json.dumps(output, indent=2))
                return 0

            start, end = window

            config = ElasticsearchConfig.from_env(index_override=args.source_index)
            es = build_client(config)
            current_write_index = target_write_index(es, args.target)

            in_progress = state.get("in_progress")
            if in_progress:
                expected_write_index = in_progress["target_write_index"]
                if current_write_index != expected_write_index:
                    raise RuntimeError(
                        "target data stream rolled over during an incomplete interval; "
                        f"refusing automatic replay across backing indices "
                        f"({expected_write_index} -> {current_write_index})"
                    )
            else:
                state["in_progress"] = {
                    "start": _format_utc(start),
                    "end": _format_utc(end),
                    "target_write_index": current_write_index,
                }
                save_state(state_path, state)

            records = iter_traces(
                es,
                index=config.index,
                start=_format_utc(start),
                end=_format_utc(end),
                page_size=args.page_size,
                time_field="ingest_timestamp",
            )
            result = write_edge_observations(
                es,
                records,
                target=args.target,
                chunk_size=args.chunk_size,
            )
            completed_at = datetime.now(timezone.utc)

            output = {
                "status": "ok" if result["errors"] == 0 else "error",
                "source_time_field": "ingest_timestamp",
                "window": {
                    "start": _format_utc(start),
                    "end": _format_utc(end),
                },
                "window_seconds": round((end - start).total_seconds(), 3),
                "target": args.target,
                "target_write_index": current_write_index,
                "run_started_at": _format_utc(run_started_at),
                "completed_at": _format_utc(completed_at),
                "elapsed_seconds": round(time.monotonic() - run_started_monotonic, 3),
                "safety_delay_seconds": args.safety_delay_seconds,
                "watermark_lag_seconds": _lag_seconds(completed_at, end),
                **result,
            }

            if result["errors"]:
                output["watermark_advanced"] = False
                print(json.dumps(output, indent=2))
                return 1

            state["watermark"] = _format_utc(end)
            state["in_progress"] = None
            save_state(state_path, state)

            output["watermark_advanced"] = True
            output["watermark"] = state["watermark"]
            print(json.dumps(output, indent=2))
            return 0
    except Exception as exc:
        completed_at = datetime.now(timezone.utc)
        print(json.dumps({
            "status": "error",
            "state_file": str(state_path),
            "run_started_at": _format_utc(run_started_at),
            "completed_at": _format_utc(completed_at),
            "elapsed_seconds": round(time.monotonic() - run_started_monotonic, 3),
            "error": str(exc),
        }, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
