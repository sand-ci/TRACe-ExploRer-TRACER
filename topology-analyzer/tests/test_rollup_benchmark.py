import unittest

from tracer_topology.rollup_benchmark import _coverage


class RollupBenchmarkTests(unittest.TestCase):
    def test_coverage(self):
        counts = [50, 25, 15, 5, 5]
        result = _coverage(counts)
        self.assertEqual(result["50"], 1)
        self.assertEqual(result["75"], 2)
        self.assertEqual(result["90"], 3)
        self.assertEqual(result["95"], 4)
        self.assertEqual(result["99"], 5)

    def test_empty_coverage(self):
        result = _coverage([])
        self.assertIsNone(result["90"])


if __name__ == "__main__":
    unittest.main()
