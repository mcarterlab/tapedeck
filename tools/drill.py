#!/usr/bin/env python3
"""The replay drill: record, kill the upstream, replay, diff every byte.

This is the gate that decides whether the headline claim is true. It runs a
stub model endpoint, records through the proxy (including one streamed
response), stops the endpoint dead, then points replay at the cassette and
compares every response against what was recorded -- status, headers, and
payload bytes. A secret goes through on the recording pass so the redaction
grep has something real to look for.

    python tools/drill.py [--keep]
"""

import argparse
import gzip
import http.client
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from tapedeck import cassette as cassette_mod  # noqa: E402
from tapedeck import fingerprint as fp  # noqa: E402
from tapedeck import proxy  # noqa: E402

SECRET_BEARER = "sk-drill-BEARER-9f3a2b7c"
SECRET_KEY = "drill-key-77aa11"
SECRETS = (SECRET_BEARER, SECRET_KEY)

REQUEST_PLAIN = {
    "model": "drill-model",
    "messages": [{"role": "user", "content": "count to three"}],
    "stream": False,
}
REQUEST_STREAM = {
    "model": "drill-model",
    "messages": [{"role": "user", "content": "count to three, out loud"}],
    "stream": True,
}
REQUEST_THIRD = {
    "model": "drill-model",
    "messages": [{"role": "user", "content": "a different question"}],
    "stream": False,
}

RESPONSE_PLAIN = {
    "id": "drill-1",
    "model": "drill-model",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "one two three"}}],
    "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
}

SSE_EVENTS = [
    {"id": "drill-2", "model": "drill-model", "choices": [{"delta": {"content": "one "}}]},
    {"id": "drill-2", "model": "drill-model", "choices": [{"delta": {"content": "two "}}]},
    {
        "id": "drill-2",
        "model": "drill-model",
        "choices": [{"delta": {"content": "three"}}],
        "usage": {"prompt_tokens": 13, "completion_tokens": 9},
        "done": True,
    },
]

VOLATILE_HEADERS = frozenset(
    ("date", "server", "content-length", "transfer-encoding", "connection", "x-tapedeck-fingerprint")
)


