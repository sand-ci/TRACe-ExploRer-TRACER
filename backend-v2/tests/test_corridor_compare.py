import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from fake_es import trace_docs
    from site_fixtures import A1, A2_V6, B1, site_world
except ImportError:  # pragma: no cover
    from tests.fake_es import trace_docs
    from tests.site_fixtures import A1, A2_V6, B1, site_world

from tracer_api import corridor_compare
from tracer_api.config import Settings
from tracer_api.corridor_compare import build_corridor_comparison
from tracer_api.main import app


NOW = datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)
BEFORE = ("2026-12-01T10:00:00Z", "2026-12-01T11:00:00Z")
AFTER = ("2026-12-01T11:00:00Z", "2026-12-01T12:00:00Z")
A2 = "192.0.2.11"

META_A1 = {"src_host": "ps-a1.site-a.example", "src_rcsite": "SITE-A"}
META_A2 = {"src_host": "ps-a2.site-a.example", "src_rcsite": "SITE-A"}
META_B1 = {"dest_host": "ps-b1.site-b.example", "dest_rcsite": "SITE-B"}

P_MAIN = [(1, "10.0.0.1", 64500, 1.0), (2, "10.0.1.1", 64501, 5.0), (3, B1, 64502, 9.0)]
P_ALT_ROUTER = [(1, "10.0.0.1", 64500, 1.0), (2, "10.0.1.2", 64501, 6.0), (3, B1, 64502, 9.5)]
# New network AS64999, reached across a TTL gap (TTL 2 did not reply).
P_NEW_AS = [(1, "10.0.0.1", 64500, 1.0), (3, "10.9.0.1", 64999, 7.0), (4, B1, 64502, 12.0)]
P_OTHER_PAIR = [(1, "10.5.0.1", 3000, 2.0), (2, B1, 64502, 8.0)]


def ts(hour: int, minute: int) -> str:
    return f"2026-12-01T{hour:02d}:{minute:02d}:00.000Z"


def traces(prefix, hour, count, hops, src=A1, meta=None, start_minute=0, reached=True):
    meta = {**(meta or META_A1), **META_B1}
    docs = []
    for i in range(count):
        docs += trace_docs(f"{prefix}-{i}", ts(hour, start_minute + i * 3), src, B1, hops, meta=meta,
                           destination_reached=reached)
    return docs


def as_change_world():
    return (
        traces("before-main", 10, 10, P_MAIN)
        + traces("after-main", 11, 4, P_MAIN)
        + traces("after-new", 11, 6, P_NEW_AS, start_minute=20)
        + traces("after-other", 11, 5, P_OTHER_PAIR, src=A2, meta=META_A2, start_minute=40)
    )


def compare(es, **kwargs):
    params = dict(
        index="obs", src_site="SITE-A", dest_site="SITE-B",
        before_start=BEFORE[0], before_end=BEFORE[1], after_start=AFTER[0], after_end=AFTER[1], now=NOW,
    )
    params.update(kwargs)
    return build_corridor_comparison(es, **params)


def by_id(rows):
    return {row["id"]: row for row in rows}


class StatusRuleTests(unittest.TestCase):
    def test_hysteresis_suppresses_threshold_jitter(self):
        from tracer_api.corridor_compare import status_for

        cases = [
            ((0.055, 0.046), "shared"),   # live CERN->GLOW-style jitter around 5%
            ((0.042, 0.054), "shared"),
            ((0.0, 0.135), "gained"),     # genuinely new router
            ((0.061, 0.0), "lost"),
            ((0.012, 0.09), "shifted"),   # present-ish before: a shift, not a gain
            ((1.0, 0.4), "shifted"),
            ((0.02, 0.03), "minor"),
            ((0.009, 0.05), "gained"),
        ]
        for (before, after), expected in cases:
            with self.subTest(before=before, after=after):
                self.assertEqual(status_for(before, after, 0.05), expected)


