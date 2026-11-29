import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tracer_topology.edge_worker import (
    _lag_seconds,
    load_state,
    save_state,
    select_window,
)


class EdgeWorkerTests(unittest.TestCase):
    def test_initial_start_selects_bounded_window(self):
        state = {"version": 1, "watermark": None, "in_progress": None}
        now = datetime(2026, 11, 29, 18, 10, 0, tzinfo=timezone.utc)

        start, end = select_window(
            state,
            now=now,
            initial_start="2026-11-29T18:00:00Z",
            safety_delay_seconds=120,
            max_window_seconds=300,
        )

        self.assertEqual(start.isoformat(), "2026-11-29T18:00:00+00:00")
        self.assertEqual(end.isoformat(), "2026-11-29T18:05:00+00:00")

    def test_existing_watermark_is_used(self):
        state = {
            "version": 1,
            "watermark": "2026-11-29T18:03:00Z",
            "in_progress": None,
        }
        now = datetime(2026, 11, 29, 18, 10, 0, tzinfo=timezone.utc)

        start, end = select_window(
            state,
            now=now,
            initial_start=None,
            safety_delay_seconds=120,
            max_window_seconds=300,
        )

        self.assertEqual(start.isoformat(), "2026-11-29T18:03:00+00:00")
        self.assertEqual(end.isoformat(), "2026-11-29T18:08:00+00:00")

    def test_idle_when_watermark_reaches_safety_cutoff(self):
        state = {
            "version": 1,
            "watermark": "2026-11-29T18:08:00Z",
            "in_progress": None,
        }
        now = datetime(2026, 11, 29, 18, 10, 0, tzinfo=timezone.utc)

        result = select_window(
            state,
            now=now,
            initial_start=None,
            safety_delay_seconds=120,
            max_window_seconds=300,
        )

        self.assertIsNone(result)

    def test_in_progress_window_is_replayed_exactly(self):
        state = {
            "version": 1,
            "watermark": "2026-11-29T18:00:00Z",
            "in_progress": {
                "start": "2026-11-29T18:00:00Z",
                "end": "2026-11-29T18:05:00Z",
                "target_write_index": ".ds-tracer-edge-observations-test",
            },
        }
        now = datetime(2026, 11, 29, 18, 20, 0, tzinfo=timezone.utc)

        start, end = select_window(
            state,
            now=now,
            initial_start=None,
            safety_delay_seconds=120,
            max_window_seconds=300,
        )

        self.assertEqual(start.isoformat(), "2026-11-29T18:00:00+00:00")
        self.assertEqual(end.isoformat(), "2026-11-29T18:05:00+00:00")

    def test_state_round_trip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "state.json"
            expected = {
                "version": 1,
                "watermark": "2026-11-29T18:05:00Z",
                "in_progress": None,
            }

            save_state(path, expected)
            actual = load_state(path)

            self.assertEqual(actual, expected)

    def test_lag_seconds_is_non_negative(self):
        reference = datetime(2026, 11, 29, 19, 43, 6, tzinfo=timezone.utc)
        watermark = datetime(2026, 11, 29, 19, 40, 31, 436118, tzinfo=timezone.utc)
        self.assertEqual(_lag_seconds(reference, watermark), 154.564)
        self.assertEqual(_lag_seconds(watermark, reference), 0.0)


if __name__ == "__main__":
    unittest.main()
