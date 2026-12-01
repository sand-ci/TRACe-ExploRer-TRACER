import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from site_fixtures import A1, B1, ROUTE_GAP, ROUTE_MAJOR, ROUTE_MINOR, site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import A1, B1, ROUTE_GAP, ROUTE_MAJOR, ROUTE_MINOR, site_world

from tracer_api.config import Settings
from tracer_api.corridor_summary import as_path_from_hops, build_corridor_summary, reconstruct_path
from tracer_api.main import app


NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
WINDOW = {"start": "2026-12-01T10:00:00Z", "end": "2026-12-01T11:00:00Z"}


def summary(es, **kwargs):
    params = {
        "index": "obs",
        "src_site": "SITE-A",
        "dest_site": "SITE-B",
        "ipv6": False,
        "now": NOW,
        **WINDOW,
    }
    params.update(kwargs)
    return build_corridor_summary(es, **params)


class CorridorSummaryTests(unittest.TestCase):
    def test_routes_are_ranked_by_distinct_traces_across_the_corridor(self):
        with site_world() as es:
            result = summary(es)
        routes = result["routes"]
        self.assertEqual([r["route_id"] for r in routes], [ROUTE_MAJOR, ROUTE_MINOR, ROUTE_GAP])
        self.assertEqual([r["traces"] for r in routes], [6, 3, 2])
        self.assertAlmostEqual(sum(r["share"] for r in routes), 1.0, places=5)
        self.assertTrue(result["ranking"]["complete"])
        self.assertEqual(result["ranking"]["basis"], "distinct_traces")
        self.assertEqual(result["summary"]["traces"], 11)
        self.assertEqual(result["summary"]["route_variants"], 3)
        self.assertEqual(result["summary"]["destination_reached_traces"], 9)

    def test_as_path_grouping_separates_router_only_variation(self):
        with site_world() as es:
            result = summary(es)
        groups = {g["as_path_key"]: g for g in result["as_path_groups"]}
        main = groups["AS64500 AS64501 AS64502"]
        self.assertEqual(main["traces"], 9)
        self.assertEqual(main["route_variants"], 2)
        self.assertTrue(main["router_level_variation"])
        self.assertEqual(sorted(main["route_ids"]), sorted([ROUTE_MAJOR, ROUTE_MINOR]))
        detour = groups["AS64500 AS64999"]
        self.assertEqual(detour["traces"], 2)
        self.assertFalse(detour["router_level_variation"])
        self.assertEqual(result["as_path_grouping"]["coverage"], 1.0)

    def test_gap_and_incomplete_trace_semantics_are_preserved(self):
        with site_world() as es:
            result = summary(es)
        gap_route = next(r for r in result["routes"] if r["route_id"] == ROUTE_GAP)
        path = gap_route["path"]
        self.assertEqual([h["ttl"] for h in path["hops"]], [1, 4, 5])
        gap = next(rel for rel in path["relationships"] if rel["adjacency"] == "gap")
        self.assertEqual((gap["from_ttl"], gap["to_ttl"], gap["missing_hops"]), (1, 4, 2))
        self.assertEqual(path["missing_hops"], 2)
        # No fabricated routers for TTL 2/3 and no edge to the unreached destination.
        self.assertNotIn(B1, [h["ip"] for h in path["hops"]])
        self.assertNotIn(B1, [rel["to_ip"] for rel in path["relationships"]])
        self.assertFalse(gap_route["representative_destination_reached"])
        self.assertEqual(gap_route["destination_reached_traces"], 0)
        # Unknown ASN at TTL 4 is skipped and counted, not guessed.
        self.assertEqual(gap_route["as_path"], [64500, 64999])
        self.assertEqual(gap_route["unknown_asn_replies"], 1)
        # Source relationship from TTL 0 is explicit.
        self.assertEqual(path["relationships"][0]["from_ip"], A1)
        self.assertEqual(path["relationships"][0]["from_ttl"], 0)

    def test_rtt_is_labelled_source_to_hop(self):
        with site_world() as es:
            result = summary(es)
        hop = result["routes"][0]["path"]["hops"][0]
        self.assertIn("source_rtt_ms", hop)
        self.assertNotIn("rtt_ms", hop)
        self.assertNotIn("latency_ms", hop)

    def test_ipv6_path_ips_are_canonical_and_endpoints_keep_stored_spelling(self):
        with site_world() as es:
            result = summary(es, ipv6=True)
        route = result["routes"][0]
        self.assertEqual(route["src"], "2001:db8:0:0:0:0:0:a2")
        self.assertEqual(route["src_canonical"], "2001:db8::a2")
        self.assertEqual(route["path"]["relationships"][0]["from_ip"], "2001:db8::a2")
        self.assertEqual(route["path"]["hops"][-1]["ip"], "2001:db8::b1")

    def test_recent_traces_and_raw_evidence_links(self):
        with site_world() as es:
            result = summary(es, recent_traces=2)
        major = result["routes"][0]
        self.assertEqual([t["trace_id"] for t in major["recent_traces"]], ["t-major-0", "t-major-1"])
        self.assertEqual(major["representative_trace_id"], "t-major-0")
        self.assertEqual(major["first_seen"], "2026-12-01T10:01:00.123456789Z")  # historical trace included
        self.assertEqual(major["src_host"], "ps-a1.site-a.example")

    def test_host_pairs_and_timeline(self):
        with site_world() as es:
            result = summary(es, buckets=6)
        self.assertEqual(len(result["host_pairs"]), 1)
        pair = result["host_pairs"][0]
        self.assertEqual((pair["src_ip"], pair["dest_ip"], pair["traces"], pair["route_variants"]), (A1, B1, 11, 3))
        timeline = result["timeline"]
        self.assertEqual(timeline["basis"], "requested_window")
        self.assertEqual(timeline["bucket_seconds"], 600)
        self.assertEqual(len(timeline["buckets"]), 6)
        self.assertEqual(sum(b["traces"] for b in timeline["buckets"]), 11)
        last = timeline["buckets"][-1]  # 10:50-11:00 holds the newest major trace
        self.assertEqual(last["routes"], {ROUTE_MAJOR: 1})
        self.assertEqual(last["as_paths"], {"AS64500 AS64501 AS64502": 1})

    def test_trace_scan_truncation_marks_ranking_incomplete(self):
        with site_world() as es:
            result = summary(es, trace_scan_limit=4)
        self.assertFalse(result["ranking"]["complete"])
        self.assertTrue(result["ranking"]["scan_truncated"])
        self.assertEqual(result["summary"]["traces"], 4)
        self.assertEqual(result["ranking"]["oldest_scanned"], "2026-12-01T10:47:00.000Z")

    def test_unresolved_site_and_empty_window(self):
        with site_world() as es:
            missing = summary(es, dest_site="NO-SUCH-SITE")
            empty = summary(es, src_site="RAW-RC", dest_site="SITE-A")
        self.assertEqual(missing["empty_reason"], "destination_site_unresolved")
        self.assertEqual(missing["routes"], [])
        self.assertEqual(empty["empty_reason"], "destination_site_unresolved")

    def test_retention_warning_for_old_windows(self):
        with site_world() as es:
            result = summary(es, start="2026-11-28T00:00:00Z", end="2026-11-28T01:00:00Z")
        self.assertTrue(result["retention"]["exceeds_retention"])

    def test_bounds_are_validated(self):
        with site_world() as es:
            for kwargs in ({"route_limit": 0}, {"route_limit": 26}, {"recent_traces": 21}, {"buckets": 97}):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    summary(es, **kwargs)


