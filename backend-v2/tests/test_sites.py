import json
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

try:
    from site_fixtures import A1, A2_V6, CRIC, FALLBACK_HOST_IP, FALLBACK_IP, override, site_world
except ImportError:  # pragma: no cover
    from tests.site_fixtures import A1, A2_V6, CRIC, FALLBACK_HOST_IP, FALLBACK_IP, override, site_world

from tracer_api.config import Settings
from tracer_api.main import app
from tracer_api.sites import (
    OVERRIDE_BUNDLE,
    OverrideError,
    ip_spellings,
    load_override_bundle,
    normalize_endpoint_site,
    query_sites,
    site_candidate_filter,
    validate_override_payload,
)


EMPTY_CRIC = {"hosts": {}, "sites": {}, "source": {}}
NO_OVERRIDES = {"hosts": {}, "ips": {}, "status": "loaded", "error": None}


def profile(**fields):
    base = {"ip": None, "host": None, "site": None, "netsite": None, "rcsite": None}
    base.update(fields)
    return base


class SiteIdentityTests(unittest.TestCase):
    def test_cric_host_mapping_wins_and_exposes_raw_conflict(self):
        identity = normalize_endpoint_site(
            profile(ip="192.0.2.10", host="ps-a1.site-a.example", site="LEGACY-A", netsite="NET-A", rcsite="RC-OLD"),
            cric=CRIC,
            overrides=NO_OVERRIDES,
        )
        self.assertEqual(identity["site_id"], "SITE-A")
        self.assertEqual(identity["site_name"], "Site A University, United States")
        self.assertEqual(identity["identity_source"], "cric_host")
        self.assertEqual(identity["raw_rcsite"], "RC-OLD")
        self.assertTrue(identity["identity_conflict"])

    def test_cric_host_lookup_is_case_insensitive(self):
        identity = normalize_endpoint_site(
            profile(ip=A2_V6, host="PS-A2.site-a.example"), cric=CRIC, overrides=NO_OVERRIDES
        )
        self.assertEqual(identity["site_id"], "SITE-A")
        self.assertEqual(identity["address_family"], "ipv6")

    def test_each_fallback_identity_source_in_precedence_order(self):
        cases = [
            (profile(ip="192.0.2.1", host="h.example", site="S", netsite="N", rcsite="RC"), "RC", "raw_rcsite"),
            (profile(ip="192.0.2.1", host="h.example", site="S", netsite="N"), "N", "raw_netsite"),
            (profile(ip="192.0.2.1", host="h.example", site="S"), "S", "raw_site"),
            (profile(ip="192.0.2.1", host="Mixed.Example"), "mixed.example", "host"),
            (profile(ip="192.0.2.1"), "192.0.2.1", "ip"),
        ]
        for prof, site_id, source in cases:
            with self.subTest(source=source):
                identity = normalize_endpoint_site(prof, cric=EMPTY_CRIC, overrides=NO_OVERRIDES)
                self.assertEqual(identity["site_id"], site_id)
                self.assertEqual(identity["identity_source"], source)
                self.assertIsNone(identity["override"])
                self.assertFalse(identity["identity_conflict"])

    def test_profile_without_identity_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_endpoint_site(profile(), cric=EMPTY_CRIC, overrides=NO_OVERRIDES)

    def test_host_override_has_distinct_provenance_and_keeps_raw_evidence(self):
        overrides = {"hosts": {"psonar9.lab.example": override("LAB-SITE", site_name="Example Lab")}, "ips": {}}
        identity = normalize_endpoint_site(
            profile(ip=FALLBACK_HOST_IP, host="psonar9.lab.example", netsite="LAB_NET", rcsite="LAB-OLD"),
            cric=EMPTY_CRIC,
            overrides=overrides,
        )
        self.assertEqual(identity["site_id"], "LAB-SITE")
        self.assertEqual(identity["site_name"], "Example Lab")
        self.assertEqual(identity["identity_source"], "override")
        self.assertEqual(identity["override"]["matched_on"], "host")
        self.assertEqual(identity["override"]["reviewed_by"], "test reviewer")
        self.assertTrue(identity["override"]["applied"])
        self.assertEqual(identity["netsite"], "LAB_NET")
        self.assertEqual(identity["raw_rcsite"], "LAB-OLD")
        self.assertTrue(identity["identity_conflict"])

    def test_ip_override_matches_any_spelling_of_the_address(self):
        overrides = {"hosts": {}, "ips": {"2001:db8::a2": override("V6-SITE")}}
        identity = normalize_endpoint_site(profile(ip=A2_V6), cric=EMPTY_CRIC, overrides=overrides)
        self.assertEqual(identity["identity_source"], "override")
        self.assertEqual(identity["override"]["matched_on"], "ip")

    def test_cric_remains_authoritative_over_override(self):
        overrides = {"hosts": {"ps-a1.site-a.example": override("OTHER")}, "ips": {}}
        identity = normalize_endpoint_site(
            profile(ip=A1, host="ps-a1.site-a.example"), cric=CRIC, overrides=overrides
        )
        self.assertEqual(identity["site_id"], "SITE-A")
        self.assertEqual(identity["identity_source"], "cric_host")
        self.assertFalse(identity["override"]["applied"])