class CorridorCompareTests(unittest.TestCase):
    def test_as_path_change_verdict_and_item_statuses(self):
        with site_world(as_change_world()) as es:
            result = compare(es)
        self.assertEqual(result["verdict"]["kind"], "as_path_change")
        asns = by_id(result["asns"])
        self.assertEqual(asns["AS64999"]["status"], "gained")
        self.assertEqual(asns["AS64999"]["after"]["share"], 0.6)
        self.assertEqual(asns["AS64999"]["before"]["share"], 0.0)
        self.assertEqual(asns["AS64501"]["status"], "shifted")
        self.assertEqual(asns["AS64500"]["status"], "shared")
        routers = by_id(result["routers"])
        self.assertEqual(routers["10.9.0.1"]["status"], "gained")
        self.assertEqual(routers["10.0.1.1"]["status"], "shifted")
        self.assertEqual(routers["10.0.1.1"]["before"]["share"], 1.0)
        self.assertEqual(routers["10.0.1.1"]["after"]["share"], 0.4)
        # Gained items come first.
        self.assertEqual(result["asns"][0]["status"], "gained")

    def test_gap_is_reported_separately_and_never_counts_as_link_or_transition(self):
        with site_world(as_change_world()) as es:
            result = compare(es)
        relationships = by_id(result["relationships"])
        gaps = by_id(result["gaps"])
        self.assertNotIn("10.0.0.1->10.9.0.1", relationships)
        self.assertEqual(gaps["10.0.0.1->10.9.0.1"]["status"], "gained")
        self.assertEqual(gaps["10.0.0.1->10.9.0.1"]["adjacency"], "gap")
        transitions = by_id(result["as_transitions"])
        # AS64500 -> AS64999 is only seen across a gap, so it is not an observed transition.
        self.assertNotIn("AS64500->AS64999", transitions)
        self.assertEqual(transitions["AS64999->AS64502"]["status"], "gained")
        self.assertEqual(transitions["AS64500->AS64501"]["status"], "shifted")

    def test_only_common_host_pairs_are_compared_by_default(self):
        with site_world(as_change_world()) as es:
            result = compare(es)
        after = result["periods"]["after"]
        self.assertEqual(after["traces"], 10)
        self.assertEqual(after["traces_measured"], 15)
        self.assertEqual([p["src_ip"] for p in after["excluded_host_pairs"]], [A2])
        self.assertNotIn("AS3000", by_id(result["asns"]))
        codes = [c["code"] for c in result["verdict"]["caveats"]]
        self.assertIn("partial_host_pair_coverage", codes)  # 10 of 15 after-period traces compared

    def test_all_host_pairs_mode_includes_other_pairs_and_flags_mix_change(self):
        with site_world(as_change_world()) as es:
            result = compare(es, common_host_pairs=False)
        self.assertEqual(result["periods"]["after"]["traces"], 15)
        self.assertEqual(by_id(result["asns"])["AS3000"]["status"], "gained")
        self.assertIn("host_pair_mix_changed", [c["code"] for c in result["verdict"]["caveats"]])

    def test_router_only_change_inside_the_same_networks(self):
        docs = traces("before", 10, 10, P_MAIN) + traces("after", 11, 10, P_ALT_ROUTER)
        with site_world(docs) as es:
            result = compare(es)
        self.assertEqual(result["verdict"]["kind"], "router_change")
        self.assertEqual(result["verdict"]["as_level_changes"], 0)
        routers = by_id(result["routers"])
        self.assertEqual(routers["10.0.1.1"]["status"], "lost")
        self.assertEqual(routers["10.0.1.2"]["status"], "gained")
        self.assertEqual(by_id(result["relationships"])["10.0.0.1->10.0.1.2"]["status"], "gained")
        self.assertEqual({r["status"] for r in result["asns"]}, {"shared"})

    def test_stable_and_share_shift_verdicts(self):
        stable = traces("before", 10, 10, P_MAIN) + traces("after", 11, 10, P_MAIN)
        with site_world(stable) as es:
            self.assertEqual(compare(es)["verdict"]["kind"], "stable")
        shift = (
            traces("b-main", 10, 9, P_MAIN) + traces("b-alt", 10, 9, P_ALT_ROUTER, start_minute=30)
            + traces("a-main", 11, 15, P_MAIN) + traces("a-alt", 11, 3, P_ALT_ROUTER, start_minute=50)
        )
        with site_world(shift) as es:
            result = compare(es)
        self.assertEqual(result["verdict"]["kind"], "share_shift")
        self.assertEqual(by_id(result["routers"])["10.0.1.2"]["status"], "shifted")

    def test_evidence_comes_from_the_right_period(self):
        docs = traces("before", 10, 10, P_MAIN) + traces("after", 11, 10, P_ALT_ROUTER)
        with site_world(docs) as es:
            result = compare(es)
        routers = by_id(result["routers"])
        gained = routers["10.0.1.2"]["evidence"]
        lost = routers["10.0.1.1"]["evidence"]
        self.assertTrue(gained and all(e["period"] == "after" and e["trace_id"].startswith("after") for e in gained))
        self.assertTrue(lost and all(e["period"] == "before" and e["trace_id"].startswith("before") for e in lost))
        self.assertLessEqual(len(gained), corridor_compare.EVIDENCE_TRACES)
        self.assertNotIn("evidence", by_id(result["routers"])["10.0.0.1"])  # shared items carry none

    def test_median_source_rtt_per_period(self):
        docs = traces("before", 10, 10, P_MAIN) + traces("after", 11, 10, P_ALT_ROUTER)
        with site_world(docs) as es:
            result = compare(es)
        first = by_id(result["routers"])["10.0.0.1"]
        self.assertEqual(first["before"]["median_source_rtt_ms"], 1.0)
        self.assertEqual(by_id(result["routers"])["10.0.1.2"]["after"]["median_source_rtt_ms"], 6.0)

    def test_sites_resolve_once_over_the_span_of_both_periods(self):
        with site_world(as_change_world()) as es, patch(
            "tracer_api.corridor_compare.resolve_site", wraps=corridor_compare.resolve_site
        ) as spy:
            result = compare(es)
        windows = {(c.kwargs["start"], c.kwargs["end"]) for c in spy.call_args_list}
        self.assertEqual(windows, {(BEFORE[0], AFTER[1])})
        self.assertEqual(result["resolution_window"], {"start": BEFORE[0], "end": AFTER[1]})
        self.assertFalse(result["periods_overlap"])

    def test_empty_and_invalid_inputs(self):
        with site_world(as_change_world()) as es:
            self.assertEqual(compare(es, src_site="NO-SUCH-SITE")["empty_reason"], "source_site_unresolved")
            no_common = compare(es, before_start="2026-12-01T08:00:00Z", before_end="2026-12-01T09:00:00Z")
            self.assertEqual(no_common["empty_reason"], "no_common_host_pairs")
            for bad in (
                {"before_end": BEFORE[0]},
                {"after_start": "yesterday"},
                {"min_share": 0.9},
            ):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    compare(es, **bad)
            overlap = compare(es, before_end="2026-12-01T11:30:00Z")
            self.assertTrue(overlap["periods_overlap"])
            self.assertIn("periods_overlap", [c["code"] for c in overlap["verdict"]["caveats"]])

    def test_ipv6_family_filter(self):
        docs = traces("before", 10, 10, P_MAIN) + traces("after", 11, 10, P_ALT_ROUTER)
        docs += trace_docs("v6", ts(10, 5), A2_V6, "2001:db8:0:0:0:0:0:b1", [(1, "2001:db8::1", 64500, 1.0)],
                           meta={"src_host": "PS-A2.site-a.example", "dest_host": "ps-b1.site-b.example", "dest_rcsite": "SITE-B"})
        with site_world(docs) as es:
            result = compare(es, ipv6=False)
        self.assertEqual(result["periods"]["before"]["traces"], 10)


class CorridorCompareApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(es_url="https://example.invalid:9200", es_index_edges="tracer-edge-observations")

    def get(self, params):
        with site_world(as_change_world()) as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            return self.client.get("/api/v2/corridor/compare", params=params)

    def test_contract(self):
        response = self.get({
            "src_site": "SITE-A", "dest_site": "SITE-B",
            "before_start": BEFORE[0], "before_end": BEFORE[1], "after_start": AFTER[0], "after_end": AFTER[1],
        })
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in ("site_resolution", "periods", "verdict", "asns", "as_transitions", "routers",
                    "relationships", "gaps", "retention", "semantics", "parameters"):
            self.assertIn(key, body)
        self.assertEqual(body["verdict"]["kind"], "as_path_change")
        self.assertEqual(body["parameters"], {"min_share": 0.05, "absent_share": 0.01, "common_host_pairs": True})
        self.assertIn("not link latency", body["semantics"]["rtt"])

    def test_validation_errors(self):
        base = {"src_site": "SITE-A", "dest_site": "SITE-B", "before_start": BEFORE[0], "before_end": BEFORE[1],
                "after_start": AFTER[0], "after_end": AFTER[1]}
        self.assertEqual(self.get({**base, "min_share": 0.9}).status_code, 422)
        self.assertEqual(self.get({**base, "before_end": BEFORE[0]}).status_code, 400)
        self.assertEqual(self.get({k: v for k, v in base.items() if k != "before_start"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
