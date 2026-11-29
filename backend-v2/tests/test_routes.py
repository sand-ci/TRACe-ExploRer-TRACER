import unittest
from unittest.mock import MagicMock, patch

from elasticsearch import NotFoundError
from fastapi.testclient import TestClient

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.routes import decode_cursor, encode_cursor, query_route_summaries


class RouteAggregationTests(unittest.TestCase):
    def test_cursor_is_opaque_and_round_trips(self):
        raw = {"route_id": "route-a", "trace_id": "trace-9"}
        cursor = encode_cursor(raw)
        self.assertNotIn("route-a", cursor)
        self.assertEqual(decode_cursor(cursor), raw)

    def test_malformed_cursor_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Malformed route cursor"):
            decode_cursor("not-a-valid-cursor")

    def test_routes_count_distinct_traces_not_edge_documents(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "route_traces": {
                    "buckets": [
                        {
                            "key": {"route_id": "route-a", "trace_id": "trace-1"},
                            "first_seen": {"value_as_string": "2026-11-29T13:01:00.000Z"},
                            "last_seen": {"value_as_string": "2026-11-29T13:01:00.000Z"},
                            "representative": {
                                "hits": {
                                    "hits": [
                                        {
                                            "_source": {
                                                "@timestamp": "2026-11-29T13:01:00Z",
                                                "source_trace_id": "trace-1",
                                                "route_sha1": "legacy-a",
                                                "src": "192.0.2.10",
                                                "dest": "192.0.2.99",
                                                "ipv6": False,
                                            },
                                            "sort": ["2026-11-29T13:01:00.000Z", "trace-1"],
                                        }
                                    ]
                                }
                            },
                        },
                        {
                            "key": {"route_id": "route-a", "trace_id": "trace-2"},
                            "first_seen": {"value_as_string": "2026-11-29T13:30:00.000Z"},
                            "last_seen": {"value_as_string": "2026-11-29T13:30:00.000Z"},
                            "representative": {
                                "hits": {
                                    "hits": [
                                        {
                                            "_source": {
                                                "@timestamp": "2026-11-29T13:30:00Z",
                                                "source_trace_id": "trace-2",
                                                "route_sha1": "legacy-a",
                                                "src": "192.0.2.10",
                                                "dest": "192.0.2.99",
                                                "ipv6": False,
                                            },
                                            "sort": ["2026-11-29T13:30:00.000Z", "trace-2"],
                                        }
                                    ]
                                }
                            },
                        },
                        {
                            "key": {"route_id": "route-b", "trace_id": "trace-3"},
                            "first_seen": {"value_as_string": "2026-11-29T13:20:00.000Z"},
                            "last_seen": {"value_as_string": "2026-11-29T13:20:00.000Z"},
                            "representative": {
                                "hits": {
                                    "hits": [
                                        {
                                            "_source": {
                                                "@timestamp": "2026-11-29T13:20:00Z",
                                                "source_trace_id": "trace-3",
                                                "route_sha1": "legacy-b",
                                                "src": "192.0.2.20",
                                                "dest": "192.0.2.88",
                                                "ipv6": False,
                                            },
                                            "sort": ["2026-11-29T13:20:00.000Z", "trace-3"],
                                        }
                                    ]
                                }
                            },
                        },
                    ]
                }
            }
        }

        routes, next_cursor = query_route_summaries(
            es,
            index="tracer-edge-observations",
            start="2026-11-29T13:00:00Z",
            end="2026-11-29T14:00:00Z",
            limit=25,
        )

        self.assertIsNone(next_cursor)
        self.assertEqual(len(routes), 2)
        first = routes[0]
        self.assertEqual(first["route_id"], "route-a")
        self.assertEqual(first["observations"], 2)
        self.assertEqual(first["first_seen"], "2026-11-29T13:01:00.000Z")
        self.assertEqual(first["last_seen"], "2026-11-29T13:30:00.000Z")
        self.assertEqual(first["representative_trace_id"], "trace-2")
        self.assertEqual(first["legacy_route_sha1"], "legacy-a")

    def test_limit_returns_cursor_after_complete_route(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "route_traces": {
                    "buckets": [
                        {
                            "key": {"route_id": "route-a", "trace_id": "trace-1"},
                            "first_seen": {},
                            "last_seen": {},
                            "representative": {"hits": {"hits": []}},
                        },
                        {
                            "key": {"route_id": "route-a", "trace_id": "trace-2"},
                            "first_seen": {},
                            "last_seen": {},
                            "representative": {"hits": {"hits": []}},
                        },
                        {
                            "key": {"route_id": "route-b", "trace_id": "trace-3"},
                            "first_seen": {},
                            "last_seen": {},
                            "representative": {"hits": {"hits": []}},
                        },
                    ]
                }
            }
        }

        routes, cursor = query_route_summaries(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            limit=1,
        )

        self.assertEqual([row["route_id"] for row in routes], ["route-a"])
        self.assertIsNotNone(cursor)
        self.assertEqual(
            decode_cursor(cursor),
            {"route_id": "route-a", "trace_id": "trace-2"},
        )

    def test_relationship_filters_are_applied(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {"route_traces": {"buckets": []}}
        }

        query_route_summaries(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            from_ip="192.0.2.1",
            to_ip="192.0.2.2",
            adjacency="gap",
            src="192.0.2.10",
            dest="192.0.2.99",
            ipv6=False,
            route_id="route-a",
        )

        filters = es.search.call_args.kwargs["query"]["bool"]["filter"]
        self.assertIn({"term": {"from_ip": "192.0.2.1"}}, filters)
        self.assertIn({"term": {"to_ip": "192.0.2.2"}}, filters)
        self.assertIn({"term": {"adjacency": "gap"}}, filters)
        self.assertIn({"term": {"canonical_route_id": "route-a"}}, filters)


class RouteApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_route_endpoint_defaults_relationship_to_observed(self):
        rows = [
            {
                "route_id": "route-a",
                "legacy_route_sha1": "legacy-a",
                "src": "192.0.2.10",
                "dest": "192.0.2.99",
                "ipv6": False,
                "observations": 2,
                "first_seen": "2026-11-29T13:01:00.000Z",
                "last_seen": "2026-11-29T13:30:00.000Z",
                "representative_trace_id": "trace-2",
            }
        ]
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_route_summaries",
            return_value=(rows, "next-token"),
        ) as query:
            response = self.client.get(
                "/api/v2/routes",
                params={
                    "start": "2026-11-29T13:00:00Z",
                    "end": "2026-11-29T14:00:00Z",
                    "from_ip": "192.0.2.1",
                    "to_ip": "192.0.2.2",
                },
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["filters"]["adjacency"], "observed")
        self.assertEqual(body["summary"]["returned_routes"], 1)
        self.assertEqual(body["routes"][0]["observations"], 2)
        self.assertEqual(body["next_cursor"], "next-token")
        self.assertEqual(body["source"]["name"], "edge_observations")
        self.assertEqual(body["source"]["retention"], "48h")
        self.assertEqual(
            query.call_args.kwargs["adjacency"],
            "observed",
        )

    def test_route_endpoint_filters_by_asn_transition(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_route_summaries",
            return_value=([], None),
        ) as query:
            response = self.client.get(
                "/api/v2/routes",
                params={
                    "start": "now-1h",
                    "from_asn": 64500,
                    "to_asn": 64501,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["adjacency"], "observed")
        self.assertEqual(response.json()["filters"]["from_asn"], 64500)
        self.assertEqual(response.json()["filters"]["to_asn"], 64501)
        self.assertEqual(query.call_args.kwargs["from_asn"], 64500)
        self.assertEqual(query.call_args.kwargs["to_asn"], 64501)
        self.assertEqual(query.call_args.kwargs["adjacency"], "observed")

    def test_route_endpoint_requires_paired_asns(self):
        response = self.client.get(
            "/api/v2/routes",
            params={"start": "now-1h", "from_asn": 64500},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("must be supplied together", response.json()["detail"])

    def test_route_endpoint_requires_paired_edge_ips(self):
        response = self.client.get(
            "/api/v2/routes",
            params={"start": "now-1h", "from_ip": "192.0.2.1"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("must be supplied together", response.json()["detail"])

    def test_route_endpoint_rejects_malformed_cursor(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_route_summaries",
            side_effect=ValueError("Malformed route cursor"),
        ):
            response = self.client.get(
                "/api/v2/routes",
                params={"start": "now-1h", "cursor": "bad"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Malformed route cursor")

    def test_route_endpoint_missing_observation_index_returns_503(self):
        error = NotFoundError("missing", meta=None, body=None)
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_route_summaries",
            side_effect=error,
        ):
            response = self.client.get(
                "/api/v2/routes",
                params={"start": "now-1h"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("edge-observation index", response.json()["detail"])

    def test_route_endpoint_bounds_limit(self):
        response = self.client.get(
            "/api/v2/routes",
            params={"start": "now-1h", "limit": 101},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
