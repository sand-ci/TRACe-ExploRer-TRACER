"""Netsite selectors: ps-triage names corridors by the producers' raw netsite.

A netsite is narrower than its normalized site (SITE-A has SITE-A_NET for its
IPv4 host and SITE-A_NET6 for its IPv6 host in the fixture world) and must
select exactly the endpoints carrying it, never the whole parent site.
"""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from fake_es import trace_docs
    from site_fixtures import A1, A2_V6, B1, B1_V6, HOPS_MAJOR, META_B1, ROUTE_MAJOR, site_world, world_docs
except ImportError:  # pragma: no cover
    from tests.fake_es import trace_docs
    from tests.site_fixtures import (
        A1, A2_V6, B1, B1_V6, HOPS_MAJOR, META_B1, ROUTE_MAJOR, site_world, world_docs,
    )

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.site_resolution import resolution_summary, resolve_site


SETTINGS = Settings(
    es_url="https://example.invalid:9200",
    es_index_raw="ps_trace-*",
    es_index_edges="tracer-edge-observations",
    es_index_rollup="tracer-edges-1m",
)
WINDOW = {"start": "2026-12-01T10:00:00Z", "end": "2026-12-01T11:00:00Z"}


def resolve(es, direction="source", **selector):
    return resolve_site(es, index="obs", start="now-24h", end="now", direction=direction, **selector)


class NetsiteResolutionTests(unittest.TestCase):
    def test_netsite_selects_only_its_endpoints_and_reports_the_parent_site(self):
        with site_world() as es:
            result = resolution_summary(resolve(es, netsite="SITE-A_NET"))
        self.assertTrue(result["resolved"])
        self.assertEqual(result["ips"], [A1])  # not A2_V6, which is SITE-A_NET6
        self.assertEqual(result["selector"], "netsite")
        self.assertEqual(result["netsite"], "SITE-A_NET")
        self.assertEqual(result["netsites_matched"], ["SITE-A_NET"])
        self.assertEqual(result["site_id"], "SITE-A")
        self.assertEqual(result["parent_site_ids"], ["SITE-A"])
        self.assertEqual(result["identity_source"], "cric_host")

    def test_netsite_match_is_case_insensitive_like_ps_triage(self):
        with site_world() as es:
            result = resolve(es, netsite="site-a_net6")
        self.assertEqual(result["ips"], [A2_V6])
        self.assertEqual(result["netsites_matched"], ["SITE-A_NET6"])

    def test_netsite_recovers_historical_metadata_less_observations_by_ip(self):
        with site_world() as es:
            result = resolve(es, netsite="SITE-A_NET")
        a1 = result["endpoints"][0]
        self.assertEqual(a1["trace_count"], 11)
        self.assertTrue(a1["historical_null_metadata"])

    def test_unknown_netsite_is_unresolved_without_inventing_a_site(self):
        with site_world() as es:
            result = resolve(es, netsite="NO-SUCH_NET")
        self.assertFalse(result["resolved"])
        self.assertIsNone(result["site_id"])
        self.assertEqual(result["parent_site_ids"], [])

    def test_netsite_shared_by_two_sites_names_no_single_parent(self):
        # Producers can reuse one netsite label across sites (seen live:
        # RO-NIPNE-LHCONE_1 spans RO-07-NIPNE and RO-02-NIPNE).
        shared_ip = "203.0.113.78"
        docs = world_docs() + trace_docs(
            "t-shared-netsite", "2026-12-01T10:22:00.000Z", shared_ip, B1, HOPS_MAJOR,
            meta={"src_host": "ps-x.site-x.example", "src_netsite": "SITE-A_NET", **META_B1},
        )
        with site_world(docs=docs) as es:
            result = resolution_summary(resolve(es, netsite="SITE-A_NET"))
        self.assertEqual(sorted(result["ips"]), sorted([A1, shared_ip]))
        self.assertEqual(result["parent_site_ids"], ["SITE-A", "SITE-X"])
        self.assertIsNone(result["site_id"])
        self.assertIsNone(result["site_name"])
        self.assertEqual({row["ip"]: row["site_id"] for row in result["endpoints"]}, {A1: "SITE-A", shared_ip: "SITE-X"})

    def test_a_site_id_is_not_accepted_as_a_netsite(self):
        with site_world() as es:
            self.assertFalse(resolve(es, netsite="SITE-A")["resolved"])

    def test_exactly_one_selector_is_required(self):
        with site_world() as es:
            with self.assertRaises(ValueError):
                resolve(es, site_id="SITE-A", netsite="SITE-A_NET")
            with self.assertRaises(ValueError):
                resolve(es)
            with self.assertRaises(ValueError):
                resolve(es, netsite="  ")

    def test_site_and_netsite_resolutions_are_cached_separately(self):
        with site_world() as es:
            site = resolve(es, site_id="SITE-A")
            netsite = resolve(es, netsite="SITE-A_NET")
            again = resolve(es, netsite="site-a_net")
        self.assertEqual(sorted(site["ips"]), sorted([A1, A2_V6]))
        self.assertEqual(netsite["ips"], [A1])
        self.assertTrue(again["cache"]["hit"])
        self.assertEqual(site["selector"], "site")
        self.assertIsNone(site["netsite"])


