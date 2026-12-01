import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from tracer_api.health_snapshot import load_health_snapshot
from tracer_api.main import app


class HealthSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 29, 20, 10, 0, tzinfo=timezone.utc)

    def test_current_snapshot_preserves_reported_status(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "health.json"
            path.write_text(json.dumps({
                "status": "warning",
                "checked_at": "2026-11-29T20:05:00Z",
                "checks": [{"name": "transform", "status": "warning"}],
            }))

            result = load_health_snapshot(path, max_age_seconds=660, now=self.now)

        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["reported_status"], "warning")
        self.assertFalse(result["stale"])
        self.assertEqual(result["age_seconds"], 300.0)
        self.assertEqual(len(result["checks"]), 1)

    def test_stale_snapshot_is_unknown_but_preserves_reported_status(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "health.json"
            path.write_text(json.dumps({
                "status": "ok",
                "checked_at": "2026-11-29T19:00:00Z",
                "checks": [{"name": "worker_timer", "status": "ok"}],
            }))

            result = load_health_snapshot(path, max_age_seconds=660, now=self.now)

        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["reported_status"], "ok")
        self.assertTrue(result["stale"])

    def test_missing_snapshot_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = load_health_snapshot(
                Path(tmpdir) / "missing.json",
                max_age_seconds=660,
                now=self.now,
            )

        self.assertEqual(result["status"], "unknown")
        self.assertTrue(result["stale"])
        self.assertEqual(result["checks"], [])

    def test_health_endpoint_reads_configured_snapshot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "health.json"
            path.write_text(json.dumps({
                "status": "critical",
                "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "checks": [{"name": "worker_timer", "status": "critical"}],
            }))

            fake_settings = SimpleNamespace(
                health_snapshot_path=str(path),
                health_snapshot_max_age_seconds=660,
            )
            with patch("tracer_api.main.settings", return_value=fake_settings):
                response = TestClient(app).get("/api/v2/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "critical")
        self.assertFalse(response.json()["stale"])


if __name__ == "__main__":
    unittest.main()
