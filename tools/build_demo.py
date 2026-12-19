#!/usr/bin/env python3
"""Build the demo page and the figure from the shipped cassette.

The page is authored in docs/index.template.html; the data block and the SVG are
generated here, from demo/cassette plus the recorded response files, so the
numbers on the page cannot drift from the recording they describe.

    python tools/build_demo.py            # write docs/index.html + docs/replay.svg
    python tools/build_demo.py --check    # fail if either is not what this builds

Deterministic by construction: no clock, no environment, sorted iteration.
"""

import base64
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

from tapedeck import cassette as cassette_mod  # noqa: E402
from tapedeck import fingerprint as fp  # noqa: E402

CASSETTE = os.path.join(REPO, "demo", "cassette")
TEMPLATE = os.path.join(REPO, "docs", "index.template.html")
PAGE = os.path.join(REPO, "docs", "index.html")
FIGURE = os.path.join(REPO, "docs", "replay.svg")

# (recorded response file, request file, request path, caption)
EXCHANGES = [
    ("1-plain.json", "examples/requests/plain.json", "/api/chat", "chat, not streamed"),
    ("2-stream-ollama.ndjson", "examples/requests/stream-ollama.json", "/api/chat", "Ollama stream, NDJSON"),
    ("3-stream-openai.sse", "examples/requests/stream-openai.json", "/v1/chat/completions", "OpenAI-compatible stream, SSE"),
    ("4-audited.json", "examples/requests/audited.json", "/api/chat", "sent with a bearer token"),
]

MISS_REQUEST = {
    "model": "qwen3.5:9b-64k",
    "messages": [{"role": "user", "content": "a question this capture never asked"}],
}

PLACEHOLDER = "/*__TAPEDECK_DATA__*/"


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def collect():
    out = []
    with cassette_mod.Cassette(CASSETTE) as store:
        for run_file, request_path, path, label in EXCHANGES:
            request_body = _read(os.path.join(REPO, request_path))
            row = store.lookup(fp.fingerprint("POST", path, request_body))
            if row is None:
                raise SystemExit("build: %s is not in the cassette" % request_path)
            payload = store.body(row)
            recorded = _read(os.path.join(REPO, "demo", "run", run_file))
            if payload != recorded:
                raise SystemExit(
                    "build: demo/run/%s differs from the cassette body" % run_file
                )
            headers = dict((k.lower(), v) for k, v in store.response_headers(row))
            out.append(
                {
                    "label": label,
                    "path": path,
                    "file": "demo/run/" + run_file,
                    "model": row["model"],
                    "ts": row["ts"],
                    "status": row["status"],
                    "content_type": headers.get("content-type", ""),
                    "bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "streamed": bool(row["streamed"]),
                    "latency_ms": row["latency_ms"],
                    "ttfb_ms": row["ttfb_ms"],
                    "tokens_in": row["tokens_in"],
                    "tokens_out": row["tokens_out"],
                    "usage_kind": row["usage_kind"],
                    "response": base64.b64encode(payload).decode("ascii"),
                }
            )

        miss_body = json.dumps(MISS_REQUEST, sort_keys=True).encode("utf-8")
        miss = {
            "fingerprint": fp.fingerprint("POST", "/api/chat", miss_body),
            "request": MISS_REQUEST,
            "nearest": store.nearest("POST", "/api/chat", miss_body),
        }
    summary = {
        "exchanges": len(out),
        "bytes": sum(item["bytes"] for item in out),
        "tokens_in": sum(item["tokens_in"] or 0 for item in out),
        "tokens_out": sum(item["tokens_out"] or 0 for item in out),
        "measured": sum(1 for item in out if item["usage_kind"] == "measured"),
        "absent": sum(1 for item in out if item["usage_kind"] == "absent"),
        "model": next((item["model"] for item in out if item["model"]), ""),
        "day": (out[0]["ts"][:10] if out else ""),
        "payloads": out,
        "miss": miss,
    }
    return summary


def render_page(data):
    with open(TEMPLATE, "r", encoding="utf-8") as fh:
        template = fh.read()
    if PLACEHOLDER not in template:
        raise SystemExit("build: template has no %s marker" % PLACEHOLDER)
    block = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return template.replace(PLACEHOLDER, block)


