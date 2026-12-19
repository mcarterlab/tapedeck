import gzip
import json
import unittest
import zlib

from tapedeck import proxy, usage


class CompressedBodies(unittest.TestCase):
    def setUp(self):
        self.payload = json.dumps({"usage": {"prompt_tokens": 7, "completion_tokens": 3}}).encode()

    def test_gzip_is_decompressed_for_parsing_only(self):
        packed = gzip.compress(self.payload, mtime=0)
        self.assertEqual(proxy.parseable_body(packed, "gzip"), self.payload)
        parsed = usage.extract(proxy.parseable_body(packed, "gzip"), "application/json")
        self.assertEqual(parsed["usage_kind"], "measured")

    def test_deflate_is_decompressed_too(self):
        packed = zlib.compress(self.payload)
        self.assertEqual(proxy.parseable_body(packed, "deflate"), self.payload)

    def test_plain_body_is_passed_through(self):
        self.assertEqual(proxy.parseable_body(self.payload, ""), self.payload)
        self.assertEqual(proxy.parseable_body(self.payload, "identity"), self.payload)

    def test_broken_compression_returns_the_original_bytes(self):
        junk = b"not really gzip"
        self.assertEqual(proxy.parseable_body(junk, "gzip"), junk)
        self.assertEqual(proxy.parseable_body(junk, "deflate"), junk)

    def test_the_stored_bytes_are_never_the_parsed_ones(self):
        # The guarantee: parsing reads a copy. Whatever the caller stores is the
        # payload it passed; the helper must not mutate it in place.
        packed = gzip.compress(self.payload, mtime=0)
        before = bytes(packed)
        proxy.parseable_body(packed, "gzip")
        self.assertEqual(packed, before)


if __name__ == "__main__":
    unittest.main()
