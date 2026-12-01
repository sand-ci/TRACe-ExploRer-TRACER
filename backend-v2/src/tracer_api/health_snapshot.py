from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


VALID_STATUSES = {"ok", "warning", "critical"}


def _parse_utc(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("health timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _unknown(message: str) -> dict[str, Any]:
    return {
        "status": "unknown",
        "reported_status": None,
        "checked_at": None,
        "age_seconds": None,
        "stale": True,
        "checks": [],
        "message": message,
    }


def load_health_snapshot(
    path: Path,
    *,
    max_age_seconds: float,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _unknown("health snapshot is not available")
    except (OSError, json.JSONDecodeError) as exc:
        return _unknown(f"health snapshot could not be read: {exc}")

    if not isinstance(payload, dict):
        return _unknown("health snapshot payload is not an object")

    checked_at = payload.get("checked_at")
    if not isinstance(checked_at, str) or not checked_at:
        return _unknown("health snapshot is missing checked_at")

    try:
        checked_dt = _parse_utc(checked_at)
    except ValueError as exc:
        return _unknown(f"health snapshot checked_at is invalid: {exc}")

    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    age = max(0.0, (current - checked_dt).total_seconds())
    stale = age > max_age_seconds

    reported = payload.get("status")
    reported_status = str(reported) if reported in VALID_STATUSES else None
    checks = payload.get("checks")
    if not isinstance(checks, list):
        checks = []

    return {
        "status": "unknown" if stale or reported_status is None else reported_status,
        "reported_status": reported_status,
        "checked_at": checked_at,
        "age_seconds": round(age, 3),
        "stale": stale,
        "checks": checks,
        "message": (
            "health snapshot is stale"
            if stale
            else "health snapshot is current"
            if reported_status is not None
            else "health snapshot reported an unknown status"
        ),
    }
