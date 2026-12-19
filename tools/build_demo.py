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
    # A recorded body could contain "</script>"; inside a script tag that would
    # close the block early. Escaping the slash is invisible to JSON.
    block = block.replace("</", "<\\/")
    return template.replace(PLACEHOLDER, block)


def _esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_figure(figure_data):
    """One figure on a single grid: two flows, then the four recorded payloads."""
    width, height = 960, 380
    margin = 32
    inner = width - 2 * margin
    gap = 48
    box_w = (inner - 2 * gap) // 3
    card_gap = 14
    card_w = (inner - 3 * card_gap) // 4

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d"'
        ' role="img" aria-label="record into a cassette, replay the same bytes">'
        % (width, height, width, height),
        '<rect width="100%" height="100%" fill="#0e1116"/>',
        '<g font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace">',
    ]

    def label(y, text):
        out.append(
            '<text x="%d" y="%d" fill="#7d8894" font-size="11" letter-spacing="2.4">%s</text>'
            % (margin, y, _esc(text))
        )

    def flow(y, boxes):
        for index, text in enumerate(boxes):
            x = margin + index * (box_w + gap)
            accent = index == 1
            out.append(
                '<rect x="%d" y="%d" width="%d" height="44" rx="6" fill="%s" stroke="%s"/>'
                % (x, y, box_w, "#101a26" if accent else "#161c24", "#4f8ef7" if accent else "#2b3542")
            )
            out.append(
                '<text x="%d" y="%d" fill="#d7dde5" font-size="13" dominant-baseline="middle">%s</text>'
                % (x + 16, y + 23, _esc(text))
            )
            if index < 2:
                out.append(
                    '<path d="M%d %d H%d" stroke="#3a4553" stroke-width="1.5" marker-end="url(#a)"/>'
                    % (x + box_w + 8, y + 22, x + box_w + gap - 8)
                )

    label(32, "RECORD")
    flow(46, ["your app", "tapedeck serve", "Ollama / vLLM / hosted"])

    label(126, "REPLAY - NO NETWORK")
    flow(140, ["your app", "tapedeck replay", "the cassette on disk"])

    label(222, "THE CASSETTE - WHAT REPLAY SERVED")

    for index, item in enumerate(figure_data["payloads"]):
        x = margin + index * (card_w + card_gap)
        name = item["file"].split("/")[-1]
        out.append(
            '<rect x="%d" y="234" width="%d" height="52" rx="5" fill="#131920" stroke="#2b3542"/>'
            % (x, card_w)
        )
        out.append(
            '<text x="%d" y="256" fill="#d7dde5" font-size="12">%s</text>'
            % (x + 12, _esc(name))
        )
        out.append(
            '<text x="%d" y="274" fill="#4f8ef7" font-size="12">%d B  identical</text>'
            % (x + 12, item["bytes"])
        )

    out.append(
        '<text x="%d" y="328" fill="#7d8894" font-size="11" letter-spacing="2.4">'
        "%d EXCHANGES, %d BYTES, REPLAYED BYTE FOR BYTE</text>"
        % (margin, figure_data["exchanges"], figure_data["bytes"])
    )
    out.append(
        '<text x="%d" y="356" fill="#7d8894" font-size="11">measured %s against Ollama %s - see demo/cassette and demo/run/</text>'
        % (margin, _esc(figure_data.get("day") or ""), _esc(figure_data.get("model") or ""))
    )
    out.append("</g>")
    out.append(
        '<defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6"'
        ' orient="auto"><path d="M0 0 L8 4 L0 8z" fill="#3a4553"/></marker></defs>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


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
