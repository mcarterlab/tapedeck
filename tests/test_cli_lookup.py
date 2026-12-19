"""The miss rule at the command line: a hit exits 0, a miss exits non-zero and names near misses."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from tapedeck import cassette as cassette_mod
from tapedeck import cli
from tapedeck import fingerprint as fp


def _record(store, text, model="qwen3.5:9b-64k"):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": text}]}).encode()
    key = fp.fingerprint("POST", "/v1/chat/completions", body)
    store.add(
        fingerprint=key,
        ts="2026-12-19T00:00:00Z",
        method="POST",
        path="/v1/chat/completions",
        request_headers=[("Authorization", "Bearer secret")],
        request_body=body,
        response_headers=[("Content-Type", "application/json")],
        response_body=b'{"ok": true}',
        status=200,
    )
    return body


class CliLookup(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="tapdeck-cli-")
        self.cassette_dir = os.path.join(self.root, "cassette")
        store = cassette_mod.Cassette(self.cassette_dir, create=True)
        self.hit_body = _record(store, "count to three")
        store.close()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_hit_exits_zero(self):
        code, out = self._lookup(self.hit_body)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["hit"])

    def test_miss_exits_one_and_names_near_misses(self):
        code, out = self._lookup(b'{"model": "qwen3.5:9b-64k", "messages": [{"role": "user", "content": "something else"}]}')
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertFalse(payload["hit"])
        self.assertTrue(payload["nearest"])

    def _lookup(self, body):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(
                [
                    "lookup",
                    "--cassette",
                    self.cassette_dir,
                    "--path",
                    "/v1/chat/completions",
                    "--body-text",
                    body.decode(),
                ]
            )
        return code, out.getvalue()
