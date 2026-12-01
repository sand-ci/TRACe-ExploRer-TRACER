import unittest

from tracer_topology.stream import SOURCE_FIELDS


class StreamSourceFieldsTests(unittest.TestCase):
    def test_endpoint_identity_fields_are_requested_from_raw_traces(self):
        expected = {
            "src_host",
            "dest_host",
            "src_site",
            "dest_site",
            "src_netsite",
            "dest_netsite",
            "src_rcsite",
            "dest_rcsite",
            "MA",
        }
        self.assertTrue(expected.issubset(set(SOURCE_FIELDS)))


if __name__ == "__main__":
    unittest.main()
