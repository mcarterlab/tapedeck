import unittest

from tapedeck import redact


class Headers(unittest.TestCase):
    def test_authorization_is_masked(self):
        pairs = redact.redact_headers([("Authorization", "Bearer sk-live-123")])
        self.assertEqual(pairs, [("Authorization", redact.REDACTED)])

    def test_any_dash_key_header_is_masked(self):
        for name in ("X-Api-Key", "x-goog-key", "X-Some-Vendor-KEY"):
            pairs = redact.redact_headers([(name, "k-123")])
            self.assertEqual(pairs[0][1], redact.REDACTED, name)

    def test_proxy_authorization_is_masked(self):
        pairs = redact.redact_headers([("proxy-authorization", "Basic abc")])
        self.assertEqual(pairs[0][1], redact.REDACTED)

    def test_session_cookies_are_masked(self):
        pairs = redact.redact_headers([("Cookie", "session=abc123"), ("Set-Cookie", "sid=xyz")])
        self.assertEqual([value for _name, value in pairs], [redact.REDACTED, redact.REDACTED])

    def test_ordinary_headers_survive(self):
        pairs = redact.redact_headers([("Content-Type", "application/json"), ("X-Trace", "abc")])
        self.assertEqual(pairs, [("Content-Type", "application/json"), ("X-Trace", "abc")])

    def test_a_key_in_the_middle_of_a_name_is_not_a_dash_key(self):
        # Only trailing "-key" counts; "keyboard" is not a credential.
        pairs = redact.redact_headers([("X-Keyboard", "qwerty")])
        self.assertEqual(pairs[0][1], "qwerty")


class QueryStrings(unittest.TestCase):
    def test_key_parameter_is_masked(self):
        self.assertEqual(redact.redact_path("/v1/x?api_key=abc&model=m"), "/v1/x?api_key=REDACTED&model=m")

    def test_token_and_secret_parameters_are_masked(self):
        cleaned = redact.redact_path("/v1/x?token=1&secret=2&q=3")
        self.assertNotIn("token=1", cleaned)
        self.assertNotIn("secret=2", cleaned)
        self.assertIn("q=3", cleaned)

    def test_plain_path_is_unchanged(self):
        self.assertEqual(redact.redact_path("/v1/chat/completions"), "/v1/chat/completions")


if __name__ == "__main__":
    unittest.main()
