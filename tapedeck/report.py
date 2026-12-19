"""Totals from a cassette — measured and estimated kept apart, never blended."""

from . import usage as usage_mod

__all__ = ["summarise", "render_text"]

_MEASURED = "measured"
_ESTIMATED = "estimated"


def _bucket():
    return {
        "exchanges": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_measured": 0.0,
        "cost_estimated": 0.0,
        "unpriced": 0,
        "unmeasured": 0,
        "no_usage": 0,
        "partial": 0,
    }


def _add(dest, row):
    tokens_in = row.get("tokens_in") or 0
    tokens_out = row.get("tokens_out") or 0
    dest["exchanges"] += 1
    dest["tokens_in"] += tokens_in
    dest["tokens_out"] += tokens_out
    usage_kind = row.get("usage_kind") or usage_mod.ABSENT
    if usage_kind == usage_mod.ABSENT:
        dest["no_usage"] += 1
    elif usage_kind == usage_mod.PARTIAL:
        dest["partial"] += 1
    cost = row.get("cost_usd")
    kind = row.get("cost_kind")
    if cost is None:
        if kind == "unmeasured":
            dest["unmeasured"] += 1
        else:
            dest["unpriced"] += 1
    elif kind == _MEASURED:
        dest["cost_measured"] += cost
    elif kind == _ESTIMATED:
        dest["cost_estimated"] += cost
    else:
        dest["unpriced"] += 1
        return


def _export(name, bucket):
    entry = {"name": name}
    entry.update(bucket)
    entry["cost_measured"] = round(bucket["cost_measured"], 6)
    entry["cost_estimated"] = round(bucket["cost_estimated"], 6)
    return entry


def _by_volume(mapping):
    items = [_export(name, bucket) for name, bucket in mapping.items()]
    items.sort(key=lambda item: (-item["exchanges"], item["name"]))
    return items


def _by_day(mapping):
    items = [_export(name, bucket) for name, bucket in mapping.items()]
    items.sort(key=lambda item: item["name"])
    return items


def _money(value):
    return "$%.4f" % (value or 0.0)


def summarise(rows):
    """Aggregate cassette rows into totals by model, by day and by session."""
    rows = sorted(rows, key=lambda r: (r.get("ts") or "", r.get("fingerprint") or ""))
    total = _bucket()
    models = {}
    days = {}
    sessions = {}
    usage_kinds = {usage_mod.MEASURED: 0, usage_mod.PARTIAL: 0, usage_mod.ABSENT: 0}

    for row in rows:
        _add(total, row)
        _add(models.setdefault(row.get("model") or "(no model)", _bucket()), row)
        _add(days.setdefault((row.get("ts") or "")[:10], _bucket()), row)
        _add(sessions.setdefault(row.get("session") or "(unlabelled)", _bucket()), row)
        kind = row.get("usage_kind") or usage_mod.ABSENT
        usage_kinds[kind] = usage_kinds.get(kind, 0) + 1

    return {
        "exchanges": total["exchanges"],
        "tokens_in": total["tokens_in"],
        "tokens_out": total["tokens_out"],
        "cost_measured": round(total["cost_measured"], 6),
        "cost_estimated": round(total["cost_estimated"], 6),
        "unpriced": total["unpriced"],
        "unmeasured": total["unmeasured"],
        "no_usage": total["no_usage"],
        "models": _by_volume(models),
        "days": _by_day(days),
        "sessions": _by_volume(sessions),
        "usage_kinds": usage_kinds,
        "first_ts": rows[0]["ts"] if rows else None,
        "last_ts": rows[-1]["ts"] if rows else None,
    }


def render_text(summary, label=""):
    """Render the summary as plain text, the shape printed by ``tapedeck report``."""
    lines = []
    span = ""
    if summary["first_ts"]:
        span = "  %s .. %s" % (summary["first_ts"][:10], summary["last_ts"][:10])
    head = "tapedeck report"
    if label:
        head += " - " + label
    lines.append("%s  %d exchanges%s" % (head, summary["exchanges"], span))
    lines.append("")

    lines.append(
        "%-28s %5s %9s %9s %11s  %s" % ("model", "ex", "tok in", "tok out", "cost", "usage")
    )
    for item in summary["models"]:
        notes = []
        measured_here = item["exchanges"] - item["no_usage"] - item["partial"]
        if measured_here:
            notes.append("%d measured" % measured_here)
        if item["partial"]:
            notes.append("%d partial" % item["partial"])
        if item["no_usage"]:
            notes.append("%d absent" % item["no_usage"])
        note = ", ".join(notes) or "no usage"
        lines.append(
            "%-28s %5d %9d %9d %11s  %s"
            % (
                item["name"][:28],
                item["exchanges"],
                item["tokens_in"],
                item["tokens_out"],
                _money(item["cost_measured"] + item["cost_estimated"]),
                note,
            )
        )

    lines.append("")
    lines.append("%-12s %5s %9s %9s %11s" % ("day", "ex", "tok in", "tok out", "cost"))
    for item in summary["days"]:
        lines.append(
            "%-12s %5d %9d %9d %11s"
            % (
                item["name"],
                item["exchanges"],
                item["tokens_in"],
                item["tokens_out"],
                _money(item["cost_measured"] + item["cost_estimated"]),
            )
        )

    lines.append("")
    lines.append("%-20s %5s %11s" % ("session", "ex", "cost"))
    for item in summary["sessions"]:
        lines.append(
            "%-20s %5d %11s"
            % (
                item["name"][:20],
                item["exchanges"],
                _money(item["cost_measured"] + item["cost_estimated"]),
            )
        )

    kinds = summary["usage_kinds"]
    lines.append("")
    lines.append(
        "cost: %s measured, %s estimated, %d unpriced, %d without usage"
        " (cost not computed)"
        % (
            _money(summary["cost_measured"]),
            _money(summary["cost_estimated"]),
            summary["unpriced"],
            summary.get("unmeasured", 0),
        )
    )
    lines.append(
        "usage: %d measured, %d partial, %d absent"
        % (
            kinds.get(usage_mod.MEASURED, 0),
            kinds.get(usage_mod.PARTIAL, 0),
            kinds.get(usage_mod.ABSENT, 0),
        )
    )
    return "\n".join(lines)
