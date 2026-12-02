from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from .ttl_cache import TTLCache


# Used only when the data stream's lifecycle cannot be read: the retention
# TRACER was first deployed with, so a failed lookup never overstates evidence.
DEFAULT_RETENTION_HOURS = 48.0
RETENTION_CACHE = TTLCache(ttl_seconds=600, max_entries=8)
_TIME_VALUE_RE = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|m|h|d)$")
_TIME_VALUE_HOURS = {"ms": 1 / 3_600_000, "s": 1 / 3600, "m": 1 / 60, "h": 1.0, "d": 24.0}
_RELATIVE_RE = re.compile(r"^now(?:-(\d+)([smhd]))?$")
# Elasticsearch/perfSONAR timestamps may carry nanoseconds; datetime supports
# at most microseconds (and Python 3.9 fromisoformat only 3 or 6 digits).
_FRACTION_RE = re.compile(r"\.(\d+)")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def parse_time(value: str, *, now: datetime) -> Optional[datetime]:
    """Parse ``now``, ``now-<n><s|m|h|d>`` or an ISO-8601 timestamp.

    Other Elasticsearch date-math forms (rounding, ``+``, ``y``/``M``/``w``)
    return None; callers must then fall back explicitly rather than guess.
    """
    text = (value or "").strip()
    match = _RELATIVE_RE.match(text)
    if match:
        if match.group(1) is None:
            return now
        return now - timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})
    text = _FRACTION_RE.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def resolve_window(start: str, end: str, *, now: Optional[datetime] = None) -> Optional[Tuple[datetime, datetime]]:
    now = now or datetime.now(timezone.utc)
    start_dt = parse_time(start, now=now)
    end_dt = parse_time(end, now=now)
    if start_dt is None or end_dt is None or end_dt <= start_dt:
        return None
    return start_dt, end_dt


def parse_time_value_hours(value: Any) -> Optional[float]:
    """Hours in an Elasticsearch time value such as ``48h`` or ``10d``."""
    if not isinstance(value, str):
        return None
    match = _TIME_VALUE_RE.match(value.strip())
    if not match:
        return None
    return float(match.group(1)) * _TIME_VALUE_HOURS[match.group(2)]


def retention_label(hours: Optional[float]) -> str:
    if hours is None:
        return "unbounded"
    if hours >= 24 and hours % 24 == 0:
        days = int(hours // 24)
        return f"{days} day" if days == 1 else f"{days} days"
    return f"{hours:g} h"


def retention_value(hours: Optional[float]) -> Optional[str]:
    """Compact machine form for ``source.retention`` (e.g. ``48h``, ``240h``)."""
    return None if hours is None else f"{hours:g}h"


def default_retention() -> Dict[str, Any]:
    return {"retention_hours": DEFAULT_RETENTION_HOURS, "source": "default", "oldest_observation": None}


def _body(response: Any) -> Any:
    """The JSON body of an Elasticsearch client response (ObjectApiResponse or dict)."""
    return getattr(response, "body", response)


def _read_retention(es, index: str) -> Dict[str, Any]:
    response = _body(es.indices.get_data_lifecycle(name=index))
    streams = response.get("data_streams") if isinstance(response, dict) else None
    if not isinstance(streams, list) or not streams or not isinstance(streams[0], dict):
        return default_retention()
    lifecycle = streams[0].get("lifecycle")
    if not isinstance(lifecycle, dict):
        return default_retention()
    raw = lifecycle.get("effective_retention") or lifecycle.get("data_retention")
    hours = parse_time_value_hours(raw)
    if hours is None:
        return default_retention()
    oldest = None
    result = _body(es.search(index=index, size=0, aggs={"oldest": {"min": {"field": "@timestamp"}}}))
    aggregation = (result.get("aggregations") or {}).get("oldest") if isinstance(result, dict) else None
    if isinstance(aggregation, dict) and isinstance(aggregation.get("value_as_string"), str):
        oldest = aggregation["value_as_string"]
    return {"retention_hours": hours, "source": "data_stream_lifecycle", "oldest_observation": oldest}


def observation_retention(es, index: str) -> Dict[str, Any]:
    """Effective retention of the observation stream, read from Elasticsearch.

    The data stream lifecycle is authoritative (TRACER never assumes a longer
    retention than Elasticsearch enforces); the oldest observation shows how
    far back evidence actually reaches while a longer retention fills up.
    Cached for 10 minutes; any lookup failure falls back to the default.
    """

    def compute() -> Dict[str, Any]:
        try:
            return _read_retention(es, index)
        except Exception:  # noqa: BLE001 - retention metadata must never fail a request
            return default_retention()

    value, _ = RETENTION_CACHE.get_or_compute(index, compute)
    return value


def retention_status(
    start: str,
    end: str,
    *,
    now: Optional[datetime] = None,
    retention: Optional[Dict[str, Any]] = None,
) -> dict:
    """Describe whether a window fits inside the observation evidence."""
    now = now or datetime.now(timezone.utc)
    retention = retention or default_retention()
    hours = retention.get("retention_hours")
    label = retention_label(hours)
    base = {
        "retention_hours": hours,
        "retention_label": label,
        "retention_source": retention.get("source", "default"),
    }
    window = resolve_window(start, end, now=now)
    if window is None:
        return {
            **base,
            "window_parsed": False,
            "exceeds_retention": None,
            "message": f"Window could not be parsed; results are limited to the {label} observation retention.",
        }

    horizon = now - timedelta(hours=hours) if hours is not None else None
    oldest = parse_time(retention["oldest_observation"], now=now) if retention.get("oldest_observation") else None
    # While a longer retention fills up, evidence starts at the oldest
    # observation, which is later than the retention horizon.
    filling = oldest is not None and (horizon is None or oldest > horizon)
    evidence_from = oldest if filling else horizon
    exceeds = evidence_from is not None and window[0] < evidence_from
    if exceeds and filling:
        message = (
            f"Requested window starts before the oldest observation ({isoformat_z(oldest)}); the {label} "
            "retention is still filling, so earlier evidence is unavailable."
        )
    elif exceeds:
        message = f"Requested window starts before the {label} observation retention horizon; older evidence is unavailable."
    else:
        message = f"Requested window is inside the {label} observation retention."
    result = {**base, "window_parsed": True, "exceeds_retention": exceeds, "message": message}
    if horizon is not None:
        result["retention_horizon"] = isoformat_z(horizon)
    if evidence_from is not None:
        result["evidence_from"] = isoformat_z(evidence_from)
    return result


def isoformat_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
