"""Redaction, applied before anything reaches disk.

A cassette is meant to be handed to someone else or committed to a repo, so a
credential must not survive the trip to the filesystem. Two rules:

* a header is sensitive if it is ``Authorization``, ``Proxy-Authorization``, any
  ``*-key`` header (``X-Api-Key``, ``x-goog-key``, ...), ``Cookie`` or
  ``Set-Cookie``, or one of a short list of auth twins;
* a query parameter is sensitive if its name mentions a key, token, secret or
  password.

Sensitive values are replaced with the literal ``REDACTED``. Nothing else is
touched: the proxy records what was sent, minus the credentials.
"""

try:  # py3.8 has no urllib.parse.parse_qsl keyword differences worth worrying about
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
except ImportError:  # pragma: no cover
    raise

__all__ = ["is_sensitive_header", "redact_headers", "redact_path", "REDACTED"]

REDACTED = "REDACTED"

_SENSITIVE_HEADERS = frozenset(
    (
        "authorization",
        "proxy-authorization",
        "api-key",
        "x-api-key",
        "x-auth-token",
        "x-goog-api-key",
        "x-amz-security-token",
        # A session cookie is an auth header that happens to wear a different
        # name; a cassette carrying one is not safe to hand to anyone.
        "cookie",
        "set-cookie",
    )
)

_SENSITIVE_WORDS = ("key", "token", "secret", "password", "passwd", "signature")


def is_sensitive_header(name):
    """True when a header's value must never be written to disk."""
    n = (name or "").strip().lower()
    if n in _SENSITIVE_HEADERS:
        return True
    return n.endswith("-key")


def _sensitive_param(name):
    n = (name or "").strip().lower()
    return any(word in n for word in _SENSITIVE_WORDS)


def redact_headers(headers):
    """Return ``headers`` (an iterable of (name, value)) with secrets masked."""
    out = []
    for name, value in headers:
        if is_sensitive_header(name):
            out.append((name, REDACTED))
        else:
            out.append((name, value))
    return out


def redact_path(path):
    """Return ``path`` with sensitive query parameters masked."""
    path = path or "/"
    split = urlsplit(path)
    if not split.query:
        return path
    pairs = parse_qsl(split.query, keep_blank_values=True)
    clean = []
    for name, value in pairs:
        clean.append((name, REDACTED if _sensitive_param(name) else value))
    return urlunsplit(
        (split.scheme, split.netloc, split.path, urlencode(clean, doseq=True), split.fragment)
    )
