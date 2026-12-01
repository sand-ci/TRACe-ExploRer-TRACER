import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from site_fixtures import A1, A2_V6, B1, FALLBACK_HOST_IP, FALLBACK_IP, site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import A1, A2_V6, B1, FALLBACK_HOST_IP, FALLBACK_IP, site_world

from tracer_api.config import Settings
from tracer_api.corridors import query_corridors
from tracer_api.main import app


def corridors(es, **kwargs):
    params = {"index": "obs", "start": "now-24h", "end": "now", "limit": 50}
    params.update(kwargs)
    return query_corridors(es, **params)


class CorridorQueryTests(unittest.TestCase):
    def test_historical_ip_only_observations_join_the_site_corridor(self):
        with site_world() as es:
            result = corridors(es)
        keys = {(c["source"]["site_id"], c["destination"]["site_id"]): c for c in result["corridors"]}
        self.assertNotIn((A1, B1), keys, "metadata-less history must not form an IP corridor")
        a_to_b = keys[("SITE-A", "SITE-B")]
        # 10 + 1 historical (IPv4) + 1 IPv6 trace; one doc per trace, no double counting.
        self.assertEqual(a_to_b["trace_count"], 12)
        self.assertEqual(a_to_b["host_pair_count"], 2)
        self.assertEqual(a_to_b["address_families"], ["ipv4", "ipv6"])
        self.assertEqual(a_to_b["source"]["identity_source"], "cric_host")
        self.assertEqual(a_to_b["sample_host_pairs"][0]["src_host"], "ps-a1.site-a.example")
        self.assertEqual(a_to_b["sample_host_pairs"][0]["trace_count"], 11)

    def test_fallback_host_and_ip_sites_are_selectable(self):
        with site_world() as es:
            host = corridors(es, src_site="psonar9.lab.example")
            ip = corridors(es, src_site=FALLBACK_IP, dest_site="SITE-B")
        self.assertEqual(len(host["corridors"]), 1)
        self.assertEqual(host["corridors"][0]["destination"]["site_id"], "SITE-B")
        self.assertEqual(host["corridors"][0]["sample_host_pairs"][0]["src_ip"], FALLBACK_HOST_IP)
        self.assertEqual(ip["corridors"][0]["source"]["identity_source"], "ip")
        self.assertEqual(ip["corridors"][0]["trace_count"], 1)

    def test_site_filters_resolve_to_ip_terms(self):
        with site_world() as es:
            result = corridors(es, src_site="SITE-A", dest_site="SITE-B", ipv6=True)
            pair_call = next(c for c in es.calls if "pairs" in (c.get("aggs") or {}))
        filters = pair_call["query"]["bool"]["filter"]
        self.assertIn({"terms": {"src": [A2_V6]}}, filters)
        self.assertIn({"term": {"ipv6": True}}, filters)
        self.assertIn({"term": {"from_ttl": 0}}, filters)
        self.assertEqual(result["corridors"][0]["trace_count"], 1)
        self.assertEqual(result["site_resolution"]["source"]["ips"], [A2_V6])

    def test_unresolved_site_returns_empty_with_resolution(self):
        with site_world() as es:
            result = corridors(es, src_site="NO-SUCH-SITE", dest_site="SITE-B")
        self.assertEqual(result["corridors"], [])
        self.assertEqual(result["diagnostics"]["unresolved_sites"], ["source"])
        self.assertFalse(result["site_resolution"]["source"]["resolved"])

    def test_host_pair_scan_truncation_is_reported(self):
        with site_world() as es:
            result = corridors(es, scan_limit=2)
        self.assertTrue(result["diagnostics"]["scan_truncated"])
        self.assertEqual(result["diagnostics"]["host_pair_profiles_scanned"], 2)

    def test_traces_with_empty_destination_are_excluded_and_counted(self):
        try:
            from fake_es import trace_docs
        except ImportError:  # pragma: no cover
            from tests.fake_es import trace_docs
        try:
            from site_fixtures import world_docs
        except ImportError:  # pragma: no cover
            from tests.site_fixtures import world_docs
        docs = world_docs() + trace_docs("t-empty-dest", "2026-12-01T10:33:00.000Z", A1, "", [(1, "10.0.0.1", 64500, 1.0)])
        with site_world(docs) as es:
            result = corridors(es)
        self.assertEqual(result["diagnostics"]["excluded_without_endpoint"], {"host_pairs": 1, "traces": 1})
        self.assertNotIn("", {c["destination"]["site_id"] for c in result["corridors"]})

    def test_limit_is_bounded(self):
        with site_world() as es, self.assertRaises(ValueError):
            corridors(es, limit=101)


class CorridorApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_corridor_api_contract_echoes_site_resolution(self):
        with site_world() as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            response = self.client.get(
                "/api/v2/corridors",
                params={"start": "now-1h", "src_site": "SITE-A", "dest_site": "SITE-B"},
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["filters"]["src_site"], "SITE-A")
        self.assertEqual(body["summary"]["returned_corridors"], 1)
        self.assertEqual(body["site_resolution"]["destination"]["site_id"], "SITE-B")
        self.assertIn("identity", body["semantics"])
        self.assertEqual(body["retention"]["retention_hours"], 48)

    def test_corridor_api_rejects_blank_site(self):
        with site_world() as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            response = self.client.get("/api/v2/corridors", params={"start": "now-1h", "src_site": "  "})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
