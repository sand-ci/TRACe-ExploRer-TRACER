import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from tracer_api.endpoints import query_endpoint_profiles
from tracer_api.main import app
from tracer_api.config import Settings


class EndpointProfileQueryTests(unittest.TestCase):
    def test_source_profiles_preserve_raw_identity_aliases_and_sort_by_trace_count(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "profiles": {
                    "buckets": [
                        {
                            "key": {
                                "ip": "192.0.2.10",
                                "host": "ps-a.example.org",
                                "site": "LEGACY-A",
                                "netsite": "A-NETSITE",
                                "rcsite": "A-RC",
                            },
                            "trace_count": {"value": 12},
                            "first_seen": {"value_as_string": "2026-12-01T10:00:00.000Z"},
                            "last_seen": {"value_as_string": "2026-12-01T11:00:00.000Z"},
                        },
                        {
                            "key": {
                                "ip": "192.0.2.11",
                                "host": None,
                                "site": None,
                                "netsite": "B-NETSITE",
                                "rcsite": None,
                            },
                            "trace_count": {"value": 30},
                            "first_seen": {"value_as_string": "2026-12-01T10:05:00.000Z"},
                            "last_seen": {"value_as_string": "2026-12-01T11:05:00.000Z"},
                        },
                    ]
                }
            }
        }

        rows = query_endpoint_profiles(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            direction="source",
            ipv6=False,
            limit=50,
        )

        self.assertEqual([row["ip"] for row in rows], ["192.0.2.11", "192.0.2.10"])
        self.assertEqual(rows[1]["host"], "ps-a.example.org")
        self.assertEqual(rows[1]["site"], "LEGACY-A")
        self.assertEqual(rows[1]["netsite"], "A-NETSITE")
        self.assertEqual(rows[1]["rcsite"], "A-RC")
        self.assertEqual(rows[1]["trace_count"], 12)

        kwargs = es.search.call_args.kwargs
        filters = kwargs["query"]["bool"]["filter"]
        self.assertIn({"term": {"ipv6": False}}, filters)
        sources = kwargs["aggs"]["profiles"]["composite"]["sources"]
        fields = {
            next(iter(source)): next(iter(source.values()))["terms"]["field"]
            for source in sources
        }
        self.assertEqual(fields["ip"], "src")
        self.assertEqual(fields["host"], "src_host")
        self.assertEqual(fields["site"], "src_site")
        self.assertEqual(fields["netsite"], "src_netsite")
        self.assertEqual(fields["rcsite"], "src_rcsite")


    def test_transition_collapses_old_null_and_new_metadata_profile_for_same_ip(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "profiles": {
                    "buckets": [
                        {
                            "key": {
                                "ip": "2001:db8::10",
                                "host": None,
                                "site": None,
                                "netsite": None,
                                "rcsite": None,
                            },
                            "trace_count": {"value": 200},
                            "first_seen": {"value_as_string": "2026-12-01T10:00:00.000Z"},
                            "last_seen": {"value_as_string": "2026-12-01T13:12:00.000Z"},
                        },
                        {
                            "key": {
                                "ip": "2001:db8::10",
                                "host": "ps.example.org",
                                "site": "SITE-A",
                                "netsite": "SITE-A-LHCONE",
                                "rcsite": "SITE-A-RC",
                            },
                            "trace_count": {"value": 25},
                            "first_seen": {"value_as_string": "2026-12-01T13:14:00.000Z"},
                            "last_seen": {"value_as_string": "2026-12-01T13:15:00.000Z"},
                        },
                    ]
                }
            }
        }

        rows = query_endpoint_profiles(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            direction="source",
            limit=50,
        )

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["ip"], "2001:db8::10")
        self.assertEqual(row["host"], "ps.example.org")
        self.assertEqual(row["site"], "SITE-A")
        self.assertEqual(row["netsite"], "SITE-A-LHCONE")
        self.assertEqual(row["rcsite"], "SITE-A-RC")
        self.assertEqual(row["trace_count"], 225)
        self.assertEqual(row["first_seen"], "2026-12-01T10:00:00.000Z")
        self.assertEqual(row["last_seen"], "2026-12-01T13:15:00.000Z")
        self.assertTrue(row["historical_null_metadata"])
        self.assertEqual(row["metadata_variants"], 1)

    def test_transition_prefers_more_complete_metadata_variant(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "profiles": {
                    "buckets": [
                        {
                            "key": {
                                "ip": "192.0.2.10",
                                "host": "ps.example.org",
                                "site": None,
                                "netsite": None,
                                "rcsite": None,
                            },
                            "trace_count": {"value": 50},
                            "first_seen": {"value_as_string": "2026-12-01T12:00:00.000Z"},
                            "last_seen": {"value_as_string": "2026-12-01T12:30:00.000Z"},
                        },
                        {
                            "key": {
                                "ip": "192.0.2.10",
                                "host": "ps.example.org",
                                "site": "SITE-A",
                                "netsite": "NET-A",
                                "rcsite": "RC-A",
                            },
                            "trace_count": {"value": 10},
                            "first_seen": {"value_as_string": "2026-12-01T12:31:00.000Z"},
                            "last_seen": {"value_as_string": "2026-12-01T12:40:00.000Z"},
                        },
                    ]
                }
            }
        }

        row = query_endpoint_profiles(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            direction="source",
            limit=10,
        )[0]

        self.assertEqual(row["site"], "SITE-A")
        self.assertEqual(row["netsite"], "NET-A")
        self.assertEqual(row["rcsite"], "RC-A")
        self.assertEqual(row["metadata_variants"], 2)
        self.assertFalse(row["historical_null_metadata"])

    def test_destination_query_searches_all_identity_fields(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {"profiles": {"buckets": []}}
        }

        query_endpoint_profiles(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            direction="destination",
            q="Michigan",
            limit=10,
        )

        filters = es.search.call_args.kwargs["query"]["bool"]["filter"]
        wildcard_filter = filters[-1]["bool"]
        fields = {
            next(iter(clause["wildcard"]))
            for clause in wildcard_filter["should"]
        }
        self.assertEqual(
            fields,
            {"dest", "dest_host", "dest_site", "dest_netsite", "dest_rcsite"},
        )

    def test_invalid_direction_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "direction"):
            query_endpoint_profiles(
                MagicMock(),
                index="tracer-edge-observations",
                start="now-1h",
                end="now",
                direction="sideways",
            )


class EndpointApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_endpoint_discovery_contract(self):
        rows = [
            {
                "direction": "source",
                "ip": "192.0.2.10",
                "host": "ps.example.org",
                "site": "LEGACY",
                "netsite": "NETSITE",
                "rcsite": "RC",
                "trace_count": 42,
                "first_seen": "2026-12-01T10:00:00Z",
                "last_seen": "2026-12-01T11:00:00Z",
            }
        ]
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_endpoint_profiles", return_value=rows
        ) as query:
            response = self.client.get(
                "/api/v2/endpoints",
                params={
                    "start": "now-1h",
                    "direction": "source",
                    "q": "example",
                    "limit": 25,
                },
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["summary"]["returned_profiles"], 1)
        self.assertIsNone(body["semantics"]["canonical_site_id"])
        self.assertTrue(body["semantics"]["site_fields_preserved_separately"])
        self.assertEqual(body["profiles"][0]["host"], "ps.example.org")
        self.assertEqual(query.call_args.kwargs["direction"], "source")
        self.assertEqual(query.call_args.kwargs["q"], "example")
        self.assertEqual(query.call_args.kwargs["limit"], 25)

    def test_endpoint_discovery_rejects_invalid_direction(self):
        response = self.client.get(
            "/api/v2/endpoints",
            params={"start": "now-1h", "direction": "sideways"},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
