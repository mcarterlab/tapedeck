"""The two halves: a recording proxy, and a replay endpoint that cannot phone home.

Record mode forwards every request to the target endpoint and streams the
answer back untouched, keeping a copy as it goes. Replay mode serves those
bytes back from disk. There is no code path from replay to the network: the
replay server has no upstream to reach, and an unrecorded request is an error,
never a pass-through.
"""

import datetime
import gzip
import http.client
import http.server
import json
import socket
import sys
import time
import urllib.parse
import zlib

from . import cassette as cassette_mod
from . import fingerprint as fp
from . import prices
from . import usage as usage_mod

__all__ = ["serve_record", "serve_replay", "RecordProxy", "ReplayProxy"]

HOP_BY_HOP = frozenset(
    (
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    )
)

REPLAY_MISS_STATUS = 409


def parseable_body(payload, content_encoding):
    """A copy of the body for reading usage fields — never the bytes we store.

    A compressed response is still stored exactly as it arrived; only the copy
    the ledger parses is decompressed, so a gzip-enabled endpoint does not
    silently read as "no usage".
    """
    encoding = (content_encoding or "").lower()
    if "gzip" in encoding:
        try:
            return gzip.decompress(payload)
        except (OSError, EOFError):
            return payload
    if "deflate" in encoding:
        try:
            return zlib.decompress(payload)
        except zlib.error:
            return payload
    return payload


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "tapedeck"
    sys_version = ""

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        if getattr(self.server, "verbose", False):
            sys.stderr.write("tapedeck: %s - %s\n" % (self.address_string(), fmt % args))
            sys.stderr.flush()

    def _read_body(self):
        """Read the request body. Returns None when the framing is unsupported."""
        encoding = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in encoding:
            return None
        length = self.headers.get("Content-Length")
        if length is None:
            return b""
        try:
            length = int(length)
        except ValueError:
            return None
        if length < 0:
            return None
        return self.rfile.read(length)

    def _plain(self, status, text):
        data = text.encode("utf-8")
        self.send_response_only(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()
        self.close_connection = True

    def do_GET(self):
        self._dispatch()

    def do_POST(self):
        self._dispatch()

    def do_PUT(self):
        self._dispatch()

    def do_PATCH(self):
        self._dispatch()

    def do_DELETE(self):
        self._dispatch()

    def do_HEAD(self):
        self._dispatch()

    def do_OPTIONS(self):
        self._dispatch()


class RecordHandler(_Handler):
    """Forward one request upstream, stream the answer, keep a copy."""

    def _dispatch(self):
        body = self._read_body()
        if body is None:
            self._plain(
                411,
                "tapedeck: this proxy records Content-Length bodies only;"
                " chunked request bodies are not supported\n",
            )
            return

        server = self.server
        headers = []
        for name, value in self.headers.items():
            lowered = name.lower()
            if lowered in HOP_BY_HOP or lowered in ("host", "content-length"):
                continue
            headers.append((name, value))
        headers.append(("Host", server.upstream_host_header))
        if body:
            headers.append(("Content-Length", str(len(body))))

        started = time.perf_counter()
        if server.upstream_scheme == "https":
            conn = http.client.HTTPSConnection(
                server.upstream_host, server.upstream_port, timeout=server.upstream_timeout
            )
        else:
            conn = http.client.HTTPConnection(
                server.upstream_host, server.upstream_port, timeout=server.upstream_timeout
            )
        try:
            # putheader per pair rather than a dict, so a header the client sent
            # twice arrives twice. A proxy that silently collapses duplicates is
            # rewriting the request.
            conn.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers:
                conn.putheader(name, value)
            conn.endheaders(body or None)
            response = conn.getresponse()
        except Exception as exc:  # upstream down, DNS, TLS, timeout
            conn.close()
            self._plain(502, "tapedeck: upstream failed: %r\n" % (exc,))
            return

        try:
            response_headers = response.getheaders()
            content_type = ""
            content_encoding = ""
            for name, value in response_headers:
                if name.lower() == "content-type":
                    content_type = value
                elif name.lower() == "content-encoding":
                    content_encoding = value
            upstream_length = response.getheader("Content-Length")
            upstream_te = (response.getheader("Transfer-Encoding") or "").lower()

            self.send_response_only(response.status, response.reason)
            for name, value in response_headers:
                if name.lower() in HOP_BY_HOP or name.lower() == "content-length":
                    continue
                self.send_header(name, value)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()

            first_byte_at = None
            chunks = []
            while True:
                chunk = response.read1(65536)
                if not chunk:
                    break
                if first_byte_at is None:
                    first_byte_at = time.perf_counter()
                chunks.append(chunk)
                self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
            self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            # The client hung up mid-stream. We keep what we saw, then stop.
            response.close()
            conn.close()
            return
        finally:
            try:
                response.close()
            except Exception:
                pass
            conn.close()

        finished = time.perf_counter()
        payload = b"".join(chunks)
        streamed = (
            "text/event-stream" in content_type.lower()
            or upstream_length is None
            or "chunked" in upstream_te
        )

        model = None
        if body:
            try:
                parsed = json.loads(body.decode("utf-8"))
                if isinstance(parsed, dict) and isinstance(parsed.get("model"), str):
                    model = parsed["model"]
            except (ValueError, UnicodeDecodeError):
                model = None

        extracted = usage_mod.extract(parseable_body(payload, content_encoding), content_type, streamed)
        if not model:
            model = extracted["model"]
        spend, cost_kind = prices.cost(model, extracted["tokens_in"], extracted["tokens_out"])

        key = fp.fingerprint(self.command, self.path, body)
        record_headers = [(k, v) for k, v in response_headers if k.lower() not in HOP_BY_HOP]

        server.cassette.add(
            fingerprint=key,
            ts=_utcnow(),
            method=self.command,
            path=self.path,
            request_headers=list(self.headers.items()),
            request_body=body,
            response_headers=record_headers,
            response_body=payload,
            status=response.status,
            streamed=streamed,
            latency_ms=round((finished - started) * 1000.0, 3),
            ttfb_ms=(
                round((first_byte_at - started) * 1000.0, 3) if first_byte_at is not None else None
            ),
            model=model,
            tokens_in=extracted["tokens_in"],
            tokens_out=extracted["tokens_out"],
            usage_kind=extracted["usage_kind"],
            cost_usd=spend,
            cost_kind=cost_kind,
            session=server.session,
        )
        server.recorded += 1


class ReplayHandler(_Handler):
    """Serve the recorded bytes for a request. A miss is an error, never a dial-out."""

    def _dispatch(self):
        body = self._read_body()
        if body is None:
            self._plain(411, "tapedeck: replay serves Content-Length bodies only\n")
            return

        cassette = self.server.cassette
        key = fp.fingerprint(self.command, self.path, body)
        row = cassette.lookup(key)
        if row is None:
            payload = {
                "error": "cassette miss",
                "detail": "this request was never recorded, and replay never falls"
                " through to the network",
                "fingerprint": key,
                "method": self.command.upper(),
                "path": self.path,
                "nearest": cassette.nearest(self.command, self.path, body),
            }
            data = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
            self.send_response_only(REPLAY_MISS_STATUS)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
            self.close_connection = True
            self.server.misses += 1
            return

        data = cassette.body(row)
        headers = [
            (name, value)
            for name, value in cassette.response_headers(row)
            if name.lower() not in HOP_BY_HOP and name.lower() != "content-length"
        ]
        self.send_response_only(row["status"])
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Tapedeck-Fingerprint", key)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()
        self.close_connection = True
        self.server.hits += 1


def _utcnow():
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _is_loopback(host):
    if host in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        return socket.gethostbyname(host).startswith("127.")
    except OSError:
        return False


class RecordProxy(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second listen silently hijack a busy port.
    # A proxy that thinks it is recording while another server answers is worse
    # than a failed start, so bind is exclusive.
    allow_reuse_address = False

    verbose = False
    recorded = 0
    upstream_timeout = 600.0


class ReplayProxy(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    verbose = False
    hits = 0
    misses = 0


def _parse_upstream(upstream):
    parsed = urllib.parse.urlsplit(upstream)
    if parsed.scheme not in ("http", "https"):
        raise SystemExit("tapedeck: --upstream must be an http:// or https:// URL")
    if not parsed.hostname:
        raise SystemExit("tapedeck: --upstream has no host")
    scheme = parsed.scheme
    host = parsed.hostname
    port = parsed.port or (443 if scheme == "https" else 80)
    host_header = host if parsed.port is None else "%s:%s" % (host, parsed.port)
    return scheme, host, port, host_header


def serve_record(
    cassette_dir,
    upstream,
    host="127.0.0.1",
    port=8891,
    session="",
    allow_remote=False,
    verbose=False,
    timeout=600.0,
):
    """Start the recording proxy. Returns the server (already bound, not yet serving)."""
    if not allow_remote and not _is_loopback(host):
        raise SystemExit(
            "tapedeck: refusing to bind %s — a proxy in front of an API key is a leak"
            " vector. Pass --allow-remote if that is genuinely what you want." % host
        )
    scheme, upstream_host, upstream_port, host_header = _parse_upstream(upstream)
    cassette = cassette_mod.Cassette(cassette_dir, create=True, label=session, upstream=upstream)

    server = RecordProxy((host, port), RecordHandler)
    server.cassette = cassette
    server.upstream_scheme = scheme
    server.upstream_host = upstream_host
    server.upstream_port = upstream_port
    server.upstream_host_header = host_header
    server.session = session
    server.upstream_timeout = timeout
    server.verbose = verbose
    return server


def serve_replay(cassette_dir, host="127.0.0.1", port=8892, allow_remote=False, verbose=False):
    """Start the replay endpoint. It has no upstream: there is nothing to dial."""
    if not allow_remote and not _is_loopback(host):
        raise SystemExit(
            "tapedeck: refusing to bind %s without --allow-remote (loopback only by"
            " default)." % host
        )
    cassette = cassette_mod.Cassette(cassette_dir)
    server = ReplayProxy((host, port), ReplayHandler)
    server.cassette = cassette
    server.verbose = verbose
    return server
