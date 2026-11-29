import hashlib
import unittest
from unittest.mock import MagicMock, patch

from elasticsearch import NotFoundError
from fastapi.testclient import TestClient

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.trace_detail import (
    DuplicateTraceIdError,
    fetch_raw_trace,
    normalize_raw_trace,
)


class TraceDetailNormalizationTests(unittest.TestCase):
    def test_exact_id_lookup_returns_raw_document(self):
        es = MagicMock()
        es.search.return_value = {
            "hits": {
                "hits": [
                    {
                        "_id": "trace-1",
                        "_index": "ps_trace-2026.11.29",
                        "_source": {
                            "@timestamp": "2026-11-29T20:00:00Z",
                            "src": "192.0.2.10",
                            "dest": "192.0.2.99",
                            "hops": ["192.0.2.1"],
                            "ttls": [1],
                        },
                    }
                ]
            }
        }

        raw = fetch_raw_trace(es, index="ps_trace-*", trace_id="trace-1")

        self.assertIsNotNone(raw)
        self.assertEqual(raw["_id"], "trace-1")
        self.assertEqual(raw["_index"], "ps_trace-2026.11.29")
        call = es.search.call_args.kwargs
        self.assertEqual(call["index"], "ps_trace-*")
        self.assertEqual(call["query"], {"ids": {"values": ["trace-1"]}})
        self.assertEqual(call["size"], 2)

    def test_exact_id_lookup_returns_none_when_missing(self):
        es = MagicMock()
        es.search.return_value = {"hits": {"hits": []}}
        self.assertIsNone(
            fetch_raw_trace(es, index="ps_trace-*", trace_id="missing")
        )

    def test_duplicate_raw_ids_are_rejected(self):
        es = MagicMock()
        es.search.return_value = {
            "hits": {
                "hits": [
                    {"_id": "trace-1", "_index": "a", "_source": {}},
                    {"_id": "trace-1", "_index": "b", "_source": {}},
                ]
            }
        }
        with self.assertRaises(DuplicateTraceIdError):
            fetch_raw_trace(es, index="ps_trace-*", trace_id="trace-1")

    def test_normalizes_observed_and_gap_relationships(self):
        raw = {
            "_id": "trace-1",
            "_index": "ps_trace-2026.11.29",
            "@timestamp": "2026-11-29T20:00:00Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1", "192.0.2.2", "192.0.2.5"],
            "ttls": [1, 2, 5],
            "asns": [64500, 64500, 64501],
            "rtts": [1.2, 2.3, 10.5],
            "route-sha1": "legacy",
            "destination_reached": False,
            "ipv6": False,
        }

        result = normalize_raw_trace(raw, index_pattern="ps_trace-*")

        self.assertEqual(result["trace_id"], "trace-1")
        self.assertFalse(result["ipv6"])
        self.assertFalse(result["destination_reached"])
        self.assertEqual(result["legacy_route_sha1"], "legacy")
        self.assertEqual(
            result["hops"],
            [
                {"ttl": 1, "ip": "192.0.2.1", "asn": 64500, "rtt_ms": 1.2},
                {"ttl": 2, "ip": "192.0.2.2", "asn": 64500, "rtt_ms": 2.3},
                {"ttl": 5, "ip": "192.0.2.5", "asn": 64501, "rtt_ms": 10.5},
            ],
        )

        self.assertEqual(
            result["relationships"],
            [
                {
                    "from_ip": "192.0.2.10",
                    "to_ip": "192.0.2.1",
                    "from_ttl": 0,
                    "to_ttl": 1,
                    "ttl_delta": 1,
                    "adjacency": "observed",
                    "missing_hops": 0,
                },
                {
                    "from_ip": "192.0.2.1",
                    "to_ip": "192.0.2.2",
                    "from_ttl": 1,
                    "to_ttl": 2,
                    "ttl_delta": 1,
                    "adjacency": "observed",
                    "missing_hops": 0,
                },
                {
                    "from_ip": "192.0.2.2",
                    "to_ip": "192.0.2.5",
                    "from_ttl": 2,
                    "to_ttl": 5,
                    "ttl_delta": 3,
                    "adjacency": "gap",
                    "missing_hops": 2,
                },
            ],
        )

        payload = "192.0.2.10|192.0.2.99|1:192.0.2.1|2:192.0.2.2|5:192.0.2.5"
        expected_route = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        self.assertEqual(result["route_id"], expected_route)
        self.assertEqual(result["source"]["matched_index"], "ps_trace-2026.11.29")
        self.assertTrue(result["source"]["authoritative"])

    def test_incomplete_trace_does_not_invent_destination_edge(self):
        raw = {
            "_id": "trace-incomplete",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1", "192.0.2.2"],
            "ttls": [1, 2],
            "destination_reached": False,
        }

        result = normalize_raw_trace(raw)

        self.assertFalse(result["destination_reached"])
        self.assertEqual(len(result["relationships"]), 2)
        self.assertEqual(result["relationships"][-1]["to_ip"], "192.0.2.2")
        self.assertNotEqual(result["relationships"][-1]["to_ip"], "192.0.2.99")

    def test_anomalous_ttl_order_is_not_observed_adjacency(self):
        raw = {
            "_id": "trace-anomalous",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1", "192.0.2.2"],
            "ttls": [3, 2],
        }

        result = normalize_raw_trace(raw)

        self.assertEqual(result["relationships"][0]["adjacency"], "gap")
        self.assertEqual(result["relationships"][0]["ttl_delta"], 3)
        self.assertEqual(result["relationships"][0]["missing_hops"], 2)
        self.assertEqual(result["relationships"][1]["adjacency"], "anomalous")
        self.assertEqual(result["relationships"][1]["ttl_delta"], -1)
        self.assertEqual(result["relationships"][1]["missing_hops"], 0)

    def test_ipv6_is_inferred_and_optional_arrays_yield_nulls(self):
        raw = {
            "_id": "trace-v6",
            "src": "2001:db8::10",
            "dest": "2001:db8::99",
            "hops": ["2001:db8::1", "2001:db8::2"],
            "ttls": [1, 2],
            "asns": [0],
            "rtts": ["1.5", "nan"],
        }

        result = normalize_raw_trace(raw)

        self.assertTrue(result["ipv6"])
        self.assertIsNone(result["hops"][0]["asn"])
        self.assertIsNone(result["hops"][1]["asn"])
        self.assertEqual(result["hops"][0]["rtt_ms"], 1.5)
        self.assertIsNone(result["hops"][1]["rtt_ms"])

    def test_hop_and_ttl_length_mismatch_truncates_to_known_pairs(self):
        raw = {
            "_id": "trace-mismatch",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1", "192.0.2.2", "192.0.2.3"],
            "ttls": [1, 2],
        }

        result = normalize_raw_trace(raw)

        self.assertEqual([hop["ip"] for hop in result["hops"]], ["192.0.2.1", "192.0.2.2"])
        self.assertEqual(len(result["relationships"]), 2)

    def test_invalid_ttl_values_are_rejected(self):
        raw = {
            "_id": "trace-bad",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1"],
            "ttls": ["not-a-ttl"],
        }
        with self.assertRaisesRegex(ValueError, "invalid TTL"):
            normalize_raw_trace(raw)


class TraceDetailApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_trace_detail_returns_normalized_raw_trace(self):
        raw = {
            "_id": "trace-1",
            "_index": "ps_trace-2026.11.29",
            "@timestamp": "2026-11-29T20:00:00Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1"],
            "ttls": [1],
            "destination_reached": False,
        }

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.fetch_raw_trace", return_value=raw) as fetch:
            response = self.client.get("/api/v2/traces/trace-1")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["trace_id"], "trace-1")
        self.assertEqual(body["source"]["name"], "raw_ps_trace")
        self.assertEqual(body["source"]["index_pattern"], "ps_trace-*")
        self.assertEqual(body["source"]["matched_index"], "ps_trace-2026.11.29")
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.kwargs["trace_id"], "trace-1")

    def test_trace_detail_returns_404_when_raw_trace_is_missing(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.fetch_raw_trace", return_value=None):
            response = self.client.get("/api/v2/traces/missing")

        self.assertEqual(response.status_code, 404)
        self.assertIn("was not found", response.json()["detail"])

    def test_trace_detail_returns_409_for_duplicate_raw_ids(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.fetch_raw_trace",
            side_effect=DuplicateTraceIdError("duplicate raw trace"),
        ):
            response = self.client.get("/api/v2/traces/trace-1")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "duplicate raw trace")

    def test_trace_detail_returns_503_when_raw_index_is_missing(self):
        error = NotFoundError("missing", meta=None, body=None)
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.fetch_raw_trace", side_effect=error):
            response = self.client.get("/api/v2/traces/trace-1")

        self.assertEqual(response.status_code, 503)
        self.assertIn("raw traceroute index", response.json()["detail"])

    def test_trace_detail_returns_500_for_malformed_raw_record(self):
        raw = {
            "_id": "trace-bad",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1"],
            "ttls": ["bad"],
        }
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.fetch_raw_trace", return_value=raw):
            response = self.client.get("/api/v2/traces/trace-bad")

        self.assertEqual(response.status_code, 500)
        self.assertIn("could not be normalized", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
