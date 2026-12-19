"""The panel: one static page, drawn from the cassette.

Same rule as the rest of the tool: the page is a view, never a source. It is a
pure function of the index — no clock, no dictionary order, no floating-point
drift — so regenerating it from the same cassette produces the same bytes, and
that is a gate rather than a hope.
"""

import html

from . import report as report_mod

__all__ = ["render"]

_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; padding: 32px; background: #0e1116; color: #d7dde5;
       font: 14px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
h1 { font-size: 18px; margin: 0 0 4px; letter-spacing: .02em; }
p.sub { margin: 0 0 28px; color: #7d8894; }
h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .14em;
     color: #7d8894; margin: 32px 0 10px; font-weight: 600; }
table { border-collapse: collapse; width: 100%; max-width: 900px; }
th { text-align: left; font-weight: 600; color: #7d8894; font-size: 12px;
     padding: 4px 10px 4px 0; border-bottom: 1px solid #232a33; }
td { padding: 5px 10px 5px 0; border-bottom: 1px solid #171d24; white-space: nowrap; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
td.bar { width: 40%; }
span.bar { display: block; height: 8px; background: #4f8ef7; min-width: 2px; }
span.bar.est { background: #c08a2e; }
.miss { color: #d0604a; }
.note { color: #7d8894; margin-top: 26px; font-size: 12px; }
"""


def _e(value):
    return html.escape("" if value is None else str(value), quote=True)


def _money(value):
    return "$%.4f" % (value or 0.0)


def _bar(value, ceiling, extra=""):
    if ceiling <= 0:
        width = 0
    else:
        width = int(round(100.0 * value / ceiling))
    return '<span class="bar%s" style="width:%d%%"></span>' % (extra, width)


def render(summary, meta=None):
    """Render the whole panel as one self-contained HTML document."""
    meta = meta or {}
    label = meta.get("label") or "(unlabelled capture)"
    upstream = meta.get("upstream") or "(not recorded)"

    span = ""
    if summary["first_ts"]:
        span = "%s .. %s" % (summary["first_ts"][:10], summary["last_ts"][:10])

    parts = []
    parts.append("<!doctype html>")
    parts.append('<html lang="en"><head><meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    parts.append("<title>tapedeck - %s</title>" % _e(label))
    parts.append("<style>%s</style>" % _STYLE)
    parts.append("</head><body>")
    parts.append("<h1>tapedeck</h1>")
    parts.append(
        "<p class=sub>%s &middot; %d exchanges &middot; %s &middot; upstream %s</p>"
        % (_e(label), summary["exchanges"], _e(span), _e(upstream))
    )

    parts.append("<h2>spend</h2>")
    parts.append("<table><tr><th>kind</th><th class=num>usd</th><th>share</th></tr>")
    measured = summary["cost_measured"]
    estimated = summary["cost_estimated"]
    ceiling = max(measured, estimated, 0.0)
    parts.append(
        "<tr><td>measured</td><td class=num>%s</td><td class=bar>%s</td></tr>"
        % (_money(measured), _bar(measured, ceiling))
    )
    parts.append(
        "<tr><td>estimated</td><td class=num>%s</td><td class=bar>%s</td></tr>"
        % (_money(estimated), _bar(estimated, ceiling, " est"))
    )
    parts.append(
        "<tr><td>unpriced</td><td class=num>%d</td><td class=bar><span class='bar miss'"
        ' style="width:%d%%"></span></td></tr>'
        % (summary["unpriced"], 100 if summary["unpriced"] else 0)
    )
    unmeasured = summary.get("unmeasured", 0)
    if unmeasured:
        parts.append(
            "<tr><td>without usage</td><td class=num>%d</td><td class=bar"
            "><span class='bar miss' style=\"width:100%%\"></span></td></tr>" % unmeasured
        )
    parts.append("</table>")

    parts.append("<h2>by model</h2>")
    parts.append(
        "<table><tr><th>model</th><th class=num>ex</th><th class=num>tok in</th>"
        "<th class=num>tok out</th><th class=num>cost</th><th>volume</th></tr>"
    )
    model_ceiling = max([item["exchanges"] for item in summary["models"]] or [0])
    for item in summary["models"]:
        parts.append(
            "<tr><td>%s</td><td class=num>%d</td><td class=num>%d</td>"
            "<td class=num>%d</td><td class=num>%s</td><td class=bar>%s</td></tr>"
            % (
                _e(item["name"]),
                item["exchanges"],
                item["tokens_in"],
                item["tokens_out"],
                _money(item["cost_measured"] + item["cost_estimated"]),
                _bar(item["exchanges"], model_ceiling),
            )
        )
    parts.append("</table>")

    parts.append("<h2>by day</h2>")
    parts.append(
        "<table><tr><th>day</th><th class=num>ex</th><th class=num>tok in</th>"
        "<th class=num>tok out</th><th class=num>cost</th></tr>"
    )
    for item in summary["days"]:
        parts.append(
            "<tr><td>%s</td><td class=num>%d</td><td class=num>%d</td>"
            "<td class=num>%d</td><td class=num>%s</td></tr>"
            % (
                _e(item["name"]),
                item["exchanges"],
                item["tokens_in"],
                item["tokens_out"],
                _money(item["cost_measured"] + item["cost_estimated"]),
            )
        )
    parts.append("</table>")

    parts.append("<h2>usage accounting</h2>")
    kinds = summary["usage_kinds"]
    parts.append("<table><tr><th>kind</th><th class=num>exchanges</th></tr>")
    for name in ("measured", "partial", "absent"):
        parts.append("<tr><td>%s</td><td class=num>%d</td></tr>" % (name, kinds.get(name, 0)))
    parts.append("</table>")

    parts.append(
        "<p class=note>Generated from the cassette index by <code>tapedeck panel</code>."
        " Tokens are the endpoint's own usage fields; where it reported none the row is"
        " <em>absent</em> and nothing was estimated.</p>"
    )
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def render_from_cassette(cassette):
    """Convenience: summarise a Cassette and render its panel."""
    return render(report_mod.summarise(cassette.rows()), cassette.meta())