class OverrideValidationTests(unittest.TestCase):
    def entry(self, **changes):
        value = {"site_id": "S", "reason": "r", "reviewed_by": "x", "reviewed_at": "2026-12-01"}
        value.update(changes)
        return value

    def test_bundled_override_file_is_valid_and_every_entry_is_reviewed(self):
        # A malformed bundle disables every override, so the committed file must load.
        load_override_bundle.cache_clear()
        bundle = load_override_bundle()
        self.assertEqual(bundle["status"], "loaded", bundle.get("error"))
        payload = json.loads(OVERRIDE_BUNDLE.read_text(encoding="utf-8"))
        self.assertEqual(len(bundle["hosts"]), len(payload["hosts"]))
        self.assertEqual(len(bundle["ips"]), len(payload["ips"]))
        from tracer_api.sites import load_cric_bundle

        cric_hosts = load_cric_bundle()["hosts"]
        for host, entry in {**bundle["hosts"], **bundle["ips"]}.items():
            with self.subTest(entry=host):
                for field in ("site_id", "reason", "reviewed_by", "reviewed_at"):
                    self.assertTrue(entry[field])
                # CRIC wins over an override, so an entry CRIC already maps would never apply.
                self.assertNotIn(host, cric_hosts)

    def test_patterns_and_suffixes_are_rejected(self):
        for key in ("*.fnal.gov", ".fnal.gov", "fnal.gov*", "PSONAR9.FNAL.GOV", "fnal"):
            with self.subTest(key=key), self.assertRaises(OverrideError):
                validate_override_payload({"version": 1, "hosts": {key: self.entry()}, "ips": {}})

    def test_ip_ranges_and_duplicate_spellings_are_rejected(self):
        with self.assertRaises(OverrideError):
            validate_override_payload({"version": 1, "hosts": {}, "ips": {"192.0.2.0/24": self.entry()}})
        with self.assertRaises(OverrideError):
            validate_override_payload(
                {"version": 1, "hosts": {}, "ips": {"2001:db8::1": self.entry(), "2001:db8:0:0:0:0:0:1": self.entry()}}
            )

    def test_review_metadata_is_required(self):
        for missing in ("site_id", "reason", "reviewed_by", "reviewed_at"):
            with self.subTest(missing=missing), self.assertRaises(OverrideError):
                validate_override_payload(
                    {"version": 1, "hosts": {"ps.example.org": self.entry(**{missing: ""})}, "ips": {}}
                )
        with self.assertRaises(OverrideError):
            validate_override_payload(
                {"version": 1, "hosts": {"ps.example.org": self.entry(reviewed_at="Dec 1")}, "ips": {}}
            )

    def test_valid_payload_is_normalized(self):
        result = validate_override_payload(
            {"version": 1, "hosts": {"ps.example.org": self.entry()}, "ips": {"2001:DB8:0:0:0:0:0:1": self.entry()}}
        )
        self.assertIn("ps.example.org", result["hosts"])
        self.assertIn("2001:db8::1", result["ips"])


class CandidateFilterTests(unittest.TestCase):
    def test_ip_spellings_cover_producer_form(self):
        self.assertIn("2001:db8:0:0:0:0:0:a2", ip_spellings("2001:db8::a2"))
        self.assertIn("2001:db8::a2", ip_spellings("2001:db8:0:0:0:0:0:a2"))

    def test_candidate_filter_covers_every_identity_source(self):
        with patch("tracer_api.sites.load_cric_bundle", return_value=CRIC), patch(
            "tracer_api.sites.load_override_bundle", return_value=NO_OVERRIDES
        ):
            should = site_candidate_filter("source", "SITE-A")["bool"]["should"]
            ip_should = site_candidate_filter("destination", FALLBACK_IP)["bool"]["should"]

        self.assertIn({"term": {"src_rcsite": "SITE-A"}}, should)
        self.assertIn({"term": {"src_netsite": "SITE-A"}}, should)
        self.assertIn({"term": {"src_site": "SITE-A"}}, should)
        self.assertIn({"term": {"src_host": {"value": "ps-a1.site-a.example", "case_insensitive": True}}}, should)
        self.assertIn({"term": {"src_host": {"value": "SITE-A", "case_insensitive": True}}}, should)
        self.assertIn({"terms": {"dest": [FALLBACK_IP]}}, ip_should)


