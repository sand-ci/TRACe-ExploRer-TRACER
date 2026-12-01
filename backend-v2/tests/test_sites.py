import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.sites import normalize_endpoint_site, query_sites


class SiteIdentityTests(unittest.TestCase):
    def test_cric_host_mapping_wins_and_exposes_raw_conflict(self):
        cric = {
            "hosts": {"ps.example.org": "RC-A"},
            "sites": {
                "RC-A": {
                    "institute": "Example University",
                    "description": "Example resource centre",
                    "country": "United States",
                }
            },
            "source": {},
        }
        identity = normalize_endpoint_site(
            {
                "ip": "192.0.2.10",
                "host": "ps.example.org",
                "site": "LEGACY-A",
                "netsite": "NET-A",
                "rcsite": "RC-OLD",
            },
            cric=cric,
        )

        self.assertEqual(identity["site_id"], "RC-A")
        self.assertEqual(identity["site_name"], "Example University, United States")
        self.assertEqual(identity["identity_source"], "cric_host")
        self.assertEqual(identity["raw_rcsite"], "RC-OLD")
        self.assertTrue(identity["identity_conflict"])

    def test_raw_rcsite_is_used_when_cric_has_no_host(self):
        identity = normalize_endpoint_site(
            {
                "ip": "2001:db8::10",
                "host": "unknown.example.org",
                "site": "LEGACY-A",
                "netsite": "NET-A",
                "rcsite": "RC-A",
            },
            cric={"hosts": {}, "sites": {}, "source": {}},
        )

        self.assertEqual(identity["site_id"], "RC-A")
        self.assertEqual(identity["site_name"], "RC-A")
        self.assertEqual(identity["identity_source"], "raw_rcsite")
        self.assertEqual(identity["address_family"], "ipv6")

    def test_site_directory_combines_source_and_destination_profiles(self):
        source_profiles = [
            {
                "ip": "192.0.2.10",
                "host": "ps-a.example.org",
                "site": "SITE-A",
                "netsite": "NET-A",
                "rcsite": "RC-A",
                "trace_count": 12,
                "first_seen": "2026-12-01T10:00:00Z",
                "last_seen": "2026-12-01T11:00:00Z",
            },
            {
                "ip": "192.0.2.11",
                "host": "ps-a2.example.org",
                "site": "SITE-A",
                "netsite": "NET-A",
                "rcsite": "RC-A",
                "trace_count": 8,
                "first_seen": "2026-12-01T10:05:00Z",
                "last_seen": "2026-12-01T11:05:00Z",
            },
        ]
        destination_profiles = [
            {
                "ip": "192.0.2.20",
                "host": "ps-b.example.org",
                "site": "SITE-B",
                "netsite": "NET-B",
                "rcsite": "RC-B",
                "trace_count": 20,
                "first_seen": "2026-12-01T10:02:00Z",
                "last_seen": "2026-12-01T11:02:00Z",
            }
        ]

        def fake_scan(*args, **kwargs):
            return source_profiles if kwargs["direction"] == "source" else destination_profiles

        with patch("tracer_api.sites.scan_endpoint_profiles", side_effect=fake_scan), patch(
            "tracer_api.sites.load_cric_bundle",
            return_value={"hosts": {}, "sites": {}, "source": {"name": "test"}},
        ):
            result = query_sites(
                MagicMock(),
                index="tracer-edge-observations",
                start="now-1h",
                end="now",
                limit=10,
            )

        self.assertEqual([row["site_id"] for row in result["sites"]], ["RC-A", "RC-B"])
        rc_a = result["sites"][0]
        self.assertEqual(rc_a["source_trace_count"], 20)
        self.assertEqual(rc_a["destination_trace_count"], 0)
        self.assertEqual(rc_a["source_endpoints"], 2)
        self.assertEqual(rc_a["hosts"], ["ps-a.example.org", "ps-a2.example.org"])
        self.assertEqual(rc_a["ips"], ["192.0.2.10", "192.0.2.11"])


class SiteApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_sites_api_contract(self):
        result = {
            "sites": [
                {
                    "site_id": "RC-A",
                    "site_name": "Example University, United States",
                    "identity_source": "cric_host",
                    "identity_sources_seen": ["cric_host"],
                    "cric": {
                        "institute": "Example University",
                        "description": None,
                        "country": "United States",
                    },
                    "source_trace_count": 10,
                    "destination_trace_count": 5,
                    "trace_count": 15,
                    "source_endpoints": 1,
                    "destination_endpoints": 1,
                    "hosts": ["ps.example.org"],
                    "ips": ["192.0.2.10"],
                    "netsites": ["NET-A"],
                    "raw_sites": ["SITE-A"],
                    "raw_rcsites": ["RC-A"],
                    "countries": ["United States"],
                    "institutes": ["Example University"],
                    "address_families": ["ipv4"],
                    "identity_conflicts": 0,
                    "first_seen": "2026-12-01T10:00:00Z",
                    "last_seen": "2026-12-01T11:00:00Z",
                }
            ],
            "diagnostics": {
                "source_profiles_scanned": 1,
                "destination_profiles_scanned": 1,
                "normalized_sites": 1,
                "cric_host_mappings": 1,
                "cric_site_records": 1,
            },
            "cric_source": {"services": "https://example.invalid"},
        }

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_sites", return_value=result):
            response = self.client.get(
                "/api/v2/sites",
                params={"start": "now-1h", "q": "example", "limit": 25},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["summary"]["returned_sites"], 1)
        self.assertEqual(body["sites"][0]["site_id"], "RC-A")
        self.assertEqual(body["sites"][0]["site_name"], "Example University, United States")
        self.assertTrue(body["semantics"]["identity_provenance_exposed"])


if __name__ == "__main__":
    unittest.main()
