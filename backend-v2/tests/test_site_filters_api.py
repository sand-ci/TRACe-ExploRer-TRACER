import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from site_fixtures import A1, A2_V6, B1, B1_V6, site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import A1, A2_V6, B1, B1_V6, site_world

from tracer_api.config import Settings
from tracer_api.main import app


SETTINGS = Settings(
    es_url="https://example.invalid:9200",
    es_index_raw="ps_trace-*",
    es_index_edges="tracer-edge-observations",
    es_index_rollup="tracer-edges-1m",
)


class SiteFilterApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def call(self, path, params, **patches):
        with site_world() as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=SETTINGS
        ):
            if not patches:
                return self.client.get(path, params=params), es
            name, target = next(iter(patches.items()))
            with patch(f"tracer_api.main.{name}", wraps=target) as wrapped:
                response = self.client.get(path, params=params)
                return response, wrapped

    def test_conflicting_site_and_ip_selectors_are_rejected(self):
        cases = [
            ("/api/v2/topology", {"start": "now-1h", "src": A1, "src_site": "SITE-A"}),
            ("/api/v2/topology", {"start": "now-1h", "dest": B1, "dest_site": "SITE-B"}),
            ("/api/v2/topology/asn", {"start": "now-1h", "src": A1, "src_site": "SITE-A"}),
            ("/api/v2/routes", {"start": "now-1h", "dest": B1, "dest_site": "SITE-B"}),
            ("/api/v2/traces", {"start": "now-1h", "src": A1, "src_site": "SITE-A"}),
        ]
        for path, params in cases:
            with self.subTest(path=path, params=params):
                response, _ = self.call(path, params)
                self.assertEqual(response.status_code, 400)
                self.assertIn("mutually exclusive", response.json()["detail"])

    def test_site_filtered_topology_uses_observations_and_internal_ip_sets(self):
        from tracer_api import topology

        response, wrapped = self.call(
            "/api/v2/topology",
            {"start": "now-1h", "src_site": "SITE-A", "dest_site": "SITE-B", "coverage": 100},
            query_observation_edges=topology.query_observation_edges,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolution"], "edge_observations")  # existing contract preserved
        self.assertEqual(body["filters"]["src_site"], "SITE-A")
        self.assertIsNone(body["filters"]["src"])
        self.assertEqual(sorted(wrapped.call_args.kwargs["src_ips"]), sorted([A1, A2_V6]))
        self.assertEqual(sorted(wrapped.call_args.kwargs["dest_ips"]), sorted([B1, B1_V6]))
        self.assertEqual(body["site_resolution"]["source"]["identity_source"], "cric_host")
        self.assertEqual(body["site_resolution"]["retention"]["retention_hours"], 48)
        edges = {(e["source"], e["target"]) for e in body["edges"]}
        # Gap relationships stay out of the observed topology.
        self.assertNotIn(("10.0.0.1", "10.9.9.9"), edges)
        self.assertIn((A1, "10.0.0.1"), edges)
        # Historical metadata-less trace counted through its resolved IP.
        first_hop = next(e for e in body["edges"] if e["source"] == A1 and e["target"] == "10.0.0.1")
        self.assertEqual(first_hop["observations"], 11)

    def test_unresolved_site_returns_empty_topology_without_topology_query(self):
        response, es = self.call("/api/v2/topology", {"start": "now-1h", "src_site": "NO-SUCH-SITE"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["edges"], [])
        self.assertFalse(body["site_resolution"]["source"]["resolved"])
        self.assertFalse(any("edges" in (c.get("aggs") or {}) for c in es.calls))

    def test_site_filtered_asn_topology(self):
        response, _ = self.call(
            "/api/v2/topology/asn", {"start": "now-1h", "src_site": "SITE-A", "dest_site": "SITE-B", "coverage": 100}
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolution"], "asn_observations")
        edges = {(e["source"], e["target"]) for e in body["edges"]}
        self.assertIn(("AS64500", "AS64501"), edges)
        self.assertNotIn(("AS64500", "AS64999"), edges, "gap relationship must not become an AS transition")

    def test_site_selector_counts_as_bounded_trace_selector(self):
        response, _ = self.call("/api/v2/traces", {"start": "now-1h", "src_site": "SITE-A", "dest_site": "SITE-B"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["summary"]["returned_traces"], 12)
        self.assertIn("NOT chronological", body["ordering"])
        self.assertEqual(body["site_resolution"]["destination"]["site_id"], "SITE-B")

    def test_explicit_ip_filters_remain_supported(self):
        response, es = self.call("/api/v2/topology", {"start": "now-1h", "src": A1})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["site_resolution"])
        filters = es.calls[-1]["query"]["bool"]["filter"]
        self.assertIn({"term": {"src": A1}}, filters)


if __name__ == "__main__":
    unittest.main()
