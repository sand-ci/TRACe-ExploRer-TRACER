import unittest

from tracer_api.topology import build_nodes, select_edges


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


if __name__ == "__main__":
    unittest.main()
