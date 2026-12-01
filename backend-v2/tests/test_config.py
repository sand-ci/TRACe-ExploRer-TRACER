import os
import unittest
from unittest.mock import patch

from tracer_api.config import Settings


class ConfigTests(unittest.TestCase):
    def test_split_composite_defaults(self):
        with patch.dict(os.environ, {"TRACER_ES_URL": "https://example.invalid:9200"}, clear=True):
            settings = Settings.from_env()

        self.assertEqual(settings.topology_composite_page_size, 10000)
        self.assertEqual(settings.asn_composite_page_size, 1000)
        self.assertEqual(
            settings.health_snapshot_path,
            "/var/lib/tracer/tracer-health.json",
        )
        self.assertEqual(settings.health_snapshot_max_age_seconds, 660.0)

    def test_legacy_composite_setting_is_compatibility_fallback(self):
        with patch.dict(
            os.environ,
            {
                "TRACER_ES_URL": "https://example.invalid:9200",
                "TRACER_COMPOSITE_PAGE_SIZE": "2000",
            },
            clear=True,
        ):
            settings = Settings.from_env()

        self.assertEqual(settings.topology_composite_page_size, 2000)
        self.assertEqual(settings.asn_composite_page_size, 2000)

    def test_split_settings_override_legacy_fallback(self):
        with patch.dict(
            os.environ,
            {
                "TRACER_ES_URL": "https://example.invalid:9200",
                "TRACER_COMPOSITE_PAGE_SIZE": "2000",
                "TRACER_TOPOLOGY_COMPOSITE_PAGE_SIZE": "10000",
                "TRACER_ASN_COMPOSITE_PAGE_SIZE": "1000",
            },
            clear=True,
        ):
            settings = Settings.from_env()

        self.assertEqual(settings.topology_composite_page_size, 10000)
        self.assertEqual(settings.asn_composite_page_size, 1000)


if __name__ == "__main__":
    unittest.main()
