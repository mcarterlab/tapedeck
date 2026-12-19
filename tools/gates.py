#!/usr/bin/env python3
"""Every gate, in one command. CI runs this; so do I.

  1  unit tests -- canonicalisation, redaction, usage, cassette, report, panel,
     the no-third-party-imports test, and the miss exits non-zero
  2  the replay drill -- record, kill the upstream, replay, byte-for-byte
     including a streamed response, plus the redaction grep and the loud miss
  3  the shipped cassette has no unredacted credentials
  4  the ledger panel regenerates byte for byte from that cassette
  5  the demo page and its figure regenerate byte for byte from it too

Exit code is 0 only when every one passes.
"""

import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

from tapedeck import cassette as cassette_mod  # noqa: E402
from tapedeck import panel as panel_mod  # noqa: E402
from tapedeck import redact  # noqa: E402

DEMO_CASSETTE = os.path.join(REPO, "demo", "cassette")
DEMO_PANEL = os.path.join(REPO, "docs", "panel.html")


def gate_unit_tests():
    suite = unittest.defaultTestLoader.discover(os.path.join(REPO, "tests"), top_level_dir=REPO)
    stream = open(os.devnull, "w")
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    total = result.testsRun
    bad = len(result.failures) + len(result.errors)
    detail = "%d tests, %d failed" % (total, bad)
    return (bad == 0, detail)


def gate_drill():
    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "drill.py"), "--quiet"],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return (proc.returncode == 0, "exit %d" % proc.returncode)


def gate_shipped_redaction():
    if not os.path.isdir(DEMO_CASSETTE):
        return (False, "no demo cassette at %s" % DEMO_CASSETTE)
    leaks = []
    checked = 0
    with cassette_mod.Cassette(DEMO_CASSETTE) as store:
        rows = store.rows()
        for row in rows:
            record = store.request_record(row["fingerprint"])
            if not record:
                continue
            for name, value in record.get("headers") or []:
                if redact.is_sensitive_header(name):
                    checked += 1
                    if value != redact.REDACTED:
                        leaks.append("%s %s" % (row["fingerprint"][:8], name))
            for name, value in store.response_headers(row):
                if redact.is_sensitive_header(name) and value != redact.REDACTED:
                    leaks.append("%s response %s" % (row["fingerprint"][:8], name))
    return (not leaks, "%d sensitive headers, %d leaks" % (checked, len(leaks)))


def gate_panel_rebuild():
    if not os.path.isdir(DEMO_CASSETTE):
        return (False, "no cassette to render")
    with cassette_mod.Cassette(DEMO_CASSETTE) as store:
        generated = panel_mod.render_from_cassette(store)
    try:
        with open(DEMO_PANEL, "r", encoding="utf-8", newline="") as fh:
            stored = fh.read()
    except OSError as exc:
        return (False, "cannot read %s (%s)" % (DEMO_PANEL, exc))
    ok = generated == stored
    return (ok, "%d bytes generated, %d on disk" % (len(generated.encode("utf-8")), len(stored.encode("utf-8"))))


def gate_demo_rebuild():
    if not os.path.isdir(DEMO_CASSETTE):
        return (False, "no cassette to render")
    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "build_demo.py"), "--check"],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    detail = proc.stdout.decode("utf-8", "replace").strip().splitlines()[-1] if proc.stdout else ""
    return (proc.returncode == 0, detail or "exit %d" % proc.returncode)


def main():
    gates = [
        ("unit tests", gate_unit_tests),
        ("replay drill", gate_drill),
        ("shipped cassette redacted", gate_shipped_redaction),
        ("panel regenerates identically", gate_panel_rebuild),
        ("demo page regenerates identically", gate_demo_rebuild),
    ]
    failed = 0
    print("tapedeck gates\n")
    for index, (name, run) in enumerate(gates, start=1):
        try:
            ok, detail = run()
        except Exception as exc:  # a gate that crashes is a failed gate
            ok, detail = False, "crashed: %r" % (exc,)
        if not ok:
            failed += 1
        print("  %d  %-36s %-4s %s" % (index, name, "ok" if ok else "FAIL", detail))
    print("")
    print("PASS %d/%d" % (len(gates) - failed, len(gates)) if not failed else "FAIL %d/%d" % (failed, len(gates)))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
