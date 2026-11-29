from __future__ import annotations

import unittest
from unittest.mock import patch

from tracer_api.asn_validation import _asn_number, validate_live_asn_drilldown


class AsnValidationTests(unittest.TestCase):
    def test_asn_number_parses_labels(self):
        self.assertEqual(_asn_number("AS64500"), 64500)

    def test_asn_number_rejects_invalid_labels(self):
        with self.assertRaises(ValueError):
            _asn_number("64500")
        with self.assertRaises(ValueError):
            _asn_number("AS0")

    @patch("tracer_api.asn_validation._get_json")
    def test_live_validation_checks_compact_asn_drilldown(self, get_json):
        router = {
            "resolution": "rollup_1m",
            "coverage_actual": 90.0,
            "summary": {
                "returned_nodes": 1200,
                "returned_edges": 2500,
            },
        }
        asn = {
            "resolution": "asn_observations",
            "coverage_actual": 90.5,
            "summary": {
                "returned_nodes": 40,
                "returned_edges": 75,
            },
            "edges": [
                {
                    "source": "AS64500",
                    "target": "AS64501",
                    "observations": 500,
                    "adjacency": "observed",
                }
            ],
        }
        routes = {
            "filters": {
                "from_asn": 64500,
                "to_asn": 64501,
                "adjacency": "observed",
            },
            "summary": {"returned_routes": 1},
            "routes": [
                {
                    "route_id": "route-a",
                    "observations": 5,
                    "src": "192.0.2.1",
                    "dest": "192.0.2.99",
                }
            ],
            "next_cursor": None,
        }
        traces = {
            "summary": {"returned_traces": 1},
            "traces": [
                {
                    "trace_id": "trace-a",
                    "timestamp": "2026-11-29T22:00:00Z",
                    "route_id": "route-a",
                }
            ],
            "next_cursor": None,
        }
        detail = {
            "trace_id": "trace-a",
            "route_id": "route-a",
            "src": "192.0.2.1",
            "dest": "192.0.2.99",
            "ipv6": False,
            "destination_reached": False,
            "source": {
                "name": "raw_ps_trace",
                "index_pattern": "ps_trace-*",
                "authoritative": True,
            },
            "hops": [
                {"ttl": 1, "ip": "192.0.2.2", "rtt_ms": 1.2},
            ],
            "relationships": [
                {
                    "from_ip": "192.0.2.1",
                    "to_ip": "192.0.2.2",
                    "from_ttl": 0,
                    "to_ttl": 1,
                    "ttl_delta": 1,
                    "adjacency": "observed",
                    "missing_hops": 0,
                }
            ],
        }

        get_json.side_effect = [
            (router, {"status": 200}),
            (asn, {"status": 200}),
            (routes, {"status": 200}),
            (traces, {"status": 200}),
            (detail, {"status": 200}),
        ]

        result = validate_live_asn_drilldown(
            base_url="http://127.0.0.1:8000",
            start="now-1h",
            end="now",
        )

        self.assertTrue(result["passed"])
        self.assertEqual(
            result["asn_topology"]["reduction"]["nodes_reduction_percent"],
            96.67,
        )
        self.assertEqual(
            result["asn_topology"]["selected_edge"]["from_asn"],
            64500,
        )


if __name__ == "__main__":
    unittest.main()
