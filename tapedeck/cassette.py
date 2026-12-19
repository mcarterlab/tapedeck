"""The cassette: a directory holding a SQLite index and the bytes themselves.

Layout::

    <cassette>/
      meta.json                 what this capture is (tool, version, upstream, label)
      index.sqlite3             one row per exchange
      bodies/<aa>/<key>.body.gz the response payload, exactly as it left the endpoint
      requests/<aa>/<key>.req.gz the request, with credentials already redacted

The response bytes are the artifact. The index is a view over them, so a report
or a panel can be thrown away and rebuilt without touching the recording.
"""

import difflib
import gzip
import io
import json
import os
import sqlite3
import threading

from . import redact

__all__ = ["Cassette", "CassetteError"]

FORMAT = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS exchanges (
    fingerprint  TEXT PRIMARY KEY,
    ts           TEXT NOT NULL,
    method       TEXT NOT NULL,
    path         TEXT NOT NULL,
    model        TEXT,
    status       INTEGER NOT NULL,
    request_sha  TEXT,
    resp_bytes   INTEGER NOT NULL,
    streamed     INTEGER NOT NULL,
    latency_ms   REAL,
    ttfb_ms      REAL,
    tokens_in    INTEGER,
    tokens_out   INTEGER,
    usage_kind   TEXT NOT NULL,
    cost_usd     REAL,
    cost_kind    TEXT,
    session      TEXT,
    resp_headers TEXT NOT NULL
);
"""


class CassetteError(Exception):
    pass


def _gzip(data):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as fh:
        fh.write(data)
    return buf.getvalue()


def _gunzip(data):
    return gzip.GzipFile(fileobj=io.BytesIO(data)).read()


class Cassette:
    """One capture. Open with ``create=True`` to record, default to read."""

    def __init__(self, root, create=False, label="", upstream=""):
        self.root = os.path.abspath(root)
        self.index_path = os.path.join(self.root, "index.sqlite3")
        self.body_dir = os.path.join(self.root, "bodies")
        self.req_dir = os.path.join(self.root, "requests")
        self.meta_path = os.path.join(self.root, "meta.json")

        if not create and not os.path.isfile(self.index_path):
            raise CassetteError("no cassette at %s (expected index.sqlite3)" % self.root)

        os.makedirs(self.body_dir, exist_ok=True)
        os.makedirs(self.req_dir, exist_ok=True)
        if create and not os.path.isfile(self.meta_path):
            from . import __version__

            import datetime

            meta = {
                "format": FORMAT,
                "tool": "tapedeck",
                "version": __version__,
                "label": label,
                "upstream": upstream,
                "created": datetime.datetime.now(datetime.timezone.utc)
                .replace(microsecond=0)
                .isoformat(),
            }
            with open(self.meta_path, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(meta, fh, indent=2, sort_keys=True)
                fh.write("\n")

        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.index_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    # ------------------------------------------------------------------ write

    @staticmethod
    def _shard(root, key):
        directory = os.path.join(root, key[:2])
        os.makedirs(directory, exist_ok=True)
        return directory

    def add(
        self,
        fingerprint,
        ts,
        method,
        path,
        request_headers,
        request_body,
        response_headers,
        response_body,
        status,
        streamed=False,
        latency_ms=None,
        ttfb_ms=None,
        model=None,
        tokens_in=None,
        tokens_out=None,
        usage_kind="absent",
        cost_usd=None,
        cost_kind=None,
        session="",
    ):
        """Store one exchange. Credentials are redacted here, unconditionally."""
        import hashlib

        response_body = response_body or b""
        request_body = request_body or b""

        with self._lock:
            body_path = os.path.join(self._shard(self.body_dir, fingerprint), fingerprint + ".body.gz")
            with open(body_path, "wb") as fh:
                fh.write(_gzip(response_body))

            request_record = {
                "method": method,
                "path": redact.redact_path(path),
                "headers": [list(p) for p in redact.redact_headers(request_headers)],
                "body": request_body.decode("utf-8", "replace") if request_body else "",
            }
            req_path = os.path.join(self._shard(self.req_dir, fingerprint), fingerprint + ".req.gz")
            with open(req_path, "wb") as fh:
                fh.write(_gzip(json.dumps(request_record, sort_keys=True, ensure_ascii=False).encode("utf-8")))

            self.db.execute(
                "INSERT OR REPLACE INTO exchanges ("
                " fingerprint, ts, method, path, model, status, request_sha, resp_bytes,"
                " streamed, latency_ms, ttfb_ms, tokens_in, tokens_out, usage_kind,"
                " cost_usd, cost_kind, session, resp_headers)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    fingerprint,
                    ts,
                    method,
                    redact.redact_path(path),
                    model,
                    int(status),
                    hashlib.sha256(request_body).hexdigest(),
                    len(response_body),
                    1 if streamed else 0,
                    latency_ms,
                    ttfb_ms,
                    tokens_in,
                    tokens_out,
                    usage_kind,
                    cost_usd,
                    cost_kind,
                    session,
                    json.dumps([list(p) for p in redact.redact_headers(response_headers)], ensure_ascii=False),
                ),
            )
            self.db.commit()

    # ------------------------------------------------------------------- read

    def meta(self):
        try:
            with open(self.meta_path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def lookup(self, fingerprint):
        with self._lock:
            row = self.db.execute(
                "SELECT * FROM exchanges WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()
        return dict(row) if row else None

    def body(self, row):
        key = row["fingerprint"]
        path = os.path.join(self.body_dir, key[:2], key + ".body.gz")
        with open(path, "rb") as fh:
            return _gunzip(fh.read())

    def response_headers(self, row):
        return [tuple(p) for p in json.loads(row["resp_headers"])]

    def request_record(self, key):
        path = os.path.join(self.req_dir, key[:2], key + ".req.gz")
        try:
            with open(path, "rb") as fh:
                return json.loads(_gunzip(fh.read()).decode("utf-8"))
        except (OSError, ValueError):
            return None

    def rows(self):
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM exchanges ORDER BY ts, fingerprint"
            ).fetchall()
        return [dict(r) for r in rows]

    def nearest(self, method, path, body, limit=3):
        """Closest recorded requests to a request that missed, best first."""
        from . import fingerprint as fp

        wanted = fp.canonical_request(method, path, body)
        scored = []
        for row in self.rows():
            record = self.request_record(row["fingerprint"])
            if record is None:
                continue
            recorded = fp.canonical_request(
                record.get("method", ""), record.get("path", ""), record.get("body", "").encode("utf-8")
            )
            ratio = difflib.SequenceMatcher(None, wanted, recorded).ratio()
            scored.append(
                {
                    "path": record.get("path"),
                    "fingerprint": row["fingerprint"],
                    "similarity": round(ratio, 3),
                    "request_chars": len(recorded),
                    "preview": recorded[:160],
                }
            )
        scored.sort(key=lambda item: (-item["similarity"], item["fingerprint"]))
        return scored[:limit]

    def close(self):
        with self._lock:
            self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False
