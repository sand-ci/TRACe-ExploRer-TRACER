import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tracer_api import sites
from tracer_api.cric_snapshot import BUNDLE, build_snapshot, main, reduce_cric, render, snapshot_diff

SERVICES = {
    "1": {"type": "PerfSonar", "endpoint": "PS-A1.Site-A.example:443", "rcsite": "SITE-A"},
    "2": {"type": "PerfSonar", "endpoint": "ps-a2.site-a.example", "rcsite": "SITE-A"},   # latency + bandwidth
    "3": {"type": "PerfSonar", "endpoint": "ps-a2.site-a.example", "rcsite": "SITE-A"},
    "4": {"type": "PerfSonar", "endpoint": "ps-b.site-b.example", "rcsite": None},         # unassigned: skipped
    "5": {"type": "CE", "endpoint": "ce.site-c.example", "rcsite": "SITE-C"},              # not perfSONAR
    "6": "malformed",
}
RCSITES = {
    "SITE-A": {"institute": "Site A University", "description": "", "country": "United States", "extra": "x"},
    "SITE-C": {"institute": "Site C", "description": "", "country": "Germany"},
}
NOW = datetime(2026, 12, 2, 0, 53, 35, tzinfo=timezone.utc)


class ReductionTests(unittest.TestCase):
    def test_perfsonar_hosts_only_lower_cased_without_port(self):
        hosts, centres = reduce_cric(SERVICES, RCSITES)
        self.assertEqual(hosts, {"ps-a1.site-a.example": "SITE-A", "ps-a2.site-a.example": "SITE-A"})
        # Only centres that register a perfSONAR host, with their name fields only.
        self.assertEqual(centres, {"SITE-A": {"institute": "Site A University", "description": "",
                                              "country": "United States"}})

    def test_snapshot_records_provenance_and_renders_stably(self):
        snapshot = build_snapshot(SERVICES, RCSITES, generated_at=NOW)
        self.assertEqual(snapshot["source"]["generated_at"], "2026-12-02T00:53:35Z")
        self.assertEqual((snapshot["source"]["perfsonar_services"], snapshot["source"]["hosts"],
                          snapshot["source"]["sites"]), (4, 2, 1))
        reordered = dict(reversed(list(SERVICES.items())))
        self.assertEqual(render(snapshot), render(build_snapshot(reordered, RCSITES, generated_at=NOW)))

    def test_drift_report(self):
        old = {"hosts": {"a": "X", "b": "Y", "c": "Z"}, "sites": {"X": {"country": "A"}, "Y": {}, "Z": {}}}
        new = {"hosts": {"a": "X", "b": "W", "d": "Z"}, "sites": {"X": {"country": "B"}, "W": {}, "Z": {}}}
        self.assertEqual(snapshot_diff(old, new), {
            "hosts_added": {"d": "Z"}, "hosts_removed": {"c": "Z"}, "hosts_moved": {"b": ["Y", "W"]},
            "sites_added": ["W"], "sites_removed": ["Y"], "sites_changed": ["X"],
        })


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.services, self.rcsites, self.output = root / "s.json", root / "r.json", root / "bundle.json"
        self.services.write_text(json.dumps(SERVICES))
        self.rcsites.write_text(json.dumps(RCSITES))

    def test_builds_from_saved_queries_and_diff_writes_nothing(self):
        args = ["--services", str(self.services), "--rcsite", str(self.rcsites), "--output", str(self.output)]
        self.assertEqual(main(args + ["--diff"]), 0)
        self.assertFalse(self.output.exists())
        self.assertEqual(main(args), 0)
        written = json.loads(self.output.read_text())
        self.assertEqual(written["hosts"]["ps-a1.site-a.example"], "SITE-A")

    def test_empty_cric_never_replaces_the_snapshot(self):
        self.services.write_text("{}")
        self.output.write_text('{"hosts": {"keep": "ME"}, "sites": {}}')
        self.assertEqual(main(["--services", str(self.services), "--rcsite", str(self.rcsites),
                               "--output", str(self.output)]), 2)
        self.assertIn("keep", self.output.read_text())


class BundleTests(unittest.TestCase):
    def test_bundle_is_in_the_builder_layout_and_loads(self):
        raw = BUNDLE.read_text(encoding="utf-8")
        payload = json.loads(raw)
        self.assertEqual(render(payload), raw)   # regenerating it gives no spurious diff
        self.assertIn("generated_at", payload["source"])
        self.assertEqual(payload["source"]["hosts"], len(payload["hosts"]))
        loaded = sites.load_cric_bundle()
        self.assertEqual(len(loaded["hosts"]), len(payload["hosts"]))
        self.assertEqual(loaded["source"]["generated_at"], payload["source"]["generated_at"])


if __name__ == "__main__":
    unittest.main()
