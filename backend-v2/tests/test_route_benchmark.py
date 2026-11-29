import json
import unittest
from unittest.mock import MagicMock, patch

from tracer_api.route_benchmark import benchmark_routes, main


class RouteBenchmarkTests(unittest.TestCase):
    def test_benchmark_repeats_limits_and_follows_cursor(self):
        first = {
            "summary": {"returned_routes": 2},
            "routes": [
                {"route_id": "a", "observations": 5},
                {"route_id": "b", "observations": 3},
            ],
            "next_cursor": "cursor-2",
            "source": {"name": "edge_observations", "retention": "48h"},
        }
        second = {
            "summary": {"returned_routes": 1},
            "routes": [{"route_id": "c", "observations": 1}],
            "next_cursor": None,
            "source": {"name": "edge_observations", "retention": "48h"},
        }

        responses = []
        for body in [first, second]:
            response = MagicMock()
            response.status = 200
            response.read.return_value = json.dumps(body).encode("utf-8")
            response.__enter__.return_value = response
            response.__exit__.return_value = False
            responses.append(response)

        with patch("tracer_api.route_benchmark.urlopen", side_effect=responses) as urlopen:
            result = benchmark_routes(
                base_url="http://127.0.0.1:8000",
                start="2026-11-29T19:00:00Z",
                end="2026-11-29T20:00:00Z",
                limits=[25],
                repetitions=1,
                pages=2,
                from_ip="192.0.2.1",
                to_ip="192.0.2.2",
                adjacency="observed",
            )

        self.assertEqual(len(result["results"]), 2)
        self.assertEqual(result["results"][0]["page"], 1)
        self.assertEqual(result["results"][1]["page"], 2)
        self.assertEqual(result["results"][0]["returned_routes"], 2)
        self.assertEqual(result["results"][1]["returned_routes"], 1)
        self.assertTrue(result["results"][0]["next_cursor_present"])
        self.assertFalse(result["results"][1]["next_cursor_present"])

        first_url = urlopen.call_args_list[0].args[0]
        second_url = urlopen.call_args_list[1].args[0]
        self.assertIn("from_ip=192.0.2.1", first_url)
        self.assertIn("to_ip=192.0.2.2", first_url)
        self.assertNotIn("cursor=", first_url)
        self.assertIn("cursor=cursor-2", second_url)

        summary = result["summary"][0]
        self.assertEqual(summary["limit"], 25)
        self.assertEqual(summary["page"], 1)
        self.assertTrue(summary["next_cursor_seen"])

    def test_benchmark_requires_bounded_selector(self):
        with self.assertRaisesRegex(ValueError, "bounded selector"):
            benchmark_routes(
                base_url="http://127.0.0.1:8000",
                start="now-1h",
                end="now",
                limits=[25],
                repetitions=1,
                pages=1,
            )

    def test_benchmark_requires_paired_relationship(self):
        with self.assertRaisesRegex(ValueError, "supplied together"):
            benchmark_routes(
                base_url="http://127.0.0.1:8000",
                start="now-1h",
                end="now",
                limits=[25],
                repetitions=1,
                pages=1,
                from_ip="192.0.2.1",
            )

    def test_benchmark_rejects_out_of_range_limit(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 100"):
            benchmark_routes(
                base_url="http://127.0.0.1:8000",
                start="now-1h",
                end="now",
                limits=[101],
                repetitions=1,
                pages=1,
                route_id="route-a",
            )

    def test_main_writes_json_output(self):
        stable = {
            "base_url": "http://127.0.0.1:8000",
            "window": {
                "start": "2026-11-29T19:00:00Z",
                "end": "2026-11-29T20:00:00Z",
            },
            "filters": {"route_id": "route-a"},
            "limits": [25],
            "repetitions": 1,
            "pages": 1,
            "results": [],
            "summary": [],
        }

        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "routes.json"
            with patch("tracer_api.route_benchmark.benchmark_routes", return_value=stable):
                exit_code = main(
                    [
                        "--start",
                        "2026-11-29T19:00:00Z",
                        "--end",
                        "2026-11-29T20:00:00Z",
                        "--route-id",
                        "route-a",
                        "--limits",
                        "25",
                        "--repetitions",
                        "1",
                        "--pages",
                        "1",
                        "--output",
                        str(output),
                    ]
                )

            self.assertEqual(exit_code, 0)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["filters"]["route_id"], "route-a")


if __name__ == "__main__":
    unittest.main()
