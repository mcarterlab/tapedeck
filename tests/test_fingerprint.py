import unittest

from tapedeck import fingerprint as fp


class Canonicalisation(unittest.TestCase):
    def test_key_order_does_not_matter(self):
        a = b'{"model": "m", "messages": [{"role": "user", "content": "hi"}]}'
        b = b'{"messages": [{"content": "hi", "role": "user"}], "model": "m"}'
        self.assertEqual(fp.fingerprint("POST", "/v1/chat", a), fp.fingerprint("POST", "/v1/chat", b))

    def test_whitespace_does_not_matter(self):
        a = b'{"model":"m"}'
        b = b'{\n  "model" :  "m"\n}'
        self.assertEqual(fp.fingerprint("POST", "/v1/chat", a), fp.fingerprint("POST", "/v1/chat", b))

    def test_unicode_escaping_does_not_matter(self):
        literal = '{"content": "caf\u00e9"}'.encode("utf-8")
        escaped = b'{"content": "caf\\u00e9"}'
        self.assertEqual(
            fp.fingerprint("POST", "/v1/chat", literal), fp.fingerprint("POST", "/v1/chat", escaped)
        )

    def test_one_character_change_changes_the_key(self):
        a = b'{"content": "count to three"}'
        b = b'{"content": "count to four!"}'
        self.assertNotEqual(fp.fingerprint("POST", "/v1/chat", a), fp.fingerprint("POST", "/v1/chat", b))

    def test_path_and_method_are_part_of_the_key(self):
        body = b'{"model": "m"}'
        self.assertNotEqual(fp.fingerprint("POST", "/a", body), fp.fingerprint("POST", "/b", body))
        self.assertNotEqual(fp.fingerprint("POST", "/a", body), fp.fingerprint("GET", "/a", body))

    def test_non_json_bodies_are_keyed_by_bytes(self):
        blob = b"\x00not json\xff"
        self.assertTrue(fp.canonical_body(blob).startswith("bytes:"))
        self.assertEqual(fp.fingerprint("POST", "/x", blob), fp.fingerprint("POST", "/x", blob))
        self.assertNotEqual(fp.fingerprint("POST", "/x", blob), fp.fingerprint("POST", "/x", blob + b"."))

    def test_empty_body_is_a_valid_request(self):
        self.assertNotEqual(fp.fingerprint("GET", "/health", b""), fp.fingerprint("GET", "/ready", b""))


if __name__ == "__main__":
    unittest.main()
