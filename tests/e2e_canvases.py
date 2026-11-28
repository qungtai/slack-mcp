"""Live E2E for canvases.py: create, read, edit and administer canvases, plus the long-form report on Northwind Travel's synthetic MMM numbers.

Canvases are not channel writes; the report posts its link in the E2E channel. Everything is deleted at the end except the report
showcase and its link message, unless --transient is given.
Usage: python3 -I tests/e2e_canvases.py [--transient]
Prints PASS name / FAIL name: reason / SKIP name: reason, exits 1 on any FAIL.
"""
import os
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_ws as live  # noqa: E402
from fixtures import northwind, northwind_plots  # noqa: E402
from live_ws import CHANNEL, SHOWCASE, Skip, check, expect, made  # noqa: E402

from slack_mcp.tools import canvases, plots  # noqa: E402

TAG = "slack-mcp e2e"
REPORT = f"{SHOWCASE} Northwind Travel MMM readout (slack_canvas_report)"
BODY = ("# Launch plan\n\nShip the new fare alerts.\n\n## Scope\n\n- Web\n- Email\n\n## Risks\n\n"
        "| Risk | Owner |\n|---|---|\n| Late copy | Ana |\n\n::: {.callout}\nFreeze is on Friday.\n:::\n\n# Notes\n\nNothing else.")
state = {}


def refused(fn, *words):
    """True when fn raises a ValueError mentioning every word."""
    try:
        fn()
    except ValueError as e:
        return all(w in str(e) for w in words) or f"wrong message: {e}"
    return "accepted bad input"


def money(v):
    return f"${v / 1e6:.2f}M" if abs(v) >= 1e6 else f"${v / 1e3:.0f}k"


