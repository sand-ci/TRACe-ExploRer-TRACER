"""Observation-stream retention is read from Elasticsearch, never assumed longer."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from site_fixtures import site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import site_world

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.window import (
    RETENTION_CACHE,
    observation_retention,
    parse_time_value_hours,
    retention_label,
    retention_status,
    retention_value,
)

NOW = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)
INDEX = "tracer-edge-observations"


class _ApiResponse:
    """Shape of elasticsearch-py's ObjectApiResponse: the JSON is in ``.body``, not a dict."""

    def __init__(self, body):
        self.body = body


class _Indices:
    def __init__(self, response):
        self.response = response

    def get_data_lifecycle(self, name):
        if isinstance(self.response, Exception):
            raise self.response
        return _ApiResponse(self.response)


class LifecycleES:
    """Just the lifecycle and oldest-observation calls."""

    def __init__(self, retention="10d", oldest="2026-11-29T23:30:06.164Z", response=None):
        self.indices = _Indices(response if response is not None else {
            "data_streams": [{"name": INDEX, "lifecycle": {"enabled": True, "data_retention": retention,
                                                          "effective_retention": retention}}],
        })
        self.oldest = oldest
        self.searches = 0

    def search(self, **kwargs):
        self.searches += 1
        return _ApiResponse({"aggregations": {"oldest": {"value": 0, "value_as_string": self.oldest}}})


class RetentionParsingTests(unittest.TestCase):
    def test_time_values(self):
        self.assertEqual(parse_time_value_hours("48h"), 48)
        self.assertEqual(parse_time_value_hours("10d"), 240)
        self.assertEqual(parse_time_value_hours("90m"), 1.5)
        for bad in ("", "10 days", "1w", None, 10):
            self.assertIsNone(parse_time_value_hours(bad))

    def test_labels_and_values(self):
        self.assertEqual(retention_label(48), "2 days")
        self.assertEqual(retention_label(240), "10 days")
        self.assertEqual(retention_label(24), "1 day")
        self.assertEqual(retention_label(12), "12 h")
        self.assertEqual(retention_label(None), "unbounded")
        self.assertEqual(retention_value(48), "48h")
        self.assertEqual(retention_value(240), "240h")


class ObservationRetentionTests(unittest.TestCase):
    def setUp(self):
        RETENTION_CACHE.clear()

    def tearDown(self):
        RETENTION_CACHE.clear()

    def test_reads_effective_retention_and_oldest_observation(self):
        es = LifecycleES()
        result = observation_retention(es, INDEX)
        self.assertEqual(result, {
            "retention_hours": 240.0,
            "source": "data_stream_lifecycle",
            "oldest_observation": "2026-11-29T23:30:06.164Z",
        })
        observation_retention(es, INDEX)
        self.assertEqual(es.searches, 1)  # cached

    def test_failures_fall_back_to_the_conservative_default(self):
        cases = [
            LifecycleES(response=PermissionError("no view_index_metadata")),
            LifecycleES(response={"data_streams": []}),
            LifecycleES(response={"data_streams": [{"lifecycle": {"enabled": True}}]}),  # no retention set
            LifecycleES(retention="ten days"),
        ]
        for es in cases:
            with self.subTest(response=es.indices.response):
                RETENTION_CACHE.clear()
                result = observation_retention(es, INDEX)
                self.assertEqual((result["retention_hours"], result["source"]), (48.0, "default"))
                self.assertEqual(es.searches, 0)


class RetentionStatusTests(unittest.TestCase):
    full = {"retention_hours": 240.0, "source": "data_stream_lifecycle", "oldest_observation": "2026-11-22T12:00:00Z"}
    filling = {"retention_hours": 240.0, "source": "data_stream_lifecycle", "oldest_observation": "2026-11-29T23:30:00Z"}

    def test_inside_a_full_retention(self):
        status = retention_status("now-9d", "now", now=NOW, retention=self.full)
        self.assertFalse(status["exceeds_retention"])
        self.assertEqual(status["retention_label"], "10 days")
        self.assertEqual(status["retention_horizon"], "2026-11-22T12:00:00Z")
        self.assertIn("inside the 10 days observation retention", status["message"])

    def test_before_the_horizon(self):
        status = retention_status("now-11d", "now", now=NOW, retention=self.full)
        self.assertTrue(status["exceeds_retention"])
        self.assertIn("before the 10 days observation retention horizon", status["message"])

    def test_a_filling_retention_reports_where_evidence_starts(self):
        status = retention_status("now-5d", "now", now=NOW, retention=self.filling)
        self.assertTrue(status["exceeds_retention"])
        self.assertEqual(status["evidence_from"], "2026-11-29T23:30:00Z")
        self.assertIn("still filling", status["message"])
        inside = retention_status("now-2d", "now", now=NOW, retention=self.filling)
        self.assertFalse(inside["exceeds_retention"])

    def test_default_is_48_hours(self):
        status = retention_status("now-3d", "now", now=NOW)
        self.assertEqual((status["retention_hours"], status["retention_source"]), (48.0, "default"))
        self.assertTrue(status["exceeds_retention"])


class RetentionApiTests(unittest.TestCase):
    def setUp(self):
        RETENTION_CACHE.clear()
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges=INDEX,
            es_index_rollup="tracer-edges-1m",
        )

    def tearDown(self):
        RETENTION_CACHE.clear()

    def test_responses_report_the_data_stream_retention(self):
        with site_world() as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            es.indices = _Indices({"data_streams": [{"lifecycle": {"effective_retention": "10d"}}]})
            traces = self.client.get("/api/v2/traces", params={"start": "now-1h", "src_site": "SITE-A"}).json()
            summary = self.client.get("/api/v2/corridor/summary", params={
                "src_site": "SITE-A", "dest_site": "SITE-B",
                "start": "2026-12-01T10:00:00Z", "end": "2026-12-01T11:00:00Z",
            }).json()
        self.assertEqual(traces["source"]["retention"], "240h")
        self.assertEqual(traces["site_resolution"]["retention"]["retention_label"], "10 days")
        self.assertEqual(summary["retention"]["retention_hours"], 240.0)
        self.assertEqual(summary["retention"]["retention_source"], "data_stream_lifecycle")


if __name__ == "__main__":
    unittest.main()
