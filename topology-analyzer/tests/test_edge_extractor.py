import unittest

from tracer_topology.edge_extractor import iter_bulk_actions, iter_edge_observations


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


if __name__ == "__main__":
    unittest.main()