def stdlib_png(path, values, w=1200, h=420):
    """Fallback chart image (bars only) when the plot renderer is unavailable."""
    top, rows = max(values), []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            bar = (x * len(values) % w) > w * 0.2 and y > h - 20 - (h - 40) * values[x * len(values) // w] / top
            row += bytes((42, 120, 214) if bar else (252, 252, 251))
        rows.append(bytes(row))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def contribution_png(path, d):
    """The waterfall from the plots fixtures through plots.py, or plain bars when the renderer cannot run."""
    spec = next(s for label, _, s in northwind_plots.showcases() if label == "waterfall")
    try:
        plots.post_plot(save_to=path, **spec)
        return "plots.post_plot waterfall"
    except Exception as e:  # noqa: BLE001 - any renderer problem falls back to the stdlib image
        stdlib_png(path, [d["contrib"][c] for c in d["channels"]])
        return f"stdlib fallback ({type(e).__name__}: {str(e)[:80]})"


def create_and_read():
    out = canvases.slack_create_canvas(f"{TAG} canvas", BODY)
    state["canvas"] = made("canvas", out["canvas_id"])
    got = canvases.slack_read_canvas(out["canvas_id"])
    heads = [(s.get("level"), s.get("heading")) for s in got["sections"]]
    return expect(out["url"].startswith("https://") and got["title"] == f"{TAG} canvas" and got["url"] == out["url"]
                  and got["content"].startswith("# Launch plan") and "Late copy" in got["content"]
                  and heads == [(1, "Launch plan"), (2, "Scope"), (2, "Risks"), (1, "Notes")], (got["sections"], got["content"][:120]))


def section(canvas_id, **criteria):
    return canvases.slack_canvas_admin("sections_lookup", canvas_id=canvas_id, **criteria)["sections"]


def update_batch():
    cid = state["canvas"]
    ids = {s["heading"]: s["section_id"] for s in canvases.slack_read_canvas(cid)["sections"]}
    out = canvases.slack_update_canvas(cid, title=f"{TAG} canvas renamed", sections=[
        {"edit_type": "append", "section_id": ids["Scope"], "content": "Fare alerts for domestic routes only."},
        {"edit_type": "prepend", "section_id": ids["Risks"], "content": "Reviewed on Monday."},
        {"edit_type": "replace", "section_id": ids["Notes"], "content": "# Open questions"},
        {"edit_type": "delete", "section_id": ids["Launch plan"]},
        {"edit_type": "append", "content": "Last line, added at the end."},
        {"edit_type": "prepend", "content": "First line, added at the start."}])
    got = canvases.slack_read_canvas(cid)
    c = got["content"]
    return expect(out["applied"] == 7 and got["title"] == f"{TAG} canvas renamed" and "# Launch plan" not in c and "# Open questions" in c
                  and c.index("Fare alerts") < c.index("Reviewed on Monday") and c.startswith("First line") and c.rstrip().endswith("Last line, added at the end.")
                  and [s["heading"] for s in got["sections"]] == ["Scope", "Risks", "Open questions"], (out, c))


def update_single_form():
    cid = state["canvas"]
    head = canvases.slack_read_canvas(cid)["sections"][0]["section_id"]
    canvases.slack_update_canvas(cid, action="append", section_id=head, content="Single-edit form.")
    return expect("Single-edit form." in canvases.slack_read_canvas(cid)["content"], "edit missing")


def update_failure_reports_progress():
    cid = state["canvas"]
    head = canvases.slack_read_canvas(cid)["sections"][0]["section_id"]
    try:
        canvases.slack_update_canvas(cid, sections=[{"edit_type": "append", "section_id": head, "content": "kept"},
                                                    {"edit_type": "delete", "section_id": "temp:C:doesnotexist"}])
    except RuntimeError as e:
        return expect("edit 2 of 2; the 1 before it were applied" in str(e) and "kept" in canvases.slack_read_canvas(cid)["content"], str(e))
    return "bad section id accepted"


def update_validation():
    cid, calls = state["canvas"], []
    real = canvases.api
    canvases.api = lambda *a, **k: calls.append(a) or {"ok": True}
    try:
        problems = [refused(lambda: canvases.slack_update_canvas(cid), "sections or title"),
                    refused(lambda: canvases.slack_update_canvas(cid, sections=[{"edit_type": "replace", "content": "x"}]), "section_id"),
                    refused(lambda: canvases.slack_update_canvas(cid, sections=[{"edit_type": "append"}]), "content"),
                    refused(lambda: canvases.slack_update_canvas(cid, sections=[{"edit_type": "swap", "content": "x"}]), "edit_type"),
                    refused(lambda: canvases.slack_update_canvas(cid, sections=[{"edit_type": "append", "content": "x"}], action="append", content="y"), "not both")]
    finally:
        canvases.api = real
    bad = [p for p in problems if p is not True]
    return bad[0] if bad else expect(not calls, f"invalid edit reached Slack: {calls}")


def admin():
    cid = state["canvas"]
    tables = section(cid, section_types=["table"])
    callouts = section(cid, section_types=["callout"])
    canvases.slack_canvas_admin("access_set", canvas_id=cid, channel_ids=[CHANNEL], access_level="read")
    canvases.slack_canvas_admin("access_delete", canvas_id=cid, channel_ids=[CHANNEL])
    empty = refused(lambda: canvases.slack_canvas_admin("sections_lookup", canvas_id=cid), "needs: criteria")
    return empty if empty is not True else expect(len(tables) == 1 and len(callouts) == 1, (tables, callouts))


def channel_canvas():
    try:
        out = canvases.slack_canvas_admin("channel_canvas_create", channel_id=CHANNEL, title=f"{TAG} channel canvas", markdown="# temporary")
    except RuntimeError as e:
        if "channel_canvas_already_exists" in str(e):
            raise Skip("the test channel already has a channel canvas; not touching it") from e
        raise
    made("canvas", out["canvas_id"])


def report():
    d = northwind.mmm_results()
    channels = d["channels"]
    best = max(channels, key=lambda c: d["roas"][c])
    media = sum(d["contrib"].values())
    rows = [[c, money(d["spend"][c]), money(d["contrib"][c]), round(d["roas"][c], 2), f"{d['roas_p10'][c]:.2f} to {d['roas_p90'][c]:.2f}",
             round(d["mroas"][c], 2)] for c in channels]
    recent = [[c, round(d["recent_weekly"][c]), round(d["half_life"][c], 2)] for c in channels]
    with tempfile.TemporaryDirectory(prefix="e2e-canvas-") as tmp:
        png = os.path.join(tmp, "contribution.png")
        print(f"     image: {contribution_png(png, d)}")
        sections = [
            {"heading": "Headline", "level": 1,
             "callout": f"**{best} returns the most per dollar** (ROAS {d['roas'][best]:.2f}, p10 {d['roas_p10'][best]:.2f}). "
                        "Shift budget toward it in steps and re-measure."},
            {"columns": [f"**Total spend**\n\n{money(sum(d['spend'].values()))}", f"**Modelled revenue**\n\n{money(d['y_total'])}",
                         f"**Model fit**\n\nR2 {d['r2']:.2f}, holdout MAPE {d['mape_holdout']:.0%}"]},
            {"heading": "Contribution by channel", "images": [{"path": png, "alt": "Waterfall of base and channel contribution"}],
             "markdown": f"Base demand explains {money(d['base_total'])} of {money(d['y_total'])}; paid media adds {money(media)}."},
            {"heading": "Channel scorecard", "table": {"header": ["Channel", "Spend", "Contribution", "ROAS", "ROAS p10 to p90", "Marginal ROAS"],
                                                       "rows": rows, "caption": "Full period, synthetic data"}},
            {"heading": "Run rate and carry-over", "divider": True,
             "table": {"header": ["Channel", "Recent weekly spend", "Half-life (weeks)"], "rows": recent}},
            {"heading": "Next steps", "checklist": [f"Move 10% of the weakest channel's budget to {best} and re-measure",
                                                    {"text": "Pause one channel for four weeks to test its contribution", "done": False},
                                                    {"text": "Refit the model with the new weeks", "done": True}]},
            {"heading": "Weekly fit", "table": {"header": ["Week", "Actual", "Fitted", "Residual", "Residual %"], "caption": "Weekly actual vs fitted (split at 300 cells)",
                                               "rows": [[w.replace("|", "-W"), round(y), round(p), round(y - p), f"{(y - p) / p:+.1%}"]
                                                        for w, y, p in zip(d["weeks"], d["y"], d["pred"])]}},
        ]
        out = canvases.slack_canvas_report(REPORT, sections, channel_id=CHANNEL)
    state["report"] = made("canvas", out["canvas_id"], showcase=True)
    if live.TRANSIENT:
        made("message", out["message_ts"])
    found = {t: len(section(out["canvas_id"], section_types=[t])) for t in ("callout", "flexbox", "table", "h1")}
    return expect(out["url"].startswith("https://") and out["images"] == 1 and out.get("message_ts") and found["callout"] == 1 and found["flexbox"] == 1
                  and found["table"] == 4 and found["h1"] >= 1, (out, found))


def report_readable():
    got = canvases.slack_read_canvas(state["report"])
    heads = [s.get("heading") for s in got["sections"]]
    return expect("Contribution by channel" in heads and "Weekly fit" in heads and "| Channel |" in got["content"] and "![" in got["content"], (heads, got["content"][:200]))


def report_validation():
    calls = []
    real = canvases.api
    canvases.api = lambda *a, **k: calls.append(a) or {"ok": True}
    try:
        problems = [refused(lambda: canvases.slack_canvas_report("bad", [{"columns": ["only"]}], channel_id=CHANNEL), "columns takes 2 to 3"),
                    refused(lambda: canvases.slack_canvas_report("bad", [{"heading": "x", "level": 5}]), "level must be"),
                    refused(lambda: canvases.slack_canvas_report("x" * 256, [{"markdown": "hi"}]), "limit is 255"),
                    refused(lambda: canvases.slack_canvas_report("bad", [{"markdown": "hi"}], channel_as="channel_canvas"), "needs channel_id")]
        try:
            canvases.slack_canvas_report("bad", [{"images": ["/nonexistent/x.png"]}])
            problems.append("missing image accepted")
        except FileNotFoundError:
            pass
    finally:
        canvases.api = real
    bad = [p for p in problems if p is not True]
    return bad[0] if bad else expect(not calls, f"invalid report reached Slack: {calls}")


def main():
    live.clear_showcases()
    check("create_canvas + read_canvas", create_and_read)
    if "canvas" in state:
        for name, fn in [("update_canvas.batch", update_batch), ("update_canvas.single_edit", update_single_form),
                         ("update_canvas.failure_reports_progress", update_failure_reports_progress),
                         ("update_canvas.validation", update_validation), ("canvas_admin", admin)]:
            check(name, fn)
    check("canvas_admin.channel_canvas", channel_canvas)
    check("canvas_report", report)
    if "report" in state:
        check("canvas_report.read_back", report_readable)
    check("canvas_report.validation", report_validation)
    live.finish()


if __name__ == "__main__":
    main()
