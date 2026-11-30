import unittest

from tracer_api.composite_benchmark import _case_order, _summaries, DEFAULT_CASES


class CompositeBenchmarkTests(unittest.TestCase):
    def test_case_order_rotates_between_rounds(self):
        first = [case[0] for case in _case_order(1, DEFAULT_CASES)]
        second = [case[0] for case in _case_order(2, DEFAULT_CASES)]
        third = [case[0] for case in _case_order(3, DEFAULT_CASES)]

        self.assertEqual(first[0], "router-90")
        self.assertNotEqual(first, second)
        self.assertNotEqual(second, third)
        self.assertEqual(set(first), set(second))
        self.assertEqual(set(first), set(third))

    def test_summary_groups_case_and_page_size(self):
        rows = [
            {
                "case": "gaps-90",
                "page_size": 1000,
                "elapsed_seconds": 10.0,
                "elasticsearch_took_ms": 9000,
                "composite_pages": 14,
            },
            {
                "case": "gaps-90",
                "page_size": 1000,
                "elapsed_seconds": 2.0,
                "elasticsearch_took_ms": 1500,
                "composite_pages": 14,
            },
            {
                "case": "gaps-90",
                "page_size": 5000,
                "elapsed_seconds": 1.0,
                "elasticsearch_took_ms": 700,
                "composite_pages": 3,
            },
        ]

        summary = _summaries(rows)
        one_k = next(row for row in summary if row["page_size"] == 1000)
        five_k = next(row for row in summary if row["page_size"] == 5000)

        self.assertEqual(one_k["rounds"], 2)
        self.assertEqual(one_k["elapsed_seconds"]["median"], 6.0)
        self.assertEqual(one_k["elasticsearch_took_ms"]["median"], 5250)
        self.assertEqual(one_k["composite_pages"]["median"], 14)
        self.assertEqual(five_k["composite_pages"]["median"], 3)


if __name__ == "__main__":
    unittest.main()
