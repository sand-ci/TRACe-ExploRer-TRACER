import unittest
from unittest.mock import MagicMock, patch

from elasticsearch import AuthorizationException, NotFoundError
from fastapi.testclient import TestClient

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.topology import build_nodes, query_asn_edges, select_edges


class TopologyHelpersTests(unittest.TestCase):
    def test_coverage_selection(self):
        edges = [
            {"source": "a", "target": "b", "observations": 50},
            {"source": "b", "target": "c", "observations": 25},
            {"source": "c", "target": "d", "observations": 15},
            {"source": "d", "target": "e", "observations": 10},
        ]
        selected, actual = select_edges(edges, 90)
        self.assertEqual(len(selected), 3)
        self.assertEqual(actual, 90.0)

    def test_nodes_only_include_returned_edges(self):
        edges = [
            {"source": "a", "target": "b", "observations": 5},
            {"source": "b", "target": "c", "observations": 3},
        ]
        nodes = build_nodes(edges)
        ids = {node["id"] for node in nodes}
        self.assertEqual(ids, {"a", "b", "c"})


    def test_asn_edges_exclude_same_asn_transitions(self):
        es = MagicMock()
        es.search.return_value = {
            "aggregations": {
                "asn_edges": {
                    "buckets": [
                        {
                            "key": {"from_asn": 64500, "to_asn": 64500},
                            "observations": {"value": 12},
                        },
                        {
                            "key": {"from_asn": 64500, "to_asn": 64501},
                            "observations": {"value": 8},
                        },
                    ]
                }
            }
        }

        edges = query_asn_edges(
            es,
            index="tracer-edge-observations",
            start="now-1h",
            end="now",
            ipv6=None,
            src="192.0.2.10",
            dest="192.0.2.99",
        )

        self.assertEqual(
            edges,
            [
                {
                    "source": "AS64500",
                    "target": "AS64501",
                    "observations": 8,
                    "adjacency": "observed",
                    "rtt_to_ms": {"min": None, "max": None},
                }
            ],
        )
        filters = es.search.call_args.kwargs["query"]["bool"]["filter"]
        self.assertIn({"term": {"adjacency": "observed"}}, filters)
        self.assertIn({"exists": {"field": "from_asn"}}, filters)
        self.assertIn({"exists": {"field": "to_asn"}}, filters)
        self.assertIn({"term": {"src": "192.0.2.10"}}, filters)
        self.assertIn({"term": {"dest": "192.0.2.99"}}, filters)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_status_reports_cluster_and_index_state(self):
        es = MagicMock()
        es.info.return_value = {
            "cluster_name": "atlas",
            "version": {"number": "9.4.4"},
        }
        es.indices.exists.side_effect = lambda index: index != "missing"

        with patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            response = self.client.get("/api/v2/status")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["elasticsearch"]["cluster_name"], "atlas")
        self.assertEqual(body["elasticsearch"]["version"], "9.4.4")
        self.assertEqual(body["elasticsearch"]["cluster_info"], "ok")
        self.assertTrue(body["indices"]["raw"]["exists"])
        self.assertTrue(body["indices"]["edges"]["exists"])
        self.assertTrue(body["indices"]["rollup"]["exists"])

    @staticmethod
    def _forbidden():
        meta = MagicMock(status=403)
        return AuthorizationException("action [cluster:monitor/main] is unauthorized", meta, {})

    def test_status_without_cluster_monitor_privilege(self):
        # The least-privilege tracer-api role has no cluster privileges, so GET / is
        # forbidden while index metadata stays readable.
        es = MagicMock()
        es.info.side_effect = self._forbidden()
        es.indices.exists.return_value = True

        with patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            response = self.client.get("/api/v2/status")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(
            body["elasticsearch"],
            {"cluster_name": None, "version": None, "cluster_info": "not_permitted"},
        )
        for name in ("raw", "edges", "rollup"):
            self.assertTrue(body["indices"][name]["exists"])
            self.assertNotIn("error", body["indices"][name])

    def test_status_reports_why_an_index_could_not_be_checked(self):
        es = MagicMock()
        es.info.return_value = {"cluster_name": "atlas", "version": {"number": "9.4.4"}}

        def exists(index):
            if index == "tracer-edges-1m":
                raise self._forbidden()
            if index == "tracer-edge-observations":
                raise ConnectionError("unreachable")
            return True

        es.indices.exists.side_effect = exists
        with patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            body = self.client.get("/api/v2/status").json()

        self.assertEqual(body["indices"]["raw"], {"name": "ps_trace-*", "exists": True})
        self.assertEqual(body["indices"]["rollup"]["error"], "not_permitted")
        self.assertFalse(body["indices"]["rollup"]["exists"])
        self.assertEqual(body["indices"]["edges"]["error"], "ConnectionError")
        self.assertFalse(body["indices"]["edges"]["exists"])

    def test_status_still_fails_when_elasticsearch_rejects_the_credential(self):
        # Only a missing privilege is tolerated; other errors are not hidden.
        es = MagicMock()
        es.info.side_effect = RuntimeError("authentication failed")
        with patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), self.assertRaises(RuntimeError):
            self.client.get("/api/v2/status")

    def test_topology_uses_rollup_by_default(self):
        edges = [
            {"source": "a", "target": "b", "observations": 70, "rtt_to_ms": {"min": 1.0, "max": 2.0}},
            {"source": "b", "target": "c", "observations": 30, "rtt_to_ms": {"min": 2.0, "max": 3.0}},
        ]

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges", return_value=edges) as rollup, patch(
            "tracer_api.main.query_observation_edges"
        ) as observations:
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "end": "now", "coverage": 90},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolution"], "rollup_1m")
        self.assertEqual(body["summary"]["total_observations"], 100)
        self.assertEqual(body["summary"]["returned_observations"], 100)
        self.assertEqual(body["summary"]["total_edges"], 2)
        self.assertEqual(body["summary"]["returned_edges"], 2)
        rollup.assert_called_once()
        observations.assert_not_called()

    def test_topology_falls_back_to_observations_for_source_filter(self):
        edges = [
            {
                "source": "a",
                "target": "b",
                "observations": 5,
                "adjacency": "observed",
                "rtt_to_ms": {"min": 1.0, "max": 2.0},
            }
        ]

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges") as rollup, patch(
            "tracer_api.main.query_observation_edges", return_value=edges
        ) as observations:
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "src": "192.0.2.1"},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolution"], "edge_observations")
        self.assertEqual(body["filters"]["src"], "192.0.2.1")
        rollup.assert_not_called()
        observations.assert_called_once()

    def test_topology_falls_back_to_observations_for_destination_filter(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges") as rollup, patch(
            "tracer_api.main.query_observation_edges", return_value=[]
        ) as observations:
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "dest": "192.0.2.99"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["resolution"], "edge_observations")
        rollup.assert_not_called()
        observations.assert_called_once()

    def test_topology_include_gaps_uses_observation_path(self):
        edges = [
            {
                "source": "a",
                "target": "b",
                "observations": 3,
                "adjacency": "gap",
                "rtt_to_ms": {"min": 1.0, "max": 4.0},
            }
        ]

        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges") as rollup, patch(
            "tracer_api.main.query_observation_edges", return_value=edges
        ) as observations:
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "include_gaps": "true"},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolution"], "edge_observations")
        self.assertTrue(body["filters"]["include_gaps"])
        self.assertEqual(body["edges"][0]["adjacency"], "gap")
        rollup.assert_not_called()
        observations.assert_called_once()

    def test_topology_passes_ipv6_filter_to_rollup(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges", return_value=[]) as rollup:
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "ipv6": "true"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["ipv6"], True)
        self.assertEqual(rollup.call_args.kwargs["ipv6"], True)

    def test_topology_uses_measured_default_page_size(self):
        settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
            topology_composite_page_size=10000,
            asn_composite_page_size=1000,
        )
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=settings
        ), patch("tracer_api.main.query_rollup_edges", return_value=[]) as rollup:
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "coverage": 90},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["composite_page_size"], 10000)
        self.assertEqual(rollup.call_args.kwargs["page_size"], 10000)

    def test_topology_accepts_bounded_composite_page_override(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges", return_value=[]) as rollup:
            response = self.client.get(
                "/api/v2/topology",
                params={
                    "start": "now-1h",
                    "coverage": 90,
                    "composite_page_size": 5000,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["composite_page_size"], 5000)
        self.assertEqual(rollup.call_args.kwargs["page_size"], 5000)
        self.assertIsInstance(rollup.call_args.kwargs["diagnostics"], dict)

    def test_topology_rejects_out_of_range_composite_page_override(self):
        response = self.client.get(
            "/api/v2/topology",
            params={"start": "now-1h", "composite_page_size": 10001},
        )
        self.assertEqual(response.status_code, 422)

    def test_topology_empty_result_is_stable(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges", return_value=[]):
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h", "coverage": 95},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["coverage_actual"], 0.0)
        self.assertEqual(body["summary"]["total_observations"], 0)
        self.assertEqual(body["summary"]["returned_edges"], 0)
        self.assertEqual(body["summary"]["returned_nodes"], 0)
        self.assertEqual(body["nodes"], [])
        self.assertEqual(body["edges"], [])

    def test_topology_missing_index_returns_503(self):
        error = NotFoundError("missing", meta=None, body=None)
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_rollup_edges", side_effect=error):
            response = self.client.get(
                "/api/v2/topology",
                params={"start": "now-1h"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("Required topology index is not available", response.json()["detail"])

    def test_asn_topology_uses_observation_stream(self):
        edges = [
            {
                "source": "AS64500",
                "target": "AS64501",
                "observations": 20,
                "adjacency": "observed",
                "rtt_to_ms": {"min": None, "max": None},
            }
        ]
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_asn_edges", return_value=edges) as query:
            response = self.client.get(
                "/api/v2/topology/asn",
                params={
                    "start": "now-1h",
                    "coverage": 90,
                    "src": "192.0.2.10",
                    "dest": "192.0.2.99",
                },
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolution"], "asn_observations")
        self.assertEqual(body["summary"]["returned_nodes"], 2)
        self.assertEqual(body["source"]["retention"], "48h")
        self.assertEqual(body["filters"]["src"], "192.0.2.10")
        self.assertEqual(body["filters"]["dest"], "192.0.2.99")
        self.assertEqual(query.call_args.kwargs["src"], "192.0.2.10")
        self.assertEqual(query.call_args.kwargs["dest"], "192.0.2.99")

    def test_asn_topology_uses_measured_default_page_size(self):
        settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
            topology_composite_page_size=10000,
            asn_composite_page_size=1000,
        )
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=settings
        ), patch("tracer_api.main.query_asn_edges", return_value=[]) as query:
            response = self.client.get(
                "/api/v2/topology/asn",
                params={"start": "now-1h", "coverage": 90},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["composite_page_size"], 1000)
        self.assertEqual(query.call_args.kwargs["page_size"], 1000)

    def test_asn_topology_accepts_composite_page_override(self):
        with patch("tracer_api.main.es_client", return_value=MagicMock()), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch("tracer_api.main.query_asn_edges", return_value=[]) as query:
            response = self.client.get(
                "/api/v2/topology/asn",
                params={
                    "start": "now-1h",
                    "coverage": 90,
                    "composite_page_size": 2000,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filters"]["composite_page_size"], 2000)
        self.assertEqual(query.call_args.kwargs["page_size"], 2000)
        self.assertIsInstance(query.call_args.kwargs["diagnostics"], dict)

    def test_asn_labels_returns_registered_holder_names(self):
        from tracer_api.asn_directory import AsnLabel

        diagnostics = {"cache_hits": 0, "ps_asns": {"index": "ps_asns", "requested": 2, "found": 1, "error": None},
                       "ripestat": {"attempted": 1, "resolved": 0, "skipped_special_purpose": 0, "deferred": 0}}
        es = MagicMock()
        with patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ), patch(
            "tracer_api.main.lookup_asn_labels",
            return_value=(
                {64500: AsnLabel("Example Research Network", "ps_asns"), 64501: AsnLabel(None, "unresolved")},
                diagnostics,
            ),
        ) as lookup:
            response = self.client.get(
                "/api/v2/asn/labels",
                params=[("asn", 64500), ("asn", 64501)],
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["source"]["name"], "ps_asns")
        self.assertEqual(body["source"]["fallback"], "RIPEstat as-overview")
        self.assertEqual(body["diagnostics"], diagnostics)
        self.assertEqual(
            body["labels"],
            [
                {"asn": 64500, "holder": "Example Research Network", "source": "ps_asns"},
                {"asn": 64501, "holder": None, "source": "unresolved"},
            ],
        )
        lookup.assert_called_once_with([64500, 64501], es=es, index=self.settings.es_index_asn)

    def test_topology_rejects_invalid_coverage(self):
        response = self.client.get(
            "/api/v2/topology",
            params={"start": "now-1h", "coverage": 0},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
