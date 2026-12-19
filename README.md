# tapedeck

[![gates](https://github.com/mcarterlab/tapedeck/actions/workflows/gates.yml/badge.svg)](https://github.com/mcarterlab/tapedeck/actions/workflows/gates.yml)

A proxy that records every request and response between your app and a model
endpoint, and a server that plays those recordings back — byte for byte, with
no network.

    recording   app  ->  tapedeck serve   ->  Ollama / vLLM / hosted API
                            every exchange lands in a cassette

    replaying   app  ->  tapedeck replay  ->  the cassette on disk
                            no endpoint, no network, no spend

[![four exchanges recorded, the same four replayed identical — click to replay one in the live page](docs/replay.svg)](https://mcarterlab.github.io/tapedeck/)

**Live demo:** <https://mcarterlab.github.io/tapedeck/> — the shipped cassette
replayed in the page, exchange by tab, with the ledger underneath. Nothing to
install, no model, no network. The image above is the static figure; the page is
where the replay actually runs.

Replay is the headline. The spend ledger falls out of the same file, because
you cannot replay what you did not record, and what you recorded already
carries the endpoint's own token counts and your measured latency.

Standard library only. No install step beyond `git clone`, no runtime
dependency, no database server.

## Quickstart (laptop, Ollama, no API key)

    # 1. record: the proxy listens on 8891 and forwards to Ollama
    python -m tapedeck serve --cassette ./cassette --upstream http://127.0.0.1:11434 --port 8891

    # 2. in another shell: point your app (or curl) at the proxy
    curl -s -X POST http://127.0.0.1:8891/api/chat \
      -H 'Content-Type: application/json' \
      --data-binary @examples/requests/plain.json

    # 3. stop the recorder with Ctrl-C, then replay what it heard
    python -m tapedeck replay --cassette ./cassette --port 8892

    # 4. the same request now comes back from disk
    curl -s -X POST http://127.0.0.1:8892/api/chat \
      -H 'Content-Type: application/json' \
      --data-binary @examples/requests/plain.json

Point your client's base URL at `http://127.0.0.1:8891` to record, and at
`http://127.0.0.1:8892` to replay. Both endpoints are OpenAI-compatible when
the upstream is; `tapedeck` does not care what the API looks like, only that
the body is JSON it can canonicalise.

### A cassette you can replay without a model at all

This repo ships the capture used below (`demo/cassette`, four exchanges,
recorded against Ollama on 2026-12-19). Ollama is not needed to replay it:

    python -m tapedeck replay --cassette demo/cassette --port 8892
    curl -s -N -X POST http://127.0.0.1:8892/api/chat \
      -H 'Content-Type: application/json' \
      --data-binary @examples/requests/stream-ollama.json -o out.ndjson
    cmp out.ndjson demo/run/2-stream-ollama.ndjson && echo identical

All four replayed responses — 463, 1500, 12996 and 332 bytes — compare equal to
the recorded ones, including the streamed request.

## The ledger and the panel

    $ python -m tapedeck report --cassette demo/cassette
    tapedeck report - local-demo  4 exchanges  2026-12-19 .. 2026-12-19

    model                           ex    tok in   tok out        cost  usage
    qwen3.5:9b-64k                   4        67        36     $0.0000  no usage 1

    day             ex    tok in   tok out        cost
    2026-12-19       4        67        36     $0.0000

    session                 ex        cost
    local-demo               4     $0.0000

    cost: $0.0000 measured, $0.0000 estimated, 0 unpriced, 1 without usage (cost not computed)
    usage: 3 measured, 0 partial, 1 absent

`python -m tapedeck panel --cassette demo/cassette --out panel.html` renders the
same numbers as one static page, drawn from the index (the shipped example is
`docs/panel.html`). `https://mcarterlab.github.io/tapedeck/` carries the page
and the panel, both built by `tools/build_demo.py` from that same cassette.

## The refusal rule

This is the whole design in four lines.

- **Where it cannot measure, it says so.** Tokens come from the endpoint's own
  usage fields. An endpoint that reports none leaves the row `absent`; nothing
  is estimated, and the report counts it.
- **Where it cannot match, it fails loudly.** A request that is not in the
  cassette returns HTTP 409 naming the nearest recorded requests, and
  `tapedeck lookup` exits non-zero. Replay never falls through to the network.
- **Where it cannot price, it says `unpriced`.** The price table is local; a
  model absent from it gets no cost rather than a guess.
- **It never rewrites a body.** Requests go upstream as sent; responses come
  back as received. The copy on disk is that same payload.

Credentials are redacted before anything is written: `Authorization`,
`Proxy-Authorization`, any `*-key` header, and `Cookie` / `Set-Cookie` become
`REDACTED`, as do query parameters whose names mention a key, token or secret.
A cassette is meant to be safe to commit — gate 3 below checks the shipped one.

## Verification

    python -m unittest discover -s tests      # 52 tests
    python tools/drill.py                     # record -> kill upstream -> replay
    python tools/gates.py                     # every gate, CI runs this
    python tools/build_demo.py --check        # page + figure match the cassette

The drill is the one that matters: it starts a stub endpoint, records five
exchanges through the proxy (JSON, an SSE stream, a request whose header is sent
twice, and a gzipped answer), kills the endpoint so the port refuses
connections, starts replay, and compares status, headers and payload bytes for
every response. It also asserts the redaction grep over the whole cassette tree
finds nothing, and that a request that was never recorded gets a loud 409 with
near misses:

    $ python tools/drill.py
    tapedeck drill - record, kill the upstream, replay

    stub upstream        http://127.0.0.1:57013
    recording proxy      http://127.0.0.1:57014
      recorded 3/3 through the proxy                       ok
      recorded two extra probes                            ok  155 bytes gzipped
      upstream killed; port refuses connections            ok  port 57013
    replay endpoint      http://127.0.0.1:49445
      replay byte-for-byte (json, 216 bytes)               ok  status 200, headers same
      replay byte-for-byte (sse, 353 bytes)                ok  status 200, headers same
      replay byte-for-byte (json, 216 bytes)               ok  status 200, headers same
      cassette holds 5 exchanges                           ok  5 rows
      one exchange marked streamed                         ok
      usage measured on every exchange                     ok  5 of 5
      gzipped response replays byte for byte               ok  155 bytes
      gzip did not hide the usage                          ok  usage_kind=measured
      a header sent twice reached the upstream twice       ok  upstream saw 2
      miss is a loud 409 with near misses                  ok  status 409, 3 near
      miss never reached the dead upstream                 ok  5 requests seen before shutdown
      redaction: no credential anywhere in the cassette    ok  12 files scanned, 0 hits

    PASS 15/15

## What a cassette is

    cassette/
      meta.json                    tool version, upstream, label, created
      index.sqlite3                one row per exchange
      bodies/<aa>/<key>.body.gz    the response payload, as it left the endpoint
      requests/<aa>/<key>.req.gz   the request, credentials already redacted

The lookup key is the sha256 of the canonicalised request: method, path, and
the JSON body with sorted keys and no insignificant whitespace. Two requests
that differ only in key order, spacing or unicode escaping hash equal; a
one-character change does not. The response bytes are the artifact — the index
is a view over them, so a report or a panel can be regenerated at any time.

## What it does not do (v0.1)

No multi-upstream routing, no load balancing, no request rewriting, no auth, no
cloud sync, no GUI beyond the generated panel. Chunked request bodies are not
recorded (clients send `Content-Length`; the proxy answers 411 if they do not).

## Licence

MIT — see `LICENSE`.
