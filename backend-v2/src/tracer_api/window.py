from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple


OBSERVATION_RETENTION = timedelta(hours=48)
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


def retention_status(start: str, end: str, *, now: Optional[datetime] = None) -> dict:
    """Describe whether a window fits inside the 48h observation retention."""
    now = now or datetime.now(timezone.utc)
    window = resolve_window(start, end, now=now)
    horizon = now - OBSERVATION_RETENTION
    if window is None:
        return {
            "retention_hours": 48,
            "window_parsed": False,
            "exceeds_retention": None,
            "message": "Window could not be parsed; results are limited to the 48h observation retention.",
        }
    exceeds = window[0] < horizon
    return {
        "retention_hours": 48,
        "window_parsed": True,
        "exceeds_retention": exceeds,
        "retention_horizon": horizon.isoformat().replace("+00:00", "Z"),
        "message": (
            "Requested window starts before the 48h observation retention horizon; older evidence is unavailable."
            if exceeds
            else "Requested window is inside the 48h observation retention."
        ),
    }


def isoformat_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