def render_figure(data):
    """One dark strip: four exchanges recorded, the same four replayed."""
    width, height = 960, 250
    chip_w = 156
    chips = []
    for index, item in enumerate(data["payloads"]):
        x = 96 + index * (chip_w + 12)
        chips.append(
            '<rect x="%d" y="150" width="%d" height="34" rx="4" fill="#171d24" stroke="#2b3542"/>'
            '<text x="%d" y="165" fill="#9fb0c3" font-size="10" font-family="ui-monospace,Menlo,monospace">%s</text>'
            '<text x="%d" y="178" fill="#4f8ef7" font-size="10" font-family="ui-monospace,Menlo,monospace">%d B  identical</text>'
            % (x, chip_w, x + 8, item["file"].split("/")[-1][:22], x + 8, item["bytes"])
        )
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" role="img"'
        ' aria-label="record into a cassette, replay the same bytes">' % (width, height, width, height),
        '<rect width="100%" height="100%" fill="#0e1116"/>',
        '<g font-family="ui-monospace,Menlo,Consolas,monospace" font-size="12">',
        '<text x="32" y="34" fill="#7d8894" font-size="10" letter-spacing="2">RECORD</text>',
        '<rect x="32" y="48" width="112" height="32" rx="4" fill="#171d24" stroke="#2b3542"/>',
        '<text x="54" y="68" fill="#d7dde5">your app</text>',
        '<path d="M144 64 H196" stroke="#3a4553" stroke-width="1.5" marker-end="url(#a)"/>',
        '<rect x="196" y="48" width="176" height="32" rx="4" fill="#101822" stroke="#4f8ef7"/>',
        '<text x="214" y="68" fill="#d7dde5">tapedeck serve</text>',
        '<path d="M372 64 H424" stroke="#3a4553" stroke-width="1.5" marker-end="url(#a)"/>',
        '<rect x="424" y="48" width="176" height="32" rx="4" fill="#171d24" stroke="#2b3542"/>',
        '<text x="442" y="68" fill="#d7dde5">Ollama / vLLM / API</text>',
        '<text x="32" y="112" fill="#7d8894" font-size="10" letter-spacing="2">REPLAY - NO NETWORK</text>',
        '<rect x="32" y="126" width="112" height="32" rx="4" fill="#171d24" stroke="#2b3542"/>',
        '<text x="54" y="146" fill="#d7dde5">your app</text>',
        '<path d="M144 142 H196" stroke="#3a4553" stroke-width="1.5" marker-end="url(#a)"/>',
        '<rect x="196" y="126" width="176" height="32" rx="4" fill="#101822" stroke="#4f8ef7"/>',
        '<text x="214" y="146" fill="#d7dde5">tapedeck replay</text>',
        '<path d="M372 142 H424" stroke="#3a4553" stroke-width="1.5" marker-end="url(#a)"/>',
        '<rect x="424" y="126" width="176" height="32" rx="4" fill="#171d24" stroke="#2b3542"/>',
        '<text x="442" y="146" fill="#d7dde5">the cassette on disk</text>',
        '<text x="32" y="196" fill="#7d8894" font-size="10" letter-spacing="2">%d EXCHANGES, %d BYTES, REPLAYED BYTE FOR BYTE</text>'
        % (data["exchanges"], data["bytes"]),
    ]
    svg.extend(chips)
    svg.append(
        '<text x="32" y="226" fill="#7d8894" font-size="10">measured %s against Ollama %s - see demo/cassette and demo/run/</text>'
        % (data.get("day") or "", data.get("model") or "")
    )
    svg.append("</g>")
    svg.append(
        '<defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6"'
        ' orient="auto"><path d="M0 0 L8 4 L0 8z" fill="#3a4553"/></marker></defs>'
    )
    svg.append("</svg>")
    return "\n".join(svg) + "\n"


def build():
    data = collect()
    return data, render_page(data), render_figure(data)


def main(argv=None):
    argv = list(argv or sys.argv[1:])
    check = "--check" in argv
    data, page, figure = build()
    if check:
        bad = []
        for path, expected in ((PAGE, page), (FIGURE, figure)):
            with open(path, "r", encoding="utf-8", newline="") as fh:
                if fh.read() != expected:
                    bad.append(os.path.relpath(path, REPO))
        if bad:
            print("demo rebuild: %s out of date" % ", ".join(bad))
            return 1
        print("demo rebuild: page and figure match (%d exchanges, %d bytes)" % (data["exchanges"], data["bytes"]))
        return 0
    for path, text in ((PAGE, page), (FIGURE, figure)):
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        print("wrote %s (%d bytes)" % (os.path.relpath(path, REPO), len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
