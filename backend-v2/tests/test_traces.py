import unittest
from unittest.mock import MagicMock, patch

from elasticsearch import NotFoundError
from fastapi.testclient import TestClient

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.traces import decode_cursor, encode_cursor, query_trace_summaries


class TraceAggregationTests(unittest.TestCase):
    def test_cursor_is_opaque_and_round_trips(self):
        raw = {"trace_id": "trace-9"}
        cursor = encode_cursor(raw)
        self.assertNotIn("trace-9", cursor)
        self.assertEqual(decode_cursor(cursor), raw)

    def test_malformed_cursor_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Malformed trace cursor"):
            decode_cursor("not-a-valid-cursor")

    def test_trace_summary_uses_one_bucket_per_trace(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "traces": {
                    "buckets": [
                        {
                            "key": {"trace_id": "trace-1"},
                            "timestamp": {
                                "value_as_string": "2026-11-29T13:30:00.000Z"
                            },
                            "representative": {
                                "hits": {
                                    "hits": [
                                        {
                                            "_source": {
                                                "@timestamp": "2026-11-29T13:30:00Z",
                                                "source_trace_id": "trace-1",
                                                "canonical_route_id": "route-a",
                                                "route_sha1": "legacy-a",
                                                "src": "192.0.2.10",
                                                "dest": "192.0.2.99",
                                                "ipv6": False,
                                                "destination_reached": True,
                                            }
                                        }
                                    ]
                                }
                            },
                        }
                    ]
                }
            }
        }

        rows, cursor = query_trace_summaries(
            es,
            index="tracer-edge-observations",
            start="2026-11-29T13:00:00Z",
            end="2026-11-29T14:00:00Z",
            route_id="route-a",
            limit=50,
        )

        self.assertIsNone(cursor)
        self.assertEqual(len(rows), 1)
        trace = rows[0]
        self.assertEqual(trace["trace_id"], "trace-1")
        self.assertEqual(trace["route_id"], "route-a")
        self.assertEqual(trace["legacy_route_sha1"], "legacy-a")
        self.assertEqual(trace["timestamp"], "2026-11-29T13:30:00Z")
        self.assertTrue(trace["destination_reached"])

    def test_limit_uses_extra_bucket_for_cursor(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "traces": {
                    "buckets": [
                        {
                            "key": {"trace_id": "trace-1"},
                            "timestamp": {},
                            "representative": {"hits": {"hits": []}},
                        },
                        {
                            "key": {"trace_id": "trace-2"},
                            "timestamp": {},
                            "representative": {"hits": {"hits": []}},
                        },
                        {
                            "key": {"trace_id": "trace-3"},
                            "timestamp": {},
                            "representative": {"hits": {"hits": []}},
                        },
                    ]
                }
            }
        }

        rows, cursor = query_trace_summaries(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            route_id="route-a",
            limit=2,
        )

        self.assertEqual([row["trace_id"] for row in rows], ["trace-1", "trace-2"])
        self.assertIsNotNone(cursor)
        self.assertEqual(decode_cursor(cursor), {"trace_id": "trace-2"})

    def test_cursor_is_forwarded_to_composite_after(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {"traces": {"buckets": []}}
        }
        cursor = encode_cursor({"trace_id": "trace-9"})

        query_trace_summaries(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            route_id="route-a",
            cursor=cursor,
        )

        composite = es.search.call_args.kwargs["aggs"]["traces"]["composite"]
        self.assertEqual(composite["after"], {"trace_id": "trace-9"})

    def test_filters_are_applied(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {"traces": {"buckets": []}}
        }

        query_trace_summaries(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            route_id="route-a",
            from_ip="192.0.2.1",
            to_ip="192.0.2.2",
            adjacency="gap",
            src="192.0.2.10",
            dest="192.0.2.99",
            ipv6=False,
        )

        filters = es.search.call_args.kwargs["query"]["bool"]["filter"]
        self.assertIn({"term": {"canonical_route_id": "route-a"}}, filters)
        self.assertIn({"term": {"from_ip": "192.0.2.1"}}, filters)
        self.assertIn({"term": {"to_ip": "192.0.2.2"}}, filters)
        self.assertIn({"term": {"adjacency": "gap"}}, filters)
        self.assertIn({"term": {"src": "192.0.2.10"}}, filters)
        self.assertIn({"term": {"dest": "192.0.2.99"}}, filters)
        self.assertIn({"term": {"ipv6": False}}, filters)


class TraceApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_trace_endpoint_returns_route_trace_summaries(self):
        rows = [
            {
                "trace_id": "trace-1",
                "timestamp": "2026-11-29T13:30:00Z",
                "route_id": "route-a",
                "legacy_route_sha1": "legacy-a",
                "src": "192.0.2.10",
                "dest": "192.0.2.99",
                "ipv6": False,
                "destination_reached": True,
            }
        ]

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_trace_summaries",
            return_value=(rows, "next-token"),
        ) as query:
            response = self.client.get(
                "/api/v2/traces",
                params={
                    "start": "2026-11-29T13:00:00Z",
                    "end": "2026-11-29T14:00:00Z",
                    "route_id": "route-a",
                },
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["summary"]["returned_traces"], 1)
        self.assertEqual(body["traces"][0]["trace_id"], "trace-1")
        self.assertEqual(body["next_cursor"], "next-token")
        self.assertEqual(body["source"]["name"], "edge_observations")
        self.assertEqual(body["source"]["retention"], "48h")
        self.assertEqual(query.call_args.kwargs["route_id"], "route-a")

    def test_trace_endpoint_defaults_relationship_to_observed(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_trace_summaries",
            return_value=([], None),
        ) as query:
            response = self.client.get(
                "/api/v2/traces",
                params={
                    "start": "now-1h",
                    "from_ip": "192.0.2.1",
                    "to_ip": "192.0.2.2",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["adjacency"], "observed")
        self.assertEqual(query.call_args.kwargs["adjacency"], "observed")

    def test_trace_endpoint_requires_bounded_selector(self):
        response = self.client.get(
            "/api/v2/traces",
            params={"start": "now-1h"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("requires route_id", response.json()["detail"])

    def test_trace_endpoint_requires_paired_edge_ips(self):
        response = self.client.get(
            "/api/v2/traces",
            params={"start": "now-1h", "from_ip": "192.0.2.1"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("must be supplied together", response.json()["detail"])

    def test_trace_endpoint_rejects_malformed_cursor(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_trace_summaries",
            side_effect=ValueError("Malformed trace cursor"),
        ):
            response = self.client.get(
                "/api/v2/traces",
                params={"start": "now-1h", "route_id": "route-a", "cursor": "bad"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Malformed trace cursor")

    def test_trace_endpoint_missing_observation_index_returns_503(self):
        error = NotFoundError("missing", meta=None, body=None)
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.query_trace_summaries",
            side_effect=error,
        ):
            response = self.client.get(
                "/api/v2/traces",
                params={"start": "now-1h", "route_id": "route-a"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("trace listing", response.json()["detail"])

    def test_trace_endpoint_bounds_limit(self):
        response = self.client.get(
            "/api/v2/traces",
            params={"start": "now-1h", "route_id": "route-a", "limit": 101},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
