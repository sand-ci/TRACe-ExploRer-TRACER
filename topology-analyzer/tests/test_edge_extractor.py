import unittest

from tracer_topology.edge_extractor import endpoint_metadata_supported, iter_bulk_actions, iter_edge_observations


class EdgeExtractorTests(unittest.TestCase):
    def test_observed_and_gap_edges(self):
        record = {
            "_id": "trace-1",
            "@timestamp": "2026-11-28T21:03:25Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1", "192.0.2.2", "192.0.2.3"],
            "ttls": [1, 2, 5],
            "asns": [64500, 64500, 64501],
            "rtts": [1.0, 2.0, 10.0],
            "route-sha1": "legacy",
            "destination_reached": False,
            "ipv6": False,
        }
        edges = list(iter_edge_observations(record))
        self.assertEqual(len(edges), 3)
        self.assertEqual(edges[0]["_source"]["from_ip"], "192.0.2.10")
        self.assertEqual(edges[0]["_source"]["from_ttl"], 0)
        self.assertEqual(edges[0]["_source"]["adjacency"], "observed")
        self.assertEqual(edges[1]["_source"]["adjacency"], "observed")
        self.assertEqual(edges[2]["_source"]["adjacency"], "gap")
        self.assertEqual(edges[2]["_source"]["missing_hops"], 2)

    def test_first_response_after_ttl_one_is_gap(self):
        record = {
            "_id": "trace-2",
            "@timestamp": "2026-11-28T21:03:25Z",
            "src": "10.0.0.1",
            "dest": "10.0.0.9",
            "hops": ["10.0.0.3"],
            "ttls": [3],
            "asns": [64500],
            "rtts": [3.0],
        }
        edge = list(iter_edge_observations(record))[0]["_source"]
        self.assertEqual(edge["adjacency"], "gap")
        self.assertEqual(edge["ttl_delta"], 3)
        self.assertEqual(edge["missing_hops"], 2)

    def test_non_monotonic_ttl_is_anomalous(self):
        record = {
            "_id": "trace-3",
            "@timestamp": "2026-11-28T21:03:25Z",
            "src": "10.0.0.1",
            "dest": "10.0.0.9",
            "hops": ["10.0.0.2", "10.0.0.3"],
            "ttls": [1, 1],
        }
        edges = list(iter_edge_observations(record))
        self.assertEqual(edges[1]["_source"]["adjacency"], "anomalous")

    def test_deterministic_ids_make_backfill_idempotent(self):
        record = {
            "_id": "trace-4",
            "@timestamp": "2026-11-28T21:03:25Z",
            "src": "2001:db8::1",
            "dest": "2001:db8::9",
            "hops": ["2001:db8::2"],
            "ttls": [1],
            "ipv6": True,
        }
        first = list(iter_bulk_actions([record], "tracer-edge-observations"))
        second = list(iter_bulk_actions([record], "tracer-edge-observations"))
        self.assertEqual(first[0]["_id"], second[0]["_id"])
        self.assertEqual(first[0]["_op_type"], "create")



    def test_ingestion_timestamp_is_added_without_changing_measurement_time(self):
        record = {
            "_id": "trace-ingested",
            "@timestamp": "2026-11-29T13:30:15Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1", "192.0.2.2"],
            "ttls": [1, 2],
        }
        edges = list(iter_edge_observations(record))
        self.assertEqual(len(edges), 2)
        self.assertEqual(edges[0]["_source"]["@timestamp"], "2026-11-29T13:30:15Z")
        self.assertIn("event", edges[0]["_source"])
        self.assertIn("ingested", edges[0]["_source"]["event"])
        self.assertTrue(edges[0]["_source"]["event"]["ingested"].endswith("Z"))
        self.assertEqual(
            edges[0]["_source"]["event"]["ingested"],
            edges[1]["_source"]["event"]["ingested"],
        )

    def test_ingestion_timestamp_does_not_change_deterministic_id(self):
        record = {
            "_id": "trace-id-stability",
            "@timestamp": "2026-11-29T13:30:15Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "hops": ["192.0.2.1"],
            "ttls": [1],
        }
        first = list(iter_edge_observations(record))
        second = list(iter_edge_observations(record))
        self.assertEqual(first[0]["_id"], second[0]["_id"])

    def test_empty_destination_preserves_observed_topology(self):
        record = {
            "_id": "trace-empty-dest",
            "@timestamp": "2026-11-29T13:40:00Z",
            "src": "2001:db8::1",
            "dest": "",
            "hops": ["2001:db8::2", "2001:db8::3"],
            "ttls": [1, 2],
            "asns": [64500, 64501],
            "rtts": [1.0, 2.0],
        }
        edges = list(iter_edge_observations(record))
        self.assertEqual(len(edges), 2)
        self.assertEqual(edges[0]["_source"]["dest"], "")
        self.assertEqual(edges[0]["_source"]["from_ip"], "2001:db8::1")
        self.assertEqual(edges[0]["_source"]["to_ip"], "2001:db8::2")
        self.assertEqual(edges[0]["_source"]["adjacency"], "observed")
        self.assertEqual(edges[1]["_source"]["adjacency"], "observed")

    def test_missing_destination_is_rejected(self):
        record = {
            "_id": "trace-missing-dest",
            "@timestamp": "2026-11-29T13:40:00Z",
            "src": "2001:db8::1",
            "hops": ["2001:db8::2"],
            "ttls": [1],
        }
        self.assertEqual(list(iter_edge_observations(record)), [])

    def test_observability_counts_accepted_and_skipped_records(self):
        valid = {
            "_id": "trace-valid",
            "@timestamp": "2026-11-29T19:00:00Z",
            "src": "192.0.2.1",
            "dest": "192.0.2.9",
            "hops": ["192.0.2.2", "192.0.2.3"],
            "ttls": [1, 2],
        }
        missing_dest = {
            "_id": "trace-missing-dest",
            "@timestamp": "2026-11-29T19:00:00Z",
            "src": "192.0.2.1",
            "hops": ["192.0.2.2", "192.0.2.3"],
            "ttls": [1, 2],
        }
        invalid_ttls = {
            "_id": "trace-invalid-ttls",
            "@timestamp": "2026-11-29T19:00:00Z",
            "src": "192.0.2.1",
            "dest": "192.0.2.9",
            "hops": ["192.0.2.2"],
            "ttls": ["not-an-int"],
        }
        stats = {}
        actions = list(iter_bulk_actions(
            [valid, missing_dest, invalid_ttls],
            "tracer-edge-observations",
            stats=stats,
        ))

        self.assertEqual(len(actions), 2)
        self.assertEqual(stats["records_seen"], 3)
        self.assertEqual(stats["records_accepted"], 1)
        self.assertEqual(stats["records_skipped"], 2)
        self.assertEqual(stats["hop_observations_emitted"], 2)
        self.assertEqual(stats["skipped_hops"], 3)
        self.assertEqual(stats["skip_reasons"], {
            "missing_dest": 1,
            "invalid_ttls": 1,
        })

    def test_empty_destination_is_not_counted_as_skipped(self):
        record = {
            "_id": "trace-empty-dest-stats",
            "@timestamp": "2026-11-29T19:00:00Z",
            "src": "192.0.2.1",
            "dest": "",
            "hops": ["192.0.2.2"],
            "ttls": [1],
        }
        stats = {}
        actions = list(iter_bulk_actions(
            [record],
            "tracer-edge-observations",
            stats=stats,
        ))

        self.assertEqual(len(actions), 1)
        self.assertEqual(stats["records_seen"], 1)
        self.assertEqual(stats["records_accepted"], 1)
        self.assertNotIn("records_skipped", stats)

    def test_endpoint_metadata_is_preserved_without_normalizing_site_identity(self):
        record = {
            "_id": "trace-endpoint-metadata",
            "@timestamp": "2026-12-01T12:00:00Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "src_host": "ps-src.example.org",
            "dest_host": "ps-dest.example.org",
            "src_site": "LEGACY-SRC",
            "dest_site": "LEGACY-DST",
            "src_netsite": "SRC-NETSITE",
            "dest_netsite": "DST-NETSITE",
            "src_rcsite": "SRC-RC",
            "dest_rcsite": "DST-RC",
            "MA": "ps-src.example.org",
            "hops": ["192.0.2.1"],
            "ttls": [1],
        }

        edge = list(iter_edge_observations(record))[0]["_source"]

        self.assertEqual(edge["src_host"], "ps-src.example.org")
        self.assertEqual(edge["dest_host"], "ps-dest.example.org")
        self.assertEqual(edge["src_site"], "LEGACY-SRC")
        self.assertEqual(edge["dest_site"], "LEGACY-DST")
        self.assertEqual(edge["src_netsite"], "SRC-NETSITE")
        self.assertEqual(edge["dest_netsite"], "DST-NETSITE")
        self.assertEqual(edge["src_rcsite"], "SRC-RC")
        self.assertEqual(edge["dest_rcsite"], "DST-RC")
        self.assertEqual(edge["measurement_agent"], "ps-src.example.org")

    def test_empty_endpoint_metadata_is_omitted(self):
        record = {
            "_id": "trace-empty-endpoint-metadata",
            "@timestamp": "2026-12-01T12:00:00Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "src_host": "",
            "dest_host": None,
            "src_site": "   ",
            "MA": "",
            "hops": ["192.0.2.1"],
            "ttls": [1],
        }

        edge = list(iter_edge_observations(record))[0]["_source"]

        for field in (
            "src_host",
            "dest_host",
            "src_site",
            "measurement_agent",
        ):
            self.assertNotIn(field, edge)

    def test_endpoint_metadata_can_be_suppressed_when_mapping_is_not_ready(self):
        record = {
            "_id": "trace-metadata-gated",
            "@timestamp": "2026-12-01T12:00:00Z",
            "src": "192.0.2.10",
            "dest": "192.0.2.99",
            "src_host": "ps-src.example.org",
            "dest_host": "ps-dest.example.org",
            "hops": ["192.0.2.1"],
            "ttls": [1],
        }

        edge = list(
            iter_edge_observations(
                record,
                include_endpoint_metadata=False,
            )
        )[0]["_source"]

        self.assertNotIn("src_host", edge)
        self.assertNotIn("dest_host", edge)

    def test_endpoint_metadata_support_checks_current_write_index_mapping(self):
        required = {
            "src_host": {},
            "dest_host": {},
            "src_site": {},
            "dest_site": {},
            "src_netsite": {},
            "dest_netsite": {},
            "src_rcsite": {},
            "dest_rcsite": {},
            "measurement_agent": {},
        }

        class FakeIndices:
            def get_data_stream(self, name):
                self.name = name
                return {
                    "data_streams": [
                        {
                            "name": name,
                            "indices": [
                                {"index_name": ".ds-tracer-edge-observations-000001"}
                            ],
                        }
                    ]
                }

            def get_mapping(self, index):
                return {
                    index: {
                        "mappings": {
                            "properties": required,
                        }
                    }
                }

        class FakeElasticsearch:
            indices = FakeIndices()

        self.assertTrue(
            endpoint_metadata_supported(
                FakeElasticsearch(),
                "tracer-edge-observations",
            )
        )


if __name__ == "__main__":
    unittest.main()
