import json
import unittest
from unittest.mock import MagicMock, patch

from tracer_api.benchmark import benchmark_matrix, benchmark_topology, main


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

    def test_benchmark_repetitions_summarize_stable_topology(self):
        body = {
            "resolution": "rollup_1m",
            "coverage_requested": 90,
            "coverage_actual": 90.001,
            "summary": {
                "total_observations": 1000,
                "returned_observations": 900,
                "total_edges": 500,
                "returned_edges": 120,
                "returned_nodes": 80,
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

        with patch("tracer_api.benchmark.urlopen", side_effect=make_response):
            result = benchmark_topology(
                base_url="http://localhost:8000",
                windows=["24h"],
                coverage=90,
                end="2026-11-29T20:00:00Z",
                repetitions=3,
            )

        self.assertEqual(len(result["results"]), 3)
        self.assertEqual(result["repetitions"], 3)
        summary = result["summary"][0]
        self.assertTrue(summary["stable_topology"])
        self.assertEqual(summary["distinct_topology_shapes"], 1)
        self.assertEqual(summary["returned_edges"], 120)
        self.assertEqual(summary["returned_nodes"], 80)
        self.assertEqual(summary["coverage_actual"], 90.001)

    def test_benchmark_matrix_runs_all_coverages(self):
        body = {
            "resolution": "rollup_1m",
            "coverage_requested": 90,
            "coverage_actual": 90.0,
            "summary": {
                "total_observations": 10,
                "returned_observations": 9,
                "total_edges": 4,
                "returned_edges": 3,
                "returned_nodes": 4,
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
            result = benchmark_matrix(
                base_url="http://localhost:8000",
                windows=["24h"],
                coverages=[90, 95, 99, 100],
                repetitions=2,
            )

        self.assertEqual(result["coverages"], [90, 95, 99, 100])
        self.assertEqual(len(result["results"]), 8)
        self.assertEqual(len(result["summary"]), 4)
        self.assertEqual(urlopen.call_count, 8)

    def test_unstable_repeated_topology_is_reported(self):
        bodies = [
            {
                "resolution": "rollup_1m",
                "coverage_requested": 90,
                "coverage_actual": 90.0,
                "summary": {
                    "total_observations": 10,
                    "returned_observations": 9,
                    "total_edges": 4,
                    "returned_edges": 3,
                    "returned_nodes": 4,
                },
            },
            {
                "resolution": "rollup_1m",
                "coverage_requested": 90,
                "coverage_actual": 90.1,
                "summary": {
                    "total_observations": 11,
                    "returned_observations": 10,
                    "total_edges": 5,
                    "returned_edges": 4,
                    "returned_nodes": 5,
                },
            },
        ]

        responses = []
        for body in bodies:
            response = MagicMock()
            response.status = 200
            response.read.return_value = json.dumps(body).encode("utf-8")
            response.__enter__.return_value = response
            response.__exit__.return_value = False
            responses.append(response)

        with patch("tracer_api.benchmark.urlopen", side_effect=responses):
            result = benchmark_topology(
                base_url="http://localhost:8000",
                windows=["24h"],
                coverage=90,
                repetitions=2,
            )

        summary = result["summary"][0]
        self.assertFalse(summary["stable_topology"])
        self.assertEqual(summary["distinct_topology_shapes"], 2)
        self.assertIsNone(summary["returned_edges"])

    def test_main_can_write_json_and_fail_on_unstable(self):
        stable = {
            "base_url": "http://localhost:8000",
            "end": "2026-11-29T20:00:00Z",
            "coverages": [90],
            "repetitions": 2,
            "ipv6": None,
            "results": [],
            "summary": [{"stable_topology": True}],
        }

        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "benchmark.json"
            with patch("tracer_api.benchmark.benchmark_matrix", return_value=stable):
                exit_code = main(
                    [
                        "--base-url",
                        "http://localhost:8000",
                        "--windows",
                        "24h",
                        "--end",
                        "2026-11-29T20:00:00Z",
                        "--coverages",
                        "90",
                        "--repetitions",
                        "2",
                        "--output",
                        str(output),
                        "--fail-on-unstable",
                    ]
                )

            self.assertEqual(exit_code, 0)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(written["coverages"], [90])

        unstable = dict(stable)
        unstable["summary"] = [{"stable_topology": False}]
        with patch("tracer_api.benchmark.benchmark_matrix", return_value=unstable):
            exit_code = main(
                [
                    "--windows",
                    "24h",
                    "--coverages",
                    "90",
                    "--repetitions",
                    "2",
                    "--fail-on-unstable",
                ]
            )
        self.assertEqual(exit_code, 2)


if __name__ == "__main__":
    unittest.main()
