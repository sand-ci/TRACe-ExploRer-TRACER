import unittest
from datetime import datetime, timezone

from tracer_topology.health import (
    evaluate_api_status,
    evaluate_topology_latency,
    evaluate_transform_stats,
    evaluate_worker_state,
)


class HealthCheckTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 29, 20, 0, 0, tzinfo=timezone.utc)

    def test_worker_healthy_at_measured_lag(self):
        result = evaluate_worker_state(
            {
                "version": 1,
                "watermark": "2026-11-29T19:57:57Z",
                "in_progress": None,
            },
            now=self.now,
            worker_service_active=False,
            warning_lag_seconds=240,
            critical_lag_seconds=600,
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["watermark_lag_seconds"], 123.0)

    def test_worker_warning_and_critical_thresholds(self):
        warning = evaluate_worker_state(
            {"watermark": "2026-11-29T19:55:00Z", "in_progress": None},
            now=self.now,
            worker_service_active=False,
            warning_lag_seconds=240,
            critical_lag_seconds=600,
        )
        critical = evaluate_worker_state(
            {"watermark": "2026-11-29T19:49:00Z", "in_progress": None},
            now=self.now,
            worker_service_active=False,
            warning_lag_seconds=240,
            critical_lag_seconds=600,
        )
        self.assertEqual(warning["status"], "warning")
        self.assertEqual(critical["status"], "critical")

    def test_in_progress_is_critical_when_worker_is_inactive(self):
        result = evaluate_worker_state(
            {
                "watermark": "2026-11-29T19:57:57Z",
                "in_progress": {
                    "start": "2026-11-29T19:57:57Z",
                    "end": "2026-11-29T19:58:57Z",
                },
            },
            now=self.now,
            worker_service_active=False,
            warning_lag_seconds=240,
            critical_lag_seconds=600,
        )
        self.assertEqual(result["status"], "critical")

    def test_transform_green_and_current_is_healthy(self):
        result = evaluate_transform_stats(
            {
                "state": "started",
                "health": {"status": "green"},
                "stats": {"index_failures": 0, "search_failures": 0},
                "checkpointing": {
                    "last": {
                        "checkpoint": 70,
                        "time_upper_bound_millis": 1795982280000,
                    }
                },
            },
            now=self.now,
            warning_lag_seconds=300,
            critical_lag_seconds=900,
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["checkpoint"], 70)

    def test_transform_bad_state_is_critical(self):
        result = evaluate_transform_stats(
            {
                "state": "stopped",
                "health": {"status": "green"},
                "stats": {},
                "checkpointing": {
                    "last": {
                        "checkpoint": 70,
                        "time_upper_bound_millis": 1795982280000,
                    }
                },
            },
            now=self.now,
            warning_lag_seconds=300,
            critical_lag_seconds=900,
        )
        self.assertEqual(result["status"], "critical")

    def test_transform_failures_are_critical(self):
        result = evaluate_transform_stats(
            {
                "state": "started",
                "health": {"status": "green"},
                "stats": {"index_failures": 1, "search_failures": 0},
                "checkpointing": {
                    "last": {
                        "checkpoint": 70,
                        "time_upper_bound_millis": 1795982280000,
                    }
                },
            },
            now=self.now,
            warning_lag_seconds=300,
            critical_lag_seconds=900,
        )
        self.assertEqual(result["status"], "critical")

    def test_api_missing_index_is_critical(self):
        result = evaluate_api_status({
            "status": "ok",
            "elasticsearch": {"cluster_name": "atlas", "version": "9.4.4"},
            "indices": {
                "raw": {"exists": True},
                "edges": {"exists": True},
                "rollup": {"exists": False},
            },
        })
        self.assertEqual(result["status"], "critical")
        self.assertEqual(result["missing_indices"], ["rollup"])

    def test_topology_latency_thresholds(self):
        self.assertEqual(
            evaluate_topology_latency(
                0.423,
                warning_seconds=1.0,
                critical_seconds=5.0,
            )["status"],
            "ok",
        )
        self.assertEqual(
            evaluate_topology_latency(
                1.5,
                warning_seconds=1.0,
                critical_seconds=5.0,
            )["status"],
            "warning",
        )
        self.assertEqual(
            evaluate_topology_latency(
                5.0,
                warning_seconds=1.0,
                critical_seconds=5.0,
            )["status"],
            "critical",
        )


if __name__ == "__main__":
    unittest.main()
