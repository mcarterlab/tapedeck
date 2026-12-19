"""The command line: serve, replay, report, panel, lookup."""

import argparse
import json
import sys

from . import __version__
from . import cassette as cassette_mod
from . import fingerprint as fp
from . import panel as panel_mod
from . import proxy
from . import report as report_mod


def _banner(lines):
    for line in lines:
        sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _cmd_serve(args):
    server = proxy.serve_record(
        args.cassette,
        args.upstream,
        host=args.host,
        port=args.port,
        session=args.session,
        allow_remote=args.allow_remote,
        verbose=args.verbose,
    )
    if not proxy._is_loopback(args.host):
        sys.stderr.write(
            "tapedeck: WARNING - bound to %s, not loopback. A proxy in front of an API"
            " key is a leak vector.\n" % args.host
        )
    _banner(
        [
            "tapedeck serve - recording",
            "  cassette  %s" % server.cassette.root,
            "  upstream  %s" % args.upstream,
            "  listening http://%s:%d" % (args.host, server.server_address[1]),
        ]
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        _banner(["", "tapedeck: recorded %d exchanges" % server.recorded])
    return 0


def _cmd_replay(args):
    server = proxy.serve_replay(
        args.cassette, host=args.host, port=args.port, allow_remote=args.allow_remote, verbose=args.verbose
    )
    if not proxy._is_loopback(args.host):
        sys.stderr.write("tapedeck: WARNING - replay bound to %s, not loopback.\n" % args.host)
    _banner(
        [
            "tapedeck replay - offline",
            "  cassette  %s" % server.cassette.root,
            "  exchanges %d" % len(server.cassette.rows()),
            "  listening http://%s:%d" % (args.host, server.server_address[1]),
        ]
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        _banner(
            [
                "",
                "tapedeck: %d hits, %d misses" % (server.hits, server.misses),
            ]
        )
    return 0


def _open_cassette(path):
    try:
        return cassette_mod.Cassette(path)
    except cassette_mod.CassetteError as exc:
        sys.stderr.write("tapedeck: %s\n" % exc)
        raise SystemExit(2)


def _cmd_report(args):
    with _open_cassette(args.cassette) as cassette:
        summary = report_mod.summarise(cassette.rows())
        label = (cassette.meta() or {}).get("label") or ""
    if args.json:
        sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    else:
        sys.stdout.write(report_mod.render_text(summary, label) + "\n")
    return 0


def _cmd_panel(args):
    with _open_cassette(args.cassette) as cassette:
        document = panel_mod.render_from_cassette(cassette)
    if args.check:
        try:
            with open(args.check, "r", encoding="utf-8", newline="") as fh:
                existing = fh.read()
        except OSError as exc:
            sys.stderr.write("tapedeck: cannot read %s: %s\n" % (args.check, exc))
            return 2
        if existing == document:
            sys.stdout.write("panel matches %s (%d bytes)\n" % (args.check, len(document.encode("utf-8"))))
            return 0
        sys.stderr.write("tapedeck: panel does NOT match %s\n" % args.check)
        return 1
    out = args.out
    if not out:
        sys.stderr.write("tapedeck: panel needs --out FILE (or --check FILE)\n")
        return 2
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write(document)
    sys.stdout.write("wrote %s (%d bytes)\n" % (out, len(document.encode("utf-8"))))
    return 0


def _cmd_lookup(args):
    if args.body_file:
        with open(args.body_file, "rb") as fh:
            body = fh.read()
    else:
        body = (args.body_text or "").encode("utf-8")

    key = fp.fingerprint(args.method, args.path, body)
    with _open_cassette(args.cassette) as cassette:
        row = cassette.lookup(key)
        nearest = cassette.nearest(args.method, args.path, body) if row is None else None
    if row is None:
        sys.stdout.write(
            json.dumps(
                {"hit": False, "fingerprint": key, "nearest": nearest},
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return 1
    sys.stdout.write(
        json.dumps(
            {"hit": True, "fingerprint": key, "exchange": row},
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n"
    )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="tapedeck",
        description="Record an agent's model traffic, then replay it byte for byte with no network.",
    )
    parser.add_argument("--version", action="version", version="tapedeck " + __version__)
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="run the recording proxy")
    serve.add_argument("--upstream", required=True, help="e.g. http://127.0.0.1:11434")
    serve.add_argument("--cassette", required=True, help="cassette directory (created if absent)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8891)
    serve.add_argument("--session", default="", help="label this capture, used by the report")
    serve.add_argument("--allow-remote", action="store_true", help="permit a non-loopback bind")
    serve.add_argument("--verbose", action="store_true")
    serve.set_defaults(func=_cmd_serve)

    replay = sub.add_parser("replay", help="serve a cassette offline")
    replay.add_argument("--cassette", required=True)
    replay.add_argument("--host", default="127.0.0.1")
    replay.add_argument("--port", type=int, default=8892)
    replay.add_argument("--allow-remote", action="store_true")
    replay.add_argument("--verbose", action="store_true")
    replay.set_defaults(func=_cmd_replay)

    report = sub.add_parser("report", help="totals from a cassette")
    report.add_argument("--cassette", required=True)
    report.add_argument("--json", action="store_true")
    report.set_defaults(func=_cmd_report)

    panel = sub.add_parser("panel", help="render the static panel from a cassette")
    panel.add_argument("--cassette", required=True)
    panel.add_argument("--out", help="write the page here")
    panel.add_argument("--check", help="regenerate and compare against this file")
    panel.set_defaults(func=_cmd_panel)

    lookup = sub.add_parser("lookup", help="ask a cassette for a request; exits 1 on a miss")
    lookup.add_argument("--cassette", required=True)
    lookup.add_argument("--method", default="POST")
    lookup.add_argument("--path", required=True)
    group = lookup.add_mutually_exclusive_group()
    group.add_argument("--body", dest="body_file", help="request body file")
    group.add_argument("--body-text", dest="body_text", help="request body as a string")
    lookup.set_defaults(func=_cmd_lookup)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
