import unittest
from datetime import datetime, timezone

try:
    from site_fixtures import site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import site_world

from tracer_api.corridor_summary import build_corridor_summary
from tracer_api.corridor_validation import _is_fixed_window, summary_checks


class CorridorValidationTests(unittest.TestCase):
    def build(self):
        with site_world() as es:
            return build_corridor_summary(
                es,
                index="obs",
                start="2026-12-01T10:00:00Z",
                end="2026-12-01T11:00:00Z",
                src_site="SITE-A",
                dest_site="SITE-B",
                ipv6=False,
                now=datetime(2026, 12, 1, 12, tzinfo=timezone.utc),
            )

    def test_valid_summary_passes_every_check(self):
        checks = summary_checks(self.build(), fixed_window=True)
        failed = [c for c in checks if not c["passed"]]
        self.assertEqual(failed, [])

    def test_violations_are_detected(self):
        summary = self.build()
        summary["routes"][0], summary["routes"][1] = summary["routes"][1], summary["routes"][0]
        gap_route = next(r for r in summary["routes"] if r["path"]["gap_relationships"])
        gap_route["path"]["relationships"][1]["adjacency"] = "observed"
        gap_route["path"]["relationships"].append({"from_ip": "x", "to_ip": gap_route["dest"], "ttl_delta": 1,
                                                   "adjacency": "observed", "missing_hops": 0})
        failed = {c["name"] for c in summary_checks(summary, fixed_window=True) if not c["passed"]}
        self.assertIn("route_ranking_monotonic", failed)
        self.assertIn("route_path_relationship_semantics", failed)
        self.assertIn("no_synthetic_destination_edges", failed)

    def test_fixed_window_detection(self):
        self.assertTrue(_is_fixed_window("2026-12-01T10:00:00Z", "2026-12-01T11:00:00Z"))
        self.assertFalse(_is_fixed_window("now-1h", "now"))


if __name__ == "__main__":
    unittest.main()


class CompareValidationTests(unittest.TestCase):
    def build(self):
        try:
            from test_corridor_compare import as_change_world, compare
        except ImportError:  # pragma: no cover
            from tests.test_corridor_compare import as_change_world, compare
        with site_world(as_change_world()) as es:
            return compare(es)

    def test_real_comparison_passes_every_check(self):
        from tracer_api.corridor_validation import compare_checks

        failed = [c for c in compare_checks(self.build()) if not c["passed"]]
        self.assertEqual(failed, [])

    def test_tampered_comparison_is_caught(self):
        from tracer_api.corridor_validation import compare_checks

        result = self.build()
        result["routers"][0]["status"] = "shared"
        result["relationships"].append(dict(result["gaps"][0]))
        result["verdict"]["kind"] = "stable"
        gained = next(r for r in result["asns"] if r.get("evidence"))
        gained["evidence"][0]["period"] = "before"
        failed = {c["name"] for c in compare_checks(result) if not c["passed"]}
        self.assertTrue({"compare_status_rule", "compare_gaps_separate", "compare_verdict_rule",
                         "compare_evidence_period"} <= failed)