class NetsiteApiTests(unittest.TestCase):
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
                return self.client.get(path, params=params), wrapped

    def test_corridor_summary_accepts_a_netsite_side(self):
        response, _ = self.call(
            "/api/v2/corridor/summary", {"src_netsite": "site-a_net", "dest_site": "SITE-B", **WINDOW}
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["filters"]["src_netsite"], "site-a_net")
        self.assertIsNone(body["filters"]["src_site"])
        source = body["site_resolution"]["source"]
        self.assertEqual((source["selector"], source["site_id"], source["ips"]), ("netsite", "SITE-A", [A1]))
        self.assertEqual(body["routes"][0]["route_id"], ROUTE_MAJOR)
        self.assertIsNone(body["empty_reason"])
        self.assertIn("netsite", body["semantics"])

    def test_corridor_endpoints_need_exactly_one_selector_per_side(self):
        for path, extra in (
            ("/api/v2/corridor/summary", WINDOW),
            ("/api/v2/corridor/compare", {"before_start": "2026-12-01T10:00:00Z", "before_end": "2026-12-01T10:30:00Z",
                                          "after_start": "2026-12-01T10:30:00Z", "after_end": "2026-12-01T11:00:00Z"}),
        ):
            with self.subTest(path=path):
                both, _ = self.call(path, {"src_site": "SITE-A", "src_netsite": "SITE-A_NET", "dest_site": "SITE-B", **extra})
                self.assertEqual(both.status_code, 400)
                self.assertIn("mutually exclusive", both.json()["detail"])
                missing, _ = self.call(path, {"src_netsite": "SITE-A_NET", **extra})
                self.assertEqual(missing.status_code, 422)

    def test_corridor_compare_resolves_netsite_once_over_both_periods(self):
        response, _ = self.call("/api/v2/corridor/compare", {
            "src_netsite": "SITE-A_NET", "dest_site": "SITE-B",
            "before_start": "2026-12-01T10:00:00Z", "before_end": "2026-12-01T10:30:00Z",
            "after_start": "2026-12-01T10:30:00Z", "after_end": "2026-12-01T11:00:00Z",
        })
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["filters"]["src_netsite"], "SITE-A_NET")
        self.assertEqual(body["site_resolution"]["source"]["ips"], [A1])
        self.assertEqual(body["resolution_window"], {"start": "2026-12-01T10:00:00Z", "end": "2026-12-01T11:00:00Z"})

    def test_topology_uses_only_the_netsite_endpoints(self):
        from tracer_api import topology

        response, wrapped = self.call(
            "/api/v2/topology",
            {"start": "now-1h", "src_netsite": "SITE-A_NET", "dest_site": "SITE-B", "coverage": 100},
            query_observation_edges=topology.query_observation_edges,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["resolution"], "edge_observations")
        self.assertEqual(wrapped.call_args.kwargs["src_ips"], [A1])
        self.assertEqual(sorted(wrapped.call_args.kwargs["dest_ips"]), sorted([B1, B1_V6]))

    def test_routes_traces_and_corridors_accept_netsites(self):
        for path, params in (
            ("/api/v2/routes", {"start": "now-1h", "src_netsite": "SITE-A_NET", "sort": "observations"}),
            ("/api/v2/traces", {"start": "now-1h", "src_netsite": "SITE-A_NET"}),
            ("/api/v2/topology/asn", {"start": "now-1h", "src_netsite": "SITE-A_NET"}),
            ("/api/v2/corridors", {"start": "now-1h", "src_netsite": "SITE-A_NET"}),
        ):
            with self.subTest(path=path):
                response, _ = self.call(path, params)
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual(body["filters"]["src_netsite"], "SITE-A_NET")
                self.assertEqual(body["site_resolution"]["source"]["ips"], [A1])

    def test_netsite_conflicts_with_ip_and_site_on_the_same_side(self):
        for path, params in (
            ("/api/v2/topology", {"start": "now-1h", "src": A1, "src_netsite": "SITE-A_NET"}),
            ("/api/v2/routes", {"start": "now-1h", "src_site": "SITE-A", "src_netsite": "SITE-A_NET"}),
            ("/api/v2/traces", {"start": "now-1h", "dest_site": "SITE-B", "dest_netsite": "X"}),
            ("/api/v2/corridors", {"start": "now-1h", "src_site": "SITE-A", "src_netsite": "SITE-A_NET"}),
        ):
            with self.subTest(path=path):
                response, _ = self.call(path, params)
                self.assertEqual(response.status_code, 400)
                self.assertIn("mutually exclusive", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
