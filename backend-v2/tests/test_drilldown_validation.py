import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tracer_api.drilldown_validation import (
    _relationship_checks,
    _select_edge,
    main,
    validate_live_drilldown,
)


class DrilldownValidationTests(unittest.TestCase):
    def test_select_edge_uses_observation_rank(self):
        topology = {
            "edges": [
                {"source": "a", "target": "b", "observations": 10},
                {"source": "c", "target": "d", "observations": 30},
                {"source": "e", "target": "f", "observations": 20},
            ]
        }
        self.assertEqual(_select_edge(topology, 1)["source"], "c")
        self.assertEqual(_select_edge(topology, 2)["source"], "e")

    def test_relationship_checks_accept_valid_incomplete_trace(self):
        detail = {
            "dest": "192.0.2.99",
            "destination_reached": False,
            "hops": [
                {"ttl": 1, "ip": "192.0.2.1", "rtt_ms": 1.2},
                {"ttl": 4, "ip": "192.0.2.4", "rtt_ms": 8.5},
            ],
            "relationships": [
                {
                    "from_ip": "192.0.2.10",
                    "to_ip": "192.0.2.1",
                    "ttl_delta": 1,
                    "adjacency": "observed",
                    "missing_hops": 0,
                },
                {
                    "from_ip": "192.0.2.1",
                    "to_ip": "192.0.2.4",
                    "ttl_delta": 3,
                    "adjacency": "gap",
                    "missing_hops": 2,
                },
            ],
        }
        checks = _relationship_checks(detail)
        self.assertTrue(all(check["passed"] for check in checks))

    def test_relationship_checks_reject_synthetic_destination(self):
        detail = {
            "dest": "192.0.2.99",
            "destination_reached": False,
            "hops": [{"ttl": 1, "ip": "192.0.2.1", "rtt_ms": 1.2}],
            "relationships": [
                {
                    "from_ip": "192.0.2.10",
                    "to_ip": "192.0.2.99",
                    "ttl_delta": 1,
                    "adjacency": "observed",
                    "missing_hops": 0,
                }
            ],
        }
        checks = _relationship_checks(detail)
        result = {check["name"]: check["passed"] for check in checks}
        self.assertFalse(result["incomplete_trace_destination"])

    def test_live_validation_follows_topology_route_trace_detail_chain(self):
        responses = [
            (
                {
                    "resolution": "rollup_1m",
                    "coverage_actual": 90.01,
                    "summary": {"returned_edges": 2},
                    "edges": [
                        {
                            "source": "192.0.2.1",
                            "target": "192.0.2.2",
                            "observations": 500,
                        }
                    ],
                },
                {"status": 200, "elapsed_seconds": 0.1, "response_bytes": 100},
            ),
            (
                {
                    "summary": {"returned_routes": 1},
                    "routes": [
                        {
                            "route_id": "route-a",
                            "observations": 100,
                            "representative_trace_id": "trace-1",
                        }
                    ],
                    "next_cursor": "route-next",
                },
                {"status": 200, "elapsed_seconds": 0.05, "response_bytes": 50},
            ),
            (
                {
                    "summary": {"returned_traces": 1},
                    "traces": [
                        {
                            "trace_id": "trace-1",
                            "timestamp": "2026-11-29T20:00:00Z",
                            "route_id": "route-a",
                        }
                    ],
                    "next_cursor": "trace-next",
                },
                {"status": 200, "elapsed_seconds": 0.04, "response_bytes": 40},
            ),
            (
                {
                    "trace_id": "trace-1",
                    "route_id": "route-a",
                    "src": "192.0.2.10",
                    "dest": "192.0.2.99",
                    "ipv6": False,
                    "destination_reached": False,
                    "source": {"name": "raw_ps_trace", "authoritative": True},
                    "hops": [
                        {"ttl": 1, "ip": "192.0.2.1", "rtt_ms": 1.0},
                        {"ttl": 3, "ip": "192.0.2.3", "rtt_ms": 3.0},
                    ],
                    "relationships": [
                        {
                            "from_ip": "192.0.2.10",
                            "to_ip": "192.0.2.1",
                            "ttl_delta": 1,
                            "adjacency": "observed",
                            "missing_hops": 0,
                        },
                        {
                            "from_ip": "192.0.2.1",
                            "to_ip": "192.0.2.3",
                            "ttl_delta": 2,
                            "adjacency": "gap",
                            "missing_hops": 1,
                        },
                    ],
                },
                {"status": 200, "elapsed_seconds": 0.03, "response_bytes": 300},
            ),
        ]

        with patch(
            "tracer_api.drilldown_validation._get_json",
            side_effect=responses,
        ):
            result = validate_live_drilldown(
                base_url="http://127.0.0.1:8000",
                start="2026-11-29T19:00:00Z",
                end="2026-11-29T20:00:00Z",
            )

        self.assertTrue(result["passed"])
        self.assertEqual(result["topology"]["selected_edge"]["observations"], 500)
        self.assertEqual(result["route"]["selected"]["route_id"], "route-a")
        self.assertEqual(result["trace"]["selected"]["trace_id"], "trace-1")
        self.assertEqual(result["detail"]["gap_relationships"], 1)
        self.assertTrue(result["route"]["next_cursor_present"])
        self.assertTrue(result["trace"]["next_cursor_present"])

    def test_main_writes_evidence_and_returns_two_on_failed_checks(self):
        failed = {
            "passed": False,
            "checks": [{"name": "trace_id_consistency", "passed": False}],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "evidence.json"
            with patch(
                "tracer_api.drilldown_validation.validate_live_drilldown",
                return_value=failed,
            ):
                exit_code = main(
                    [
                        "--start",
                        "2026-11-29T19:00:00Z",
                        "--end",
                        "2026-11-29T20:00:00Z",
                        "--output",
                        str(output),
                    ]
                )

            self.assertEqual(exit_code, 2)
            self.assertFalse(json.loads(output.read_text(encoding="utf-8"))["passed"])


if __name__ == "__main__":
    unittest.main()
