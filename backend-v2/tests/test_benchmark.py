import json
import unittest
from unittest.mock import MagicMock, patch

from tracer_api.benchmark import benchmark_topology


class BenchmarkTests(unittest.TestCase):
    def test_benchmark_collects_latency_size_and_topology_summary(self):
        body = {
            "resolution": "rollup_1m",
            "coverage_requested": 90,
            "coverage_actual": 90.125,
            "summary": {
                "total_observations": 1000,
                "returned_observations": 902,
                "total_edges": 500,
                "returned_edges": 120,
                "returned_nodes": 80,
            },
        }
        payload = json.dumps(body).encode("utf-8")
        response = MagicMock()
        response.status = 200
        response.read.return_value = payload
        response.__enter__.return_value = response
        response.__exit__.return_value = False

        with patch("tracer_api.benchmark.urlopen", return_value=response) as urlopen:
            result = benchmark_topology(
                base_url="http://127.0.0.1:8000/",
                windows=["1h"],
                coverage=90,
                end="2026-11-29T16:00:00Z",
                ipv6=True,
            )

        self.assertEqual(result["base_url"], "http://127.0.0.1:8000")
        self.assertEqual(result["coverage"], 90)
        self.assertEqual(result["ipv6"], True)
        self.assertEqual(len(result["results"]), 1)

        row = result["results"][0]
        self.assertEqual(row["window"], "1h")
        self.assertEqual(row["start"], "2026-11-29T16:00:00Z||-1h")
        self.assertEqual(row["end"], "2026-11-29T16:00:00Z")
        self.assertEqual(row["status"], 200)
        self.assertEqual(row["response_bytes"], len(payload))
        self.assertEqual(row["resolution"], "rollup_1m")
        self.assertEqual(row["coverage_actual"], 90.125)
        self.assertEqual(row["total_observations"], 1000)
        self.assertEqual(row["returned_observations"], 902)
        self.assertEqual(row["total_edges"], 500)
        self.assertEqual(row["returned_edges"], 120)
        self.assertEqual(row["returned_nodes"], 80)

        requested_url = urlopen.call_args.args[0]
        self.assertIn("start=2026-11-29T16%3A00%3A00Z%7C%7C-1h", requested_url)
        self.assertIn("end=2026-11-29T16%3A00%3A00Z", requested_url)
        self.assertIn("coverage=90", requested_url)
        self.assertIn("ipv6=true", requested_url)

    def test_benchmark_supports_multiple_windows(self):
        body = {
            "resolution": "rollup_1m",
            "coverage_requested": 95,
            "coverage_actual": 95.0,
            "summary": {
                "total_observations": 10,
                "returned_observations": 10,
                "total_edges": 2,
                "returned_edges": 2,
                "returned_nodes": 3,
            },
        }
        payload = json.dumps(body).encode("utf-8")

        def make_response(*args, **kwargs):
            response = MagicMock()
            response.status = 200
            response.read.return_value = payload
            response.__enter__.return_value = response
            response.__exit__.return_value = False
            return response

        with patch("tracer_api.benchmark.urlopen", side_effect=make_response) as urlopen:
            result = benchmark_topology(
                base_url="http://localhost:8000",
                windows=["1m", "1h", "24h"],
                coverage=95,
            )

        self.assertEqual([row["window"] for row in result["results"]], ["1m", "1h", "24h"])
        self.assertEqual(urlopen.call_count, 3)


    def test_now_end_keeps_now_relative_start(self):
        body = {
            "resolution": "rollup_1m",
            "coverage_requested": 90,
            "coverage_actual": 90.0,
            "summary": {
                "total_observations": 1,
                "returned_observations": 1,
                "total_edges": 1,
                "returned_edges": 1,
                "returned_nodes": 2,
            },
        }
        payload = json.dumps(body).encode("utf-8")
        response = MagicMock()
        response.status = 200
        response.read.return_value = payload
        response.__enter__.return_value = response
        response.__exit__.return_value = False

        with patch("tracer_api.benchmark.urlopen", return_value=response) as urlopen:
            result = benchmark_topology(
                base_url="http://localhost:8000",
                windows=["1h"],
                coverage=90,
                end="now",
            )

        self.assertEqual(result["results"][0]["start"], "now-1h")
        self.assertIn("start=now-1h", urlopen.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
