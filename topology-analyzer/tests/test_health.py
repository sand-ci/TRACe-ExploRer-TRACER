import json
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tracer_topology.health import (
    WORKER_RUNNING_STATES,
    _read_worker_snapshot,
    _systemctl_state,
    evaluate_api_status,
    evaluate_topology_latency,
    evaluate_transform_stats,
    evaluate_worker_state,
    write_health_snapshot,
)


class HealthCheckTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 29, 20, 0, 0, tzinfo=timezone.utc)

    @patch("tracer_topology.health.time.sleep")
    @patch("tracer_topology.health._systemctl_state")
    @patch("tracer_topology.health.load_state")
    def test_worker_snapshot_retries_transition_race(
        self,
        load_state_mock,
        state_mock,
        sleep_mock,
    ):
        load_state_mock.side_effect = [
            {
                "watermark": "2026-11-29T19:57:57Z",
                "in_progress": {
                    "start": "2026-11-29T19:57:57Z",
                    "end": "2026-11-29T19:58:57Z",
                },
            },
            {
                "watermark": "2026-11-29T19:58:57Z",
                "in_progress": None,
            },
        ]
        # The unit exits between the two reads: the stale marker is retried
        # and the next read sees it cleared.
        state_mock.side_effect = ["inactive", "inactive"]

        state, unit_state = _read_worker_snapshot(
            Path("/tmp/tracer-state.json"),
            "tracer-edge-worker.service",
            attempts=3,
            settle_seconds=0.2,
        )

        self.assertEqual(unit_state, "inactive")
        self.assertIsNone(state["in_progress"])
        self.assertEqual(load_state_mock.call_count, 2)
        sleep_mock.assert_called_once_with(0.2)

    @patch("tracer_topology.health.time.sleep")
    @patch("tracer_topology.health._systemctl_state")
    @patch("tracer_topology.health.load_state")
    def test_worker_snapshot_keeps_persistent_stranded_interval_critical(
        self,
        load_state_mock,
        state_mock,
        sleep_mock,
    ):
        stranded = {
            "watermark": "2026-11-29T19:57:57Z",
            "in_progress": {
                "start": "2026-11-29T19:57:57Z",
                "end": "2026-11-29T19:58:57Z",
            },
        }
        load_state_mock.return_value = stranded
        state_mock.return_value = "failed"

        state, unit_state = _read_worker_snapshot(
            Path("/tmp/tracer-state.json"),
            "tracer-edge-worker.service",
            attempts=3,
            settle_seconds=0.2,
        )
        result = evaluate_worker_state(
            state,
            now=self.now,
            worker_service_active=unit_state in WORKER_RUNNING_STATES,
            worker_service_state=unit_state,
            warning_lag_seconds=240,
            critical_lag_seconds=600,
        )

        self.assertEqual(result["status"], "critical")
        self.assertEqual(
            result["message"],
            "worker has an in-progress interval while service is failed",
        )
        self.assertEqual(load_state_mock.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)


    @patch("tracer_topology.health.time.sleep")
    @patch("tracer_topology.health._systemctl_state")
    @patch("tracer_topology.health.load_state")
    def test_oneshot_worker_mid_run_is_not_stranded(
        self,
        load_state_mock,
        state_mock,
        sleep_mock,
    ):
        # A Type=oneshot unit reads "activating" for the whole run.
        load_state_mock.return_value = {
            "watermark": "2026-11-29T19:57:57Z",
            "in_progress": {
                "start": "2026-11-29T19:57:57Z",
                "end": "2026-11-29T19:58:57Z",
            },
        }
        state_mock.return_value = "activating"

        state, unit_state = _read_worker_snapshot(
            Path("/tmp/tracer-state.json"),
            "tracer-edge-worker.service",
        )
        result = evaluate_worker_state(
            state,
            now=self.now,
            worker_service_active=unit_state in WORKER_RUNNING_STATES,
            worker_service_state=unit_state,
            warning_lag_seconds=240,
            critical_lag_seconds=600,
        )

        self.assertEqual(result["status"], "ok")
        self.assertIn("currently processing", result["message"])
        self.assertEqual(result["worker_service_state"], "activating")
        self.assertEqual(load_state_mock.call_count, 1)
        sleep_mock.assert_not_called()

    def test_running_states_cover_oneshot_transitions_only(self):
        for unit_state in ("active", "activating", "deactivating", "reloading"):
            self.assertIn(unit_state, WORKER_RUNNING_STATES)
        for unit_state in ("inactive", "failed", "maintenance", "unknown"):
            self.assertNotIn(unit_state, WORKER_RUNNING_STATES)

    @patch("tracer_topology.health.subprocess.run")
    def test_systemctl_state_reads_state_despite_nonzero_exit(self, run_mock):
        run_mock.return_value.returncode = 3
        run_mock.return_value.stdout = "activating\n"
        self.assertEqual(_systemctl_state("tracer-edge-worker.service"), "activating")
        self.assertEqual(
            run_mock.call_args.args[0],
            ["systemctl", "is-active", "tracer-edge-worker.service"],
        )

        run_mock.return_value.stdout = ""
        self.assertEqual(_systemctl_state("tracer-edge-worker.service"), "unknown")

    def test_health_snapshot_is_written_as_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "health.json"
            payload = {
                "status": "warning",
                "checked_at": "2026-11-29T20:00:00Z",
                "checks": [{"name": "worker_state", "status": "warning"}],
            }

            write_health_snapshot(path, payload)

            self.assertEqual(json.loads(path.read_text()), payload)
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertEqual(list(path.parent.glob(".*.tmp")), [])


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

    def test_transform_indexing_a_checkpoint_is_healthy(self):
        # Seen in production: a snapshot taken while the transform processed
        # a checkpoint was reported critical although it was green and current.
        result = evaluate_transform_stats(
            {
                "state": "indexing",
                "health": {"status": "green"},
                "stats": {"index_failures": 0, "search_failures": 0},
                "checkpointing": {"last": {"checkpoint": 70, "time_upper_bound_millis": 1795982280000}},
            },
            now=self.now,
            warning_lag_seconds=300,
            critical_lag_seconds=900,
        )
        self.assertEqual(result["status"], "ok")

    def test_transform_stuck_indexing_is_caught_by_checkpoint_lag(self):
        result = evaluate_transform_stats(
            {
                "state": "indexing",
                "health": {"status": "green"},
                "stats": {},
                "checkpointing": {"last": {"checkpoint": 70, "time_upper_bound_millis": 1795982280000}},
            },
            now=self.now + timedelta(hours=1),
            warning_lag_seconds=300,
            critical_lag_seconds=900,
        )
        self.assertEqual(result["status"], "critical")

    def test_transform_non_running_states_are_critical(self):
        for state in ("stopping", "aborting", "failed", ""):
            with self.subTest(state=state):
                result = evaluate_transform_stats(
                    {
                        "state": state,
                        "health": {"status": "green"},
                        "stats": {},
                        "checkpointing": {"last": {"checkpoint": 70, "time_upper_bound_millis": 1795982280000}},
                    },
                    now=self.now,
                    warning_lag_seconds=300,
                    critical_lag_seconds=900,
                )
                self.assertEqual(result["status"], "critical")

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

    def test_api_status_without_cluster_info_is_healthy(self):
        # The least-privilege tracer-api role cannot read cluster name/version.
        result = evaluate_api_status({
            "status": "ok",
            "elasticsearch": {"cluster_name": None, "version": None, "cluster_info": "not_permitted"},
            "indices": {
                "raw": {"name": "ps_trace-*", "exists": True},
                "edges": {"name": "tracer-edge-observations", "exists": True},
                "rollup": {"name": "tracer-edges-1m", "exists": True},
            },
        })
        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["cluster_name"])

    def test_api_status_index_that_could_not_be_checked_is_missing(self):
        result = evaluate_api_status({
            "status": "ok",
            "elasticsearch": {"cluster_name": "atlas", "version": "9.4.4", "cluster_info": "ok"},
            "indices": {
                "raw": {"exists": True},
                "edges": {"exists": True},
                "rollup": {"exists": False, "error": "not_permitted"},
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
