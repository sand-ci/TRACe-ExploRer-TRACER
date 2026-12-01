import unittest
from unittest.mock import MagicMock

from tracer_api.endpoint_identity_profile import (
    _relationship_stats,
    summarize_profiles,
)


class EndpointIdentityProfileTests(unittest.TestCase):
    def test_relationship_stats_detects_many_to_many_aliases(self):
        profiles = [
            {"host": "ps-a.example", "site": "SITE-A", "documents": 10},
            {"host": "ps-a.example", "site": "SITE-A-ALT", "documents": 5},
            {"host": "ps-b.example", "site": "SITE-A", "documents": 7},
        ]

        result = _relationship_stats(profiles, "host", "site")

        self.assertEqual(result["left_values"], 2)
        self.assertEqual(result["right_values"], 2)
        self.assertEqual(result["left_with_multiple_right_values"], 1)
        self.assertEqual(result["right_with_multiple_left_values"], 1)
        self.assertEqual(result["max_right_values_per_left"], 2)
        self.assertEqual(result["max_left_values_per_right"], 2)

    def test_profile_summary_reports_ip_alias_collisions(self):
        profiles = [
            {
                "ip": "192.0.2.1",
                "host": "ps-a.example",
                "site": "SITE-A",
                "netsite": "NET-A",
                "rcsite": "RC-A",
                "documents": 10,
            },
            {
                "ip": "192.0.2.1",
                "host": "ps-a2.example",
                "site": "SITE-A",
                "netsite": "NET-A",
                "rcsite": "RC-A",
                "documents": 4,
            },
            {
                "ip": "192.0.2.2",
                "host": "ps-b.example",
                "site": "SITE-B",
                "netsite": "NET-B",
                "rcsite": "RC-B",
                "documents": 8,
            },
        ]

        summary = summarize_profiles(profiles)

        self.assertEqual(summary["profiles_scanned"], 3)
        self.assertEqual(summary["documents_in_scanned_profiles"], 22)
        self.assertEqual(summary["unique_ips_in_scanned_profiles"], 2)
        self.assertEqual(
            summary["ip_alias_collisions"]["host"]["ips_with_multiple_values"],
            1,
        )
        self.assertEqual(
            summary["ip_alias_collisions"]["host"]["max_values_per_ip"],
            2,
        )
        self.assertEqual(
            summary["ip_alias_collisions"]["site"]["ips_with_multiple_values"],
            0,
        )

    def test_sample_profiles_are_sorted_by_document_count(self):
        profiles = [
            {"ip": "192.0.2.1", "documents": 1},
            {"ip": "192.0.2.2", "documents": 100},
            {"ip": "192.0.2.3", "documents": 10},
        ]

        summary = summarize_profiles(profiles)

        self.assertEqual(
            [row["ip"] for row in summary["sample_profiles"]],
            ["192.0.2.2", "192.0.2.3", "192.0.2.1"],
        )


if __name__ == "__main__":
    unittest.main()
