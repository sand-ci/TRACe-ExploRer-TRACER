import unittest

from tracer_topology.analyzer import TopologyAnalyzer, canonical_route_id


class TopologyAnalyzerTests(unittest.TestCase):
    def test_normal_edges_and_gap_are_distinct(self):
        analyzer = TopologyAnalyzer()
        analyzer.consume(
            {
                "@timestamp": "2026-11-28T21:03:25Z",
                "src": "2001:db8::100",
                "dest": "2001:db8::200",
                "hops": ["2001:db8::1", "2001:db8::2", "2001:db8::3"],
                "ttls": [1, 2, 5],
                "asns": [64500, 64500, 64501],
                "rtts": [1.0, 2.0, 10.0],
                "route-sha1": "abc",
                "destination_reached": False,
            }
        )

        self.assertEqual(analyzer.trace_count, 1)
        self.assertEqual(analyzer.hop_observation_count, 3)
        self.assertIn(("2001:db8::1", "2001:db8::2"), analyzer.edges)
        self.assertIn(("2001:db8::2", "2001:db8::3", 3), analyzer.gap_edges)
        self.assertNotIn(("2001:db8::2", "2001:db8::3"), analyzer.edges)

    def test_first_response_after_ttl_one_is_gap(self):
        analyzer = TopologyAnalyzer()
        analyzer.consume(
            {
                "src": "10.0.0.1",
                "dest": "10.0.0.4",
                "hops": ["10.0.0.3"],
                "ttls": [3],
                "asns": [64500],
                "rtts": [3.0],
                "route-sha1": "late-first-hop",
            }
        )
        self.assertIn(("10.0.0.1", "10.0.0.3", 3), analyzer.gap_edges)
        self.assertNotIn(("10.0.0.1", "10.0.0.3"), analyzer.edges)

    def test_loop_is_preserved(self):
        analyzer = TopologyAnalyzer()
        analyzer.consume(
            {
                "src": "192.0.2.10",
                "dest": "192.0.2.20",
                "hops": ["192.0.2.1", "192.0.2.2", "192.0.2.1"],
                "ttls": [1, 2, 3],
                "asns": [64500, 64500, 64500],
                "rtts": [1.0, 2.0, 3.0],
                "route-sha1": "loop",
            }
        )

        self.assertEqual(analyzer.looping_traces, 1)
        self.assertIn(("192.0.2.1", "192.0.2.2"), analyzer.edges)
        self.assertIn(("192.0.2.2", "192.0.2.1"), analyzer.edges)

    def test_canonical_route_includes_src_dest_and_ttls(self):
        one = canonical_route_id("s1", "d1", [1, 2], ["a", "b"])
        two = canonical_route_id("s1", "d1", [1, 4], ["a", "b"])
        three = canonical_route_id("s2", "d1", [1, 2], ["a", "b"])
        self.assertNotEqual(one, two)
        self.assertNotEqual(one, three)

    def test_report_coverage(self):
        analyzer = TopologyAnalyzer()
        for route, count in (("r1", 4), ("r2", 2)):
            for _ in range(count):
                analyzer.consume(
                    {
                        "src": "10.0.0.1",
                        "dest": "10.0.0.4",
                        "hops": ["10.0.0.2", "10.0.0.3"],
                        "ttls": [1, 2],
                        "asns": [64500, 64500],
                        "rtts": [1.0, 2.0],
                        "route-sha1": route,
                    }
                )

        report = analyzer.report(top_edges=5)
        self.assertEqual(report["summary"]["trace_count"], 6)
        self.assertEqual(report["summary"]["unique_observed_edges"], 2)
        self.assertEqual(report["coverage"]["observed_edges"]["50"], 1)
        self.assertEqual(report["top_edges"][0]["observations"], 6)

    def test_short_parallel_arrays_do_not_crash(self):
        analyzer = TopologyAnalyzer()
        analyzer.consume(
            {
                "src": "10.0.0.1",
                "dest": "10.0.0.4",
                "hops": ["10.0.0.2", "10.0.0.3"],
                "ttls": [1, 2],
                "asns": [64500],
                "rtts": [1.0],
                "route-sha1": "mismatch",
            }
        )
        self.assertEqual(analyzer.array_length_mismatches, 1)
        self.assertEqual(analyzer.trace_count, 1)


if __name__ == "__main__":
    unittest.main()
