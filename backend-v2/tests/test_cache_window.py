import unittest
from datetime import datetime, timedelta, timezone

from tracer_api.ttl_cache import TTLCache
from tracer_api.window import parse_time, resolve_window, retention_status


class TTLCacheTests(unittest.TestCase):
    def test_expiry_and_lru_bound(self):
        clock = [0.0]
        cache = TTLCache(ttl_seconds=10, max_entries=2, clock=lambda: clock[0])
        cache.put("a", 1)
        cache.put("b", 2)
        self.assertEqual(cache.get("a"), (1, 0.0))
        cache.put("c", 3)  # evicts least recently used ("b")
        self.assertEqual(cache.get("b"), (None, None))
        clock[0] = 11.0
        self.assertEqual(cache.get("a"), (None, None))

    def test_get_or_compute_reports_hits(self):
        cache = TTLCache(ttl_seconds=60, max_entries=4)
        calls = []
        value, info = cache.get_or_compute("k", lambda: calls.append(1) or "v")
        again, info2 = cache.get_or_compute("k", lambda: calls.append(1) or "other")
        self.assertEqual((value, again, len(calls)), ("v", "v", 1))
        self.assertFalse(info["hit"])
        self.assertTrue(info2["hit"])

    def test_invalid_configuration(self):
        with self.assertRaises(ValueError):
            TTLCache(ttl_seconds=0, max_entries=1)
        with self.assertRaises(ValueError):
            TTLCache(ttl_seconds=1, max_entries=0)


class WindowTests(unittest.TestCase):
    NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def test_relative_and_iso_forms(self):
        self.assertEqual(parse_time("now", now=self.NOW), self.NOW)
        self.assertEqual(parse_time("now-24h", now=self.NOW), self.NOW - timedelta(hours=24))
        self.assertEqual(parse_time("now-15m", now=self.NOW), self.NOW - timedelta(minutes=15))
        self.assertEqual(parse_time("now-2d", now=self.NOW), self.NOW - timedelta(days=2))
        self.assertEqual(
            parse_time("2026-12-01T10:00:00.000Z", now=self.NOW),
            datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        )

    def test_nanosecond_timestamps_are_truncated_not_dropped(self):
        parsed = parse_time("2026-11-30T16:17:43.852100431Z", now=self.NOW)
        self.assertEqual(parsed, datetime(2026, 11, 30, 16, 17, 43, 852100, tzinfo=timezone.utc))
        self.assertEqual(
            parse_time("2026-11-30T16:17:43.8Z", now=self.NOW),
            datetime(2026, 11, 30, 16, 17, 43, 800000, tzinfo=timezone.utc),
        )

    def test_unsupported_date_math_is_not_guessed(self):
        self.assertIsNone(parse_time("now-1d/d", now=self.NOW))
        self.assertIsNone(parse_time("now-1M", now=self.NOW))
        self.assertIsNone(resolve_window("now", "now-1h", now=self.NOW))

    def test_retention_status(self):
        inside = retention_status("now-24h", "now", now=self.NOW)
        outside = retention_status("now-3d", "now", now=self.NOW)
        unknown = retention_status("now-1d/d", "now", now=self.NOW)
        self.assertFalse(inside["exceeds_retention"])
        self.assertTrue(outside["exceeds_retention"])
        self.assertIsNone(unknown["exceeds_retention"])


if __name__ == "__main__":
    unittest.main()
