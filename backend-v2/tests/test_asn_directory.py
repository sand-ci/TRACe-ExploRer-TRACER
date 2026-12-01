import unittest
from unittest.mock import MagicMock, patch

from tracer_api import asn_directory
from tracer_api.asn_directory import (
    RIPESTAT_FALLBACK_LIMIT,
    clear_asn_holder_cache,
    is_special_purpose_asn,
    lookup_asn_holders,
    lookup_asn_labels,
)


def fake_es(owners, error=None):
    es = MagicMock()
    es.options.return_value = es
    if error is not None:
        es.mget.side_effect = error
    else:
        def mget(index, ids, source):
            return {
                "docs": [
                    {"_id": i, "found": True, "_source": {"owner": owners[int(i)]}}
                    if int(i) in owners
                    else {"_id": i, "found": False}
                    for i in ids
                ]
            }
        es.mget.side_effect = mget
    return es


class AsnDirectoryTests(unittest.TestCase):
    def setUp(self):
        clear_asn_holder_cache()

    def tearDown(self):
        clear_asn_holder_cache()

    def test_ps_asns_is_the_primary_source_and_avoids_ripestat(self):
        es = fake_es({513: "CERN - CERN - European Organization for Nuclear Research, CH", 293: "ESNET - ESnet, US"})
        with patch.object(asn_directory, "_fetch_holder") as ripestat:
            labels, diag = lookup_asn_labels([513, 293, 513], es=es, index="ps_asns")
        ripestat.assert_not_called()
        self.assertEqual(list(labels), [513, 293])
        self.assertEqual(labels[513].source, "ps_asns")
        self.assertTrue(labels[293].holder.startswith("ESNET"))
        self.assertEqual(diag["ps_asns"], {"index": "ps_asns", "requested": 2, "found": 2, "error": None})
        es.mget.assert_called_once()
        self.assertEqual(es.mget.call_args.kwargs["ids"], ["513", "293"])
        self.assertEqual(es.mget.call_args.kwargs["source"], ["owner"])

    def test_public_asn_missing_from_ps_asns_falls_back_to_ripestat(self):
        es = fake_es({513: "CERN"})
        with patch.object(asn_directory, "_fetch_holder", return_value="NEW-NET Example") as ripestat:
            labels, diag = lookup_asn_labels([513, 401000], es=es)
        ripestat.assert_called_once_with(401000)
        self.assertEqual(labels[401000].holder, "NEW-NET Example")
        self.assertEqual(labels[401000].source, "ripestat")
        self.assertEqual(diag["ripestat"]["attempted"], 1)
        self.assertEqual(diag["ripestat"]["resolved"], 1)

    def test_unreadable_ps_asns_degrades_to_ripestat(self):
        es = fake_es({}, error=PermissionError("403"))
        with patch.object(asn_directory, "_fetch_holder", side_effect=lambda asn: f"HOLDER-{asn}"):
            labels, diag = lookup_asn_labels([513, 293], es=es)
        self.assertEqual(diag["ps_asns"]["error"], "PermissionError")
        self.assertEqual({label.source for label in labels.values()}, {"ripestat"})

    def test_special_purpose_asns_are_never_sent_to_ripestat(self):
        for asn in (0, 23456, 64500, 64512, 65535, 4200000000, 4294967295):
            self.assertTrue(is_special_purpose_asn(asn), asn)
        self.assertFalse(is_special_purpose_asn(513))
        es = fake_es({})
        with patch.object(asn_directory, "_fetch_holder") as ripestat:
            labels, diag = lookup_asn_labels([64512, 4200000001], es=es)
        ripestat.assert_not_called()
        self.assertEqual({label.source for label in labels.values()}, {"unresolved"})
        self.assertEqual(diag["ripestat"]["skipped_special_purpose"], 2)

    def test_ripestat_fallback_is_bounded_per_request_and_deferred_asns_are_not_cached(self):
        missing = list(range(300000, 300000 + RIPESTAT_FALLBACK_LIMIT + 2))
        es = fake_es({})
        with patch.object(asn_directory, "_fetch_holder", side_effect=lambda asn: f"H{asn}") as ripestat:
            labels, diag = lookup_asn_labels(missing, es=es)
            self.assertEqual(ripestat.call_count, RIPESTAT_FALLBACK_LIMIT)
            self.assertEqual(diag["ripestat"]["deferred"], 2)
            deferred = missing[-2:]
            self.assertTrue(all(labels[asn].holder is None for asn in deferred))
            # A later request resolves the deferred ASNs from its own budget.
            later, _ = lookup_asn_labels(deferred, es=es)
        self.assertEqual([later[asn].holder for asn in deferred], [f"H{asn}" for asn in deferred])

    def test_results_are_cached(self):
        es = fake_es({513: "CERN"})
        lookup_asn_labels([513], es=es)
        labels, diag = lookup_asn_labels([513], es=es)
        self.assertEqual(es.mget.call_count, 1)
        self.assertEqual(diag["cache_hits"], 1)
        self.assertEqual(labels[513].holder, "CERN")

    def test_ripestat_failure_is_cached_with_failure_ttl(self):
        es = fake_es({})
        with patch.object(asn_directory, "_fetch_holder", side_effect=TimeoutError("slow")), patch.object(
            asn_directory.time, "monotonic", return_value=1000.0
        ):
            labels, _ = lookup_asn_labels([401001], es=es)
        self.assertEqual(labels[401001], asn_directory.AsnLabel(None, "unresolved"))
        expiry, _ = asn_directory._cache[401001]
        self.assertEqual(expiry, 1000.0 + asn_directory.ASN_LABEL_FAILURE_TTL_SECONDS)

    def test_holders_wrapper_and_no_es_client(self):
        with patch.object(asn_directory, "_fetch_holder", return_value="ONLY-RIPE"):
            self.assertEqual(lookup_asn_holders([401002]), {401002: "ONLY-RIPE"})


if __name__ == "__main__":
    unittest.main()
