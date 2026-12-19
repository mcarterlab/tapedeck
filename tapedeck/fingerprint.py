"""Canonical request fingerprints.

A cassette is keyed by what a request *means*, not by how it was formatted.
The canonical form of a request is its method, its path, and its body with JSON
keys sorted and no insignificant whitespace; the key is the sha256 of that
string.

Two requests that differ only in key order, spacing, or unicode escaping hash
equal. A one-character change does not. A body that is not JSON is keyed by its
raw bytes, so nothing is silently coerced.
"""

import hashlib
import json

__all__ = ["canonical_body", "canonical_request", "fingerprint"]


def canonical_body(raw):
    """Return the canonical text for a request body (bytes)."""
    if raw is None:
        return "empty:"
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "bytes:" + hashlib.sha256(raw).hexdigest()
    try:
        obj = json.loads(text)
    except ValueError:
        return "raw:" + hashlib.sha256(raw).hexdigest()
    return "json:" + json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def canonical_request(method, path, body):
    """Return the canonical text for a whole request."""
    return "%s %s\n%s" % ((method or "GET").upper(), path or "/", canonical_body(body))


def fingerprint(method, path, body):
    """Return the cassette key for a request."""
    return hashlib.sha256(canonical_request(method, path, body).encode("utf-8")).hexdigest()
