import json
import os
import shutil
import tempfile
import unittest

from tapedeck import cassette as cassette_mod
from tapedeck import fingerprint as fp

SECRET = "sk-cassette-SECRET"


def add_exchange(store, index, model="qwen3.5:9b-64k", ts="2026-12-19T00:00:00Z", session="s1"):
    body = json.dumps({"i": index}).encode()
    key = fp.fingerprint("POST", "/v1/chat/completions", body)
    store.add(
        fingerprint=key,
        ts=ts,
        method="POST",
        path="/v1/chat/completions",
        request_headers=[("Authorization", "Bearer " + SECRET), ("Content-Type", "application/json")],
        request_body=body,
        response_headers=[("Content-Type", "application/json")],
        response_body=json.dumps({"ok": True, "i": index}, sort_keys=True).encode(),
        status=200,
        model=model,
        tokens_in=10,
        tokens_out=5,
        usage_kind="measured",
        cost_usd=0.0,
        cost_kind="measured",
        session=session,
    )
    return key


class CassetteOnDisk(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="tapedeck-test-")
        self.path = os.path.join(self.root, "cassette")
        self.store = cassette_mod.Cassette(self.path, create=True, label="unit", upstream="http://x")

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_meta_is_written(self):
        meta = self.store.meta()
        self.assertEqual(meta["tool"], "tapedeck")
        self.assertEqual(meta["label"], "unit")

    def test_a_recorded_request_is_found(self):
        key = add_exchange(self.store, 1)
        row = self.store.lookup(key)
        self.assertIsNotNone(row)
        self.assertEqual(row["tokens_in"], 10)
        self.assertEqual(self.store.body(row), b'{"i": 1, "ok": true}')

    def test_credentials_never_reach_the_request_file(self):
        add_exchange(self.store, 1)
        for directory, _dirs, names in os.walk(self.path):
            for name in names:
                with open(os.path.join(directory, name), "rb") as fh:
                    self.assertNotIn(SECRET.encode(), fh.read(), name)
        record = self.store.request_record(self.store.rows()[0]["fingerprint"])
        headers = dict(record["headers"])
        self.assertEqual(headers["Authorization"], "REDACTED")

    def test_re_recording_the_same_request_replaces_it(self):
        key = add_exchange(self.store, 1)
        add_exchange(self.store, 1)
        self.assertEqual(len(self.store.rows()), 1)
        self.assertIsNotNone(self.store.lookup(key))

    def test_missing_cassette_is_an_error(self):
        with self.assertRaises(cassette_mod.CassetteError):
            cassette_mod.Cassette(os.path.join(self.root, "nope"))

    def test_nearest_names_the_closest_request(self):
        add_exchange(self.store, 1)
        add_exchange(self.store, 2)
        wanted = json.dumps({"i": 3}).encode()
        near = self.store.nearest("POST", "/v1/chat/completions", wanted)
        self.assertTrue(near)
        self.assertLessEqual(near[0]["similarity"], 1.0)
        self.assertIn("i", near[0]["preview"])


if __name__ == "__main__":
    unittest.main()
