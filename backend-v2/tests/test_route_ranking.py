import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from site_fixtures import A1, B1, ROUTE_GAP, ROUTE_MAJOR, ROUTE_MINOR, site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import A1, B1, ROUTE_GAP, ROUTE_MAJOR, ROUTE_MINOR, site_world

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.routes import rank_route_summaries


def rank(es, **kwargs):
    params = {"index": "obs", "start": "now-24h", "end": "now", "limit": 25}
    params.update(kwargs)
    return rank_route_summaries(es, **params)


class RouteRankingTests(unittest.TestCase):
    def test_ranking_uses_distinct_traces_not_route_id_order(self):
        with site_world() as es:
            rows, ranking = rank(es, src_ips=[A1], dest_ips=[B1])
        # Route-ID order would be gap, minor, major.
        self.assertEqual([r["route_id"] for r in rows], [ROUTE_MAJOR, ROUTE_MINOR, ROUTE_GAP])
        self.assertEqual([r["observations"] for r in rows], [6, 3, 2])
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3])
        self.assertTrue(ranking["complete"])
        self.assertEqual(ranking["traces_scanned"], 11)
        self.assertAlmostEqual(sum(r["share_of_scanned_traces"] for r in rows), 1.0, places=5)
        # Representative is the newest trace and carries endpoint metadata.
        self.assertEqual(rows[0]["representative_trace_id"], "t-major-0")
        self.assertEqual(rows[0]["src"], A1)
        self.assertEqual(rows[0]["legacy_route_sha1"], "legacy-t-major-0")

    def test_first_relationship_filter_only_without_relationship_selector(self):
        with site_world() as es:
            rank(es, src_ips=[A1])
            scan_filters = es.calls[0]["query"]["bool"]["filter"]
            es.calls.clear()
            rows, _ = rank(es, from_ip="10.0.0.1", to_ip="10.0.1.1", adjacency="observed")
            edge_filters = es.calls[0]["query"]["bool"]["filter"]
        self.assertIn({"term": {"from_ttl": 0}}, scan_filters)
        self.assertNotIn({"term": {"from_ttl": 0}}, edge_filters)
        # Relationship 10.0.0.1 -> 10.0.1.1 occurs on the major route only (incl. other sources).
        self.assertEqual(rows[0]["route_id"], ROUTE_MAJOR)

    def test_truncated_scan_is_not_complete(self):
        with site_world() as es:
            rows, ranking = rank(es, src_ips=[A1], scan_limit=4, page_size=2)
        self.assertFalse(ranking["complete"])
        self.assertTrue(ranking["scan_truncated"])
        self.assertEqual(ranking["traces_scanned"], 4)

    def test_empty_resolved_selection_skips_elasticsearch(self):
        with site_world() as es:
            rows, ranking = rank(es, src_ips=[])
            self.assertEqual(es.calls, [])
        self.assertEqual(rows, [])
        self.assertEqual(ranking["traces_scanned"], 0)


class RouteApiOrderingTests(unittest.TestCase):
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
            return self.client.get("/api/v2/routes", params=params)

    def test_sort_observations_with_site_filters(self):
        response = self.get({"start": "now-1h", "src_site": "SITE-A", "dest_site": "SITE-B", "sort": "observations"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["routes"][0]["route_id"], ROUTE_MAJOR)
        self.assertTrue(body["ranking"]["complete"])
        self.assertIsNone(body["next_cursor"])
        self.assertIn("ranked", body["ordering"])
        self.assertEqual(body["site_resolution"]["source"]["site_id"], "SITE-A")

    def test_default_ordering_is_labelled_not_a_ranking(self):
        response = self.get({"start": "now-1h", "src": A1})
        self.assertEqual(response.status_code, 200)
        self.assertIn("NOT a ranking", response.json()["ordering"])
        self.assertIsNone(response.json()["ranking"])

    def test_sort_observations_rejects_cursor_and_unbounded_queries(self):
        self.assertEqual(self.get({"start": "now-1h", "src": A1, "sort": "observations", "cursor": "x"}).status_code, 400)
        self.assertEqual(self.get({"start": "now-1h", "sort": "observations"}).status_code, 400)
        self.assertEqual(self.get({"start": "now-1h", "src": A1, "sort": "popularity"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