class SiteDirectoryTests(unittest.TestCase):
    def test_directory_merges_directions_and_historical_metadata_by_ip(self):
        with site_world() as es:
            result = query_sites(es, index="obs", start="now-2h", end="now", limit=50)

        by_id = {row["site_id"]: row for row in result["sites"]}
        site_a = by_id["SITE-A"]
        # 10 metadata traces + 1 historical metadata-less trace from A1, + 1 IPv6 trace from A2.
        self.assertEqual(site_a["source_trace_count"], 12)
        self.assertEqual(site_a["source_endpoints"], 2)
        self.assertEqual(site_a["identity_source"], "cric_host")
        self.assertNotIn(A1, by_id, "historical IP-only observations must merge into the site")
        self.assertEqual(by_id["psonar9.lab.example"]["identity_source"], "host")
        self.assertEqual(by_id[FALLBACK_IP]["identity_source"], "ip")
        self.assertEqual(by_id["RAW-RC"]["identity_source"], "raw_rcsite")
        self.assertEqual(by_id["SITE-X"]["identity_source"], "cric_host")
        self.assertEqual(by_id["SITE-B"]["destination_trace_count"], 16)
        self.assertFalse(result["diagnostics"]["scan_truncated"])
        self.assertEqual(result["diagnostics"]["matched_sites"], len(by_id))
        self.assertFalse(result["diagnostics"]["limit_truncated"])
        self.assertEqual(result["override_source"]["status"], "loaded")

    def test_directory_is_cached_and_q_is_applied_after_cache(self):
        with site_world() as es:
            first = query_sites(es, index="obs", start="now-2h", end="now", limit=50)
            calls = len(es.calls)
            second = query_sites(es, index="obs", start="now-2h", end="now", q="psonar9", limit=50)
            self.assertEqual(len(es.calls), calls)

        self.assertFalse(first["cache"]["hit"])
        self.assertTrue(second["cache"]["hit"])
        self.assertEqual([row["site_id"] for row in second["sites"]], ["psonar9.lab.example"])

    def test_limit_truncation_is_reported(self):
        with site_world() as es:
            result = query_sites(es, index="obs", start="now-2h", end="now", limit=2)
        self.assertEqual(len(result["sites"]), 2)
        self.assertTrue(result["diagnostics"]["limit_truncated"])
        self.assertGreater(result["diagnostics"]["matched_sites"], 2)

    def test_profile_scan_truncation_is_reported(self):
        with site_world() as es, patch("tracer_api.sites.DIRECTORY_SCAN_LIMIT", 2):
            from tracer_api.sites import build_site_directory

            result = build_site_directory(es, index="obs", start="now-2h", end="now", scan_limit=2)
        self.assertTrue(result["diagnostics"]["source_scan_truncated"])
        self.assertTrue(result["diagnostics"]["scan_truncated"])

    def test_scans_only_first_relationship_documents(self):
        with site_world() as es:
            query_sites(es, index="obs", start="now-2h", end="now", limit=10)
        for call in es.calls:
            self.assertIn({"term": {"from_ttl": 0}}, call["query"]["bool"]["filter"])


class SiteApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.settings = Settings(
            es_url="https://example.invalid:9200",
            es_index_raw="ps_trace-*",
            es_index_edges="tracer-edge-observations",
            es_index_rollup="tracer-edges-1m",
        )

    def test_sites_api_defaults_to_recent_directory_window(self):
        with site_world() as es, patch("tracer_api.main.es_client", return_value=es), patch(
            "tracer_api.main.settings", return_value=self.settings
        ):
            response = self.client.get("/api/v2/sites", params={"limit": 500})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["window"]["start"], "now-2h")
        self.assertIn("override", body["semantics"]["site_id_precedence"])
        self.assertEqual(body["semantics"]["site_id_precedence"][:2], ["cric_host", "override"])
        self.assertIn("cache", body)
        self.assertIn("override_source", body)
        self.assertEqual(body["retention"]["retention_hours"], 48)
        self.assertEqual(body["summary"]["matched_sites"], body["summary"]["returned_sites"])

    def test_sites_api_bounds_limit(self):
        response = self.client.get("/api/v2/sites", params={"limit": 501})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
