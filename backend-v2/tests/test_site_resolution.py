import unittest
from unittest.mock import patch

try:
    from site_fixtures import (
        A1, A2_V6, B1, B1_V6, FALLBACK_HOST_IP, FALLBACK_IP, RAW_RC_IP, X_IP, override, site_world,
    )
except ImportError:  # pragma: no cover
    from tests.site_fixtures import (
        A1, A2_V6, B1, B1_V6, FALLBACK_HOST_IP, FALLBACK_IP, RAW_RC_IP, X_IP, override, site_world,
    )

from tracer_api.query_filters import empty_endpoint_selection, endpoint_filters
from tracer_api.site_resolution import resolve_site


def resolve(es, site_id, direction="source", **kwargs):
    return resolve_site(es, index="obs", start="now-24h", end="now", site_id=site_id, direction=direction, **kwargs)


class SiteResolutionTests(unittest.TestCase):
    def test_cric_site_resolves_all_endpoints_including_mixed_case_ipv6_host(self):
        with site_world() as es:
            result = resolve(es, "SITE-A")
        self.assertTrue(result["resolved"])
        self.assertEqual(sorted(result["ips"]), sorted([A1, A2_V6]))
        self.assertEqual(result["identity_source"], "cric_host")
        self.assertEqual(result["site_name"], "Site A University, United States")
        self.assertEqual(result["address_families"], ["ipv4", "ipv6"])

    def test_endpoints_expose_stored_and_canonical_ip_spellings(self):
        from tracer_api.site_resolution import resolution_summary

        with site_world() as es:
            result = resolution_summary(resolve(es, "SITE-A"))
        v6 = next(row for row in result["endpoints"] if row["ip"] == A2_V6)
        self.assertEqual(v6["ip_canonical"], "2001:db8::a2")
        self.assertIn(A2_V6, result["ips"])  # stored spelling stays usable as an exact filter
        self.assertIn("2001:db8::a2", result["ips_canonical"])

    def test_historical_metadata_less_observations_are_recovered_by_ip(self):
        with site_world() as es:
            result = resolve(es, "SITE-A")
        a1 = next(row for row in result["endpoints"] if row["ip"] == A1)
        # 10 metadata-bearing traces + 1 trace written before metadata existed.
        self.assertEqual(a1["trace_count"], 11)
        self.assertTrue(a1["historical_null_metadata"])
        self.assertEqual(a1["raw"], {"site": "SITE-A", "netsite": "SITE-A_NET", "rcsite": "SITE-A"})

    def test_raw_rcsite_claim_is_excluded_when_merged_identity_differs(self):
        with site_world() as es:
            result = resolve(es, "SITE-A")
        self.assertNotIn(X_IP, result["ips"])
        excluded = result["diagnostics"]["excluded_candidates"]
        self.assertIn({"ip": X_IP, "site_id": "SITE-X", "identity_source": "cric_host"}, excluded)

    def test_host_fallback_site_is_selectable(self):
        with site_world() as es:
            result = resolve(es, "psonar9.lab.example")
        self.assertEqual(result["ips"], [FALLBACK_HOST_IP])
        self.assertEqual(result["identity_source"], "host")

    def test_ip_fallback_site_is_selectable(self):
        with site_world() as es:
            result = resolve(es, FALLBACK_IP)
        self.assertEqual(result["ips"], [FALLBACK_IP])
        self.assertEqual(result["identity_source"], "ip")

    def test_ip_with_metadata_is_not_resolvable_as_ip_identity(self):
        # A1 has a CRIC identity; /sites lists it as SITE-A, never as an IP site.
        with site_world() as es:
            result = resolve(es, A1)
        self.assertFalse(result["resolved"])
        self.assertEqual(result["ips"], [])

    def test_raw_rcsite_site_and_destination_direction(self):
        with site_world() as es:
            raw = resolve(es, "RAW-RC")
            dest = resolve(es, "SITE-B", direction="destination")
        self.assertEqual(raw["ips"], [RAW_RC_IP])
        self.assertEqual(raw["identity_source"], "raw_rcsite")
        self.assertEqual(sorted(dest["ips"]), sorted([B1, B1_V6]))

    def test_override_site_is_resolvable_with_override_provenance(self):
        overrides = {"hosts": {"psonar9.lab.example": override("LAB-SITE", site_name="Example Lab")}, "ips": {},
                     "status": "loaded", "error": None}
        with site_world(overrides=overrides) as es:
            result = resolve(es, "LAB-SITE")
            fallback = resolve(es, "psonar9.lab.example")
        self.assertEqual(result["ips"], [FALLBACK_HOST_IP])
        self.assertEqual(result["identity_source"], "override")
        self.assertEqual(result["site_name"], "Example Lab")
        self.assertEqual(result["endpoints"][0]["override"]["reviewed_by"], "test reviewer")
        self.assertFalse(fallback["resolved"], "an overridden host no longer resolves as a host fallback")

    def test_unknown_site_is_unresolved_not_an_error(self):
        with site_world() as es:
            result = resolve(es, "NO-SUCH-SITE")
        self.assertFalse(result["resolved"])
        self.assertEqual(result["ips"], [])
        self.assertIsNone(result["identity_source"])

    def test_address_family_filter_is_applied(self):
        with site_world() as es:
            result = resolve(es, "SITE-A", ipv6=True)
        self.assertEqual(result["ips"], [A2_V6])

    def test_resolution_is_cached_per_window(self):
        with site_world() as es:
            first = resolve(es, "SITE-A")
            calls = len(es.calls)
            second = resolve(es, "SITE-A")
            self.assertEqual(len(es.calls), calls)
            resolve_site(es, index="obs", start="now-1h", end="now", site_id="SITE-A", direction="source")
            self.assertGreater(len(es.calls), calls)
        self.assertFalse(first["cache"]["hit"])
        self.assertTrue(second["cache"]["hit"])

    def test_candidate_scan_truncation_is_reported(self):
        with site_world() as es, patch("tracer_api.site_resolution.RESOLUTION_SCAN_LIMIT", 1):
            result = resolve(es, "SITE-A", use_cache=False)
        self.assertTrue(result["diagnostics"]["candidate_scan_truncated"])
        self.assertTrue(result["diagnostics"]["scan_truncated"])

    def test_empty_site_id_is_rejected(self):
        with site_world() as es, self.assertRaises(ValueError):
            resolve(es, "  ")


class EndpointFilterTests(unittest.TestCase):
    def test_explicit_ip_keeps_term_and_resolved_sets_use_terms(self):
        self.assertEqual(endpoint_filters(src="192.0.2.1"), [{"term": {"src": "192.0.2.1"}}])
        self.assertEqual(
            endpoint_filters(src_ips=["b", "a", "a"], dest_ips=["c"]),
            [{"terms": {"src": ["a", "b"]}}, {"terms": {"dest": ["c"]}}],
        )

    def test_both_forms_on_one_side_are_rejected(self):
        with self.assertRaises(ValueError):
            endpoint_filters(src="192.0.2.1", src_ips=["192.0.2.1"])
        with self.assertRaises(ValueError):
            endpoint_filters(dest="192.0.2.1", dest_ips=["192.0.2.1"])

    def test_empty_resolved_set_is_detected(self):
        self.assertTrue(empty_endpoint_selection([], None))
        self.assertTrue(empty_endpoint_selection(None, []))
        self.assertFalse(empty_endpoint_selection(None, None))
        self.assertFalse(empty_endpoint_selection(["a"], ["b"]))


if __name__ == "__main__":
    unittest.main()