class StubHandler(BaseHTTPRequestHandler):
    """A model endpoint that answers JSON, and streams SSE when asked."""

    protocol_version = "HTTP/1.1"
    requests_seen = 0

    def log_message(self, fmt, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            payload = {}
        StubHandler.requests_seen += 1
        if payload.get("stream"):
            self._stream()
        else:
            self._json()

    def _json(self):
        body = dict(RESPONSE_PLAIN)
        body["dup"] = len(self.headers.get_all("X-Dup") or [])
        data = json.dumps(body, sort_keys=True).encode("utf-8")
        self.send_response_only(200, "OK")
        self.send_header("Content-Type", "application/json")
        if self.headers.get("X-Want-Gzip"):
            data = gzip.compress(data, mtime=0)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def _stream(self):
        self.send_response_only(200, "OK")
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for event in SSE_EVENTS:
            frame = ("data: " + json.dumps(event, sort_keys=True) + "\n\n").encode("utf-8")
            self.wfile.write(b"%x\r\n" % len(frame) + frame + b"\r\n")
            self.wfile.flush()
            time.sleep(0.05)
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


def _raw(port, path, body, header_lines):
    """One request over a bare socket, so duplicate headers can be sent on purpose."""
    head = ["POST %s HTTP/1.1" % path, "Host: 127.0.0.1:%d" % port]
    head.extend(header_lines)
    head.append("Content-Length: %d" % len(body))
    raw = ("\r\n".join(head) + "\r\n\r\n").encode("ascii") + body
    with socket.create_connection(("127.0.0.1", port), timeout=20) as sock:
        sock.sendall(raw)
        chunks = []
        while True:
            piece = sock.recv(65536)
            if not piece:
                break
            chunks.append(piece)
    return b"".join(chunks)


def _serve(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _call(port, path, payload, extra_headers=None):
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json", "Content-Length": str(len(body))}
    headers.update(extra_headers or {})
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("POST", path, body=body, headers=headers)
    response = conn.getresponse()
    data = response.read()
    status = response.status
    received = list(response.getheaders())
    conn.close()
    return status, received, data


def _filtered(headers):
    keep = {}
    for name, value in headers:
        lowered = name.lower()
        if lowered in VOLATILE_HEADERS:
            continue
        keep[lowered] = value
    return keep


def _scan_for_secrets(root):
    """Grep the whole cassette tree, decompressing what is compressed."""
    hits = []
    files = 0
    for directory, _dirs, names in os.walk(root):
        for name in sorted(names):
            path = os.path.join(directory, name)
            files += 1
            with open(path, "rb") as fh:
                raw = fh.read()
            blobs = [("raw", raw)]
            if name.endswith(".gz"):
                try:
                    blobs.append(("gunzip", gzip.GzipFile(fileobj=io.BytesIO(raw)).read()))
                except OSError:
                    pass
            for how, blob in blobs:
                for secret in SECRETS:
                    if secret.encode("utf-8") in blob:
                        hits.append("%s (%s) contains a secret" % (path, how))
    return files, hits


def run(keep=False, quiet=False):
    root = tempfile.mkdtemp(prefix="tapedeck-drill-", dir=os.environ.get("TMPDIR") or None)
    cassette_dir = os.path.join(root, "cassette")
    checks = []
    lines = []

    def check(name, ok, detail=""):
        checks.append((name, ok))
        lines.append("  %-52s %s%s" % (name, "ok" if ok else "FAILED", ("  " + detail) if detail else ""))

    try:
        stub = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        stub.daemon_threads = True
        stub_port = stub.server_address[1]
        _serve(stub)
        lines.append("stub upstream        http://127.0.0.1:%d" % stub_port)

        record = proxy.serve_record(
            cassette_dir, "http://127.0.0.1:%d" % stub_port, port=0, session="drill"
        )
        _serve(record)
        record_port = record.server_address[1]
        lines.append("recording proxy      http://127.0.0.1:%d" % record_port)

        secret_headers = {"Authorization": "Bearer " + SECRET_BEARER, "X-Api-Key": SECRET_KEY}
        recorded = []
        for payload in (REQUEST_PLAIN, REQUEST_STREAM, REQUEST_THIRD):
            status, headers, data = _call(
                record_port, "/v1/chat/completions", payload, secret_headers
            )
            recorded.append((status, headers, data))
        check("recorded 3/3 through the proxy", all(item[0] == 200 for item in recorded))

        # Two probes a sloppy proxy would fail: a header sent twice, and a gzipped
        # answer. Both go in while the upstream is still alive.
        dup_body = json.dumps({"model": "drill-model", "probe": "duplicate headers"}, sort_keys=True).encode()
        _raw(
            record_port,
            "/v1/chat/completions",
            dup_body,
            ["Content-Type: application/json", "X-Dup: one", "X-Dup: two"],
        )
        gzip_request = {
            "model": "drill-model",
            "messages": [{"role": "user", "content": "gzipped answer"}],
        }
        gzip_status, gzip_headers, gzip_data = _call(
            record_port, "/v1/chat/completions", gzip_request, {"X-Want-Gzip": "1"}
        )
        check("recorded two extra probes", gzip_status == 200, "%d bytes gzipped" % len(gzip_data))

        # Let the record handler finish writing before the cassette is read.
        for _ in range(100):
            with cassette_mod.Cassette(cassette_dir) as store:
                if len(store.rows()) >= 5:
                    break
            time.sleep(0.02)

        stub.shutdown()
        stub.server_close()
        probe = socket.socket()
        probe.settimeout(1.0)
        refused = probe.connect_ex(("127.0.0.1", stub_port)) != 0
        probe.close()
        check("upstream killed; port refuses connections", refused, "port %d" % stub_port)

        replay = proxy.serve_replay(cassette_dir, port=0)
        _serve(replay)
        replay_port = replay.server_address[1]
        lines.append("replay endpoint      http://127.0.0.1:%d" % replay_port)

        replayed = []
        for payload in (REQUEST_PLAIN, REQUEST_STREAM, REQUEST_THIRD):
            status, headers, data = _call(replay_port, "/v1/chat/completions", payload)
            replayed.append((status, headers, data))

        for index, payload in enumerate((REQUEST_PLAIN, REQUEST_STREAM, REQUEST_THIRD)):
            name = "sse" if payload.get("stream") else "json"
            before = recorded[index]
            after = replayed[index]
            body_ok = before[2] == after[2]
            status_ok = before[0] == after[0]
            headers_ok = _filtered(before[1]) == _filtered(after[1])
            check(
                "replay byte-for-byte (%s, %d bytes)" % (name, len(before[2])),
                body_ok and status_ok and headers_ok,
                "status %d, headers %s" % (after[0], "same" if headers_ok else "DIFFER"),
            )

        with cassette_mod.Cassette(cassette_dir) as store:
            rows = store.rows()
            gzip_row = store.lookup(
                fp.fingerprint(
                    "POST",
                    "/v1/chat/completions",
                    json.dumps(gzip_request, sort_keys=True).encode(),
                )
            )
            dup_row = store.lookup(
                fp.fingerprint("POST", "/v1/chat/completions", dup_body)
            )
            dup_payload = store.body(dup_row) if dup_row else b""
        check("cassette holds 5 exchanges", len(rows) == 5, "%d rows" % len(rows))
        streamed = [row for row in rows if row["streamed"]]
        check("one exchange marked streamed", len(streamed) == 1)
        measured = [row for row in rows if row["usage_kind"] == "measured"]
        check("usage measured on every exchange", len(measured) == len(rows), "%d of %d" % (len(measured), len(rows)))

        g_status, g_headers, g_body = _call(replay_port, "/v1/chat/completions", gzip_request)
        check(
            "gzipped response replays byte for byte",
            g_status == gzip_status
            and g_body == gzip_data
            and _filtered(g_headers) == _filtered(gzip_headers),
            "%d bytes" % len(gzip_data),
        )
        check(
            "gzip did not hide the usage",
            bool(gzip_row) and gzip_row["usage_kind"] == "measured",
            "usage_kind=%s" % (gzip_row["usage_kind"] if gzip_row else "missing"),
        )
        try:
            dup_seen = json.loads(dup_payload.decode("utf-8")).get("dup") if dup_payload else None
        except (ValueError, UnicodeDecodeError):
            dup_seen = None
        check(
            "a header sent twice reached the upstream twice",
            dup_seen == 2,
            "upstream saw %r" % (dup_seen,),
        )

        # A request that was never recorded must fail loudly, and name the near misses.
        status, _headers, data = _call(
            replay_port, "/v1/chat/completions", {"model": "drill-model", "messages": [{"role": "user", "content": "never recorded"}]}
        )
        try:
            miss = json.loads(data.decode("utf-8"))
        except ValueError:
            miss = {}
        near = miss.get("nearest") or []
        check(
            "miss is a loud 409 with near misses",
            status == 409 and bool(near) and miss.get("error") == "cassette miss",
            "status %d, %d near" % (status, len(near)),
        )
        check(
            "miss never reached the dead upstream",
            StubHandler.requests_seen == 5,
            "%d requests seen before shutdown" % StubHandler.requests_seen,
        )

        files, hits = _scan_for_secrets(cassette_dir)
        check(
            "redaction: no credential anywhere in the cassette",
            not hits,
            "%d files scanned, %d hits" % (files, len(hits)),
        )
        for hit in hits[:5]:
            lines.append("      " + hit)

        record.shutdown()
        record.server_close()
        replay.shutdown()
        replay.server_close()

        passed = sum(1 for _name, ok in checks if ok)
        if not quiet:
            print("tapedeck drill - record, kill the upstream, replay\n")
            for line in lines:
                print(line)
            print("")
            if len(checks) == passed:
                print("PASS %d/%d" % (passed, len(checks)))
                print("cassette at %s" % cassette_dir)
            else:
                print("FAIL %d/%d" % (len(checks) - passed, len(checks)))
        return 0 if passed == len(checks) else 1
    finally:
        if keep:
            print("kept: %s" % root)
        else:
            shutil.rmtree(root, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="keep the scratch cassette")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    return run(keep=args.keep, quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