class PathHelpersTests(unittest.TestCase):
    def test_loop_and_anomalous_order_is_reconstructed_from_chain(self):
        docs = [
            {"from_ip": "s", "from_ttl": 0, "to_ip": "a", "to_ttl": 1, "ttl_delta": 1, "adjacency": "observed", "missing_hops": 0},
            {"from_ip": "a", "from_ttl": 1, "to_ip": "b", "to_ttl": 3, "ttl_delta": 2, "adjacency": "gap", "missing_hops": 1},
            {"from_ip": "b", "from_ttl": 3, "to_ip": "a", "to_ttl": 2, "ttl_delta": -1, "adjacency": "anomalous", "missing_hops": 0},
            {"from_ip": "a", "from_ttl": 2, "to_ip": "c", "to_ttl": 4, "ttl_delta": 2, "adjacency": "gap", "missing_hops": 1},
        ]
        path = reconstruct_path("s", list(reversed(docs)))
        self.assertEqual([h["ip"] for h in path["hops"]], ["a", "b", "a", "c"])
        self.assertEqual(path["path_reconstruction"], "complete")
        self.assertEqual(path["anomalous_relationships"], 1)

    def test_as_path_collapses_repeats_and_skips_unknown(self):
        hops = [{"asn": 1}, {"asn": 1}, {"asn": None}, {"asn": 2}, {"asn": 1}]
        self.assertEqual(as_path_from_hops(hops), {"as_path": [1, 2, 1], "unknown_asn_replies": 1})


class CorridorSummaryApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def get(self, params):
        with site_world() as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            return self.client.get("/api/v2/corridor/summary", params=params)

    def test_contract(self):
        response = self.get({"src_site": "SITE-A", "dest_site": "SITE-B", **WINDOW, "ipv6": "false"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in ("site_resolution", "summary", "ranking", "host_pairs", "routes", "as_path_groups", "timeline",
                    "retention", "semantics", "diagnostics"):
            self.assertIn(key, body)
        self.assertEqual(body["routes"][0]["route_id"], ROUTE_MAJOR)
        self.assertEqual(body["site_resolution"]["source"]["identity_source"], "cric_host")
        self.assertIn("not link latency", body["semantics"]["rtt"])

    def test_requires_both_sites_and_bounds(self):
        self.assertEqual(self.get({"src_site": "SITE-A", **WINDOW}).status_code, 422)
        self.assertEqual(self.get({"src_site": "SITE-A", "dest_site": "SITE-B", "route_limit": 26, **WINDOW}).status_code, 422)
        self.assertEqual(self.get({"src_site": "SITE-A", "dest_site": "SITE-B", "end": "now"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
