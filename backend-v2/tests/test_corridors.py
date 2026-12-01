import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from tracer_api.config import Settings
from tracer_api.corridors import query_corridors
from tracer_api.main import app


def identity(site_id, name, host, ip, rank=6):
    return {
        "site_id": site_id,
        "site_name": name,
        "identity_source": "cric_host",
        "identity_rank": rank,
        "cric": {"institute": name, "description": None, "country": None},
        "host": host,
        "ip": ip,
        "address_family": "ipv6" if ":" in ip else "ipv4",
    }


class CorridorQueryTests(unittest.TestCase):
    def test_host_pairs_collapse_into_ordered_site_corridor(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "pairs": {
                    "buckets": [
                        {
                            "key": {
                                "src_ip": "192.0.2.10",
                                "src_host": "ps-a.example.org",
                                "src_site": "SITE-A",
                                "src_netsite": "NET-A",
                                "src_rcsite": "RC-A",
                                "dest_ip": "198.51.100.20",
                                "dest_host": "ps-b.example.org",
                                "dest_site": "SITE-B",
                                "dest_netsite": "NET-B",
                                "dest_rcsite": "RC-B",
                                "ipv6": False,
                            },
                            "trace_count": {"value": 12},
                            "first_seen": {"value_as_string": "2026-12-01T10:00:00Z"},
                            "last_seen": {"value_as_string": "2026-12-01T10:30:00Z"},
                        },
                        {
                            "key": {
                                "src_ip": "192.0.2.11",
                                "src_host": "ps-a2.example.org",
                                "src_site": "SITE-A",
                                "src_netsite": "NET-A",
                                "src_rcsite": "RC-A",
                                "dest_ip": "198.51.100.21",
                                "dest_host": "ps-b2.example.org",
                                "dest_site": "SITE-B",
                                "dest_netsite": "NET-B",
                                "dest_rcsite": "RC-B",
                                "ipv6": False,
                            },
                            "trace_count": {"value": 8},
                            "first_seen": {"value_as_string": "2026-12-01T10:05:00Z"},
                            "last_seen": {"value_as_string": "2026-12-01T10:35:00Z"},
                        },
                    ]
                }
            }
        }

        def fake_normalize(profile):
            if str(profile["host"]).startswith("ps-a"):
                return identity("RC-A", "Site A", profile["host"], profile["ip"])
            return identity("RC-B", "Site B", profile["host"], profile["ip"])

        with patch("tracer_api.corridors.normalize_endpoint_site", side_effect=fake_normalize):
            result = query_corridors(
                es,
                index="tracer-edge-observations",
                start="now-1h",
                end="now",
                limit=10,
            )

        self.assertEqual(len(result["corridors"]), 1)
        row = result["corridors"][0]
        self.assertEqual(row["source"]["site_id"], "RC-A")
        self.assertEqual(row["destination"]["site_id"], "RC-B")
        self.assertEqual(row["trace_count"], 20)
        self.assertEqual(row["host_pair_count"], 2)
        self.assertEqual(row["first_seen"], "2026-12-01T10:00:00Z")
        self.assertEqual(row["last_seen"], "2026-12-01T10:35:00Z")
        self.assertEqual(row["address_families"], ["ipv4"])

    def test_selected_site_filters_are_added_to_es_query(self):
        es = MagicMock()
        es.search.return_value = {"aggregations": {"pairs": {"buckets": []}}}

        with patch(
            "tracer_api.corridors.site_selector_filter",
            side_effect=lambda prefix, site: {"term": {f"{prefix}_rcsite": site}},
        ):
            query_corridors(
                es,
                index="tracer-edge-observations",
                start="now-1h",
                end="now",
                src_site="RC-A",
                dest_site="RC-B",
                ipv6=True,
                limit=10,
            )

        filters = es.search.call_args.kwargs["query"]["bool"]["filter"]
        self.assertIn({"term": {"src_rcsite": "RC-A"}}, filters)
        self.assertIn({"term": {"dest_rcsite": "RC-B"}}, filters)
        self.assertIn({"term": {"ipv6": True}}, filters)


class CorridorApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_corridor_api_contract(self):
        result = {
            "corridors": [
                {
                    "source": {
                        "site_id": "RC-A",
                        "site_name": "Site A",
                        "identity_source": "cric_host",
                        "cric": None,
                    },
                    "destination": {
                        "site_id": "RC-B",
                        "site_name": "Site B",
                        "identity_source": "raw_rcsite",
                        "cric": None,
                    },
                    "trace_count": 42,
                    "first_seen": "2026-12-01T10:00:00Z",
                    "last_seen": "2026-12-01T11:00:00Z",
                    "host_pair_count": 2,
                    "address_families": ["ipv4", "ipv6"],
                    "sample_host_pairs": [],
                }
            ],
            "diagnostics": {
                "host_pair_profiles_scanned": 2,
                "scan_limit": 5000,
                "scan_truncated": False,
                "normalized_corridors": 1,
            },
        }

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_corridors", return_value=result) as query:
            response = self.client.get(
                "/api/v2/corridors",
                params={
                    "start": "now-1h",
                    "src_site": "RC-A",
                    "dest_site": "RC-B",
                    "limit": 10,
                },
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["summary"]["returned_corridors"], 1)
        self.assertEqual(body["corridors"][0]["source"]["site_id"], "RC-A")
        self.assertEqual(body["corridors"][0]["destination"]["site_id"], "RC-B")
        self.assertEqual(query.call_args.kwargs["src_site"], "RC-A")
        self.assertEqual(query.call_args.kwargs["dest_site"], "RC-B")


if __name__ == "__main__":
    unittest.main()
