"""Live E2E for tools/plots.py. Renders one image per chart type from the synthetic Northwind Travel fixtures and posts them to the E2E channel.
Showcase images stay unless you pass --transient, which deletes every message and file this run posted.

Needs SLACK_MCP_E2E_CHANNEL, also listed in SLACK_MCP_WRITE_CHANNELS. Usage: python tests/e2e_plots.py [--transient]
Prints PASS name / FAIL name: reason / SKIP name: reason, exits 1 on any FAIL.
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fixtures import northwind_plots  # noqa: E402

from slack_mcp.config import settings  # noqa: E402
from slack_mcp.tools import plots  # noqa: E402
from slack_mcp.webapi import api  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
CHANNEL = os.environ.get("SLACK_MCP_E2E_CHANNEL", "").strip()
MAX_PNG_BYTES = 2_000_000
failed = []
posted = []  # (ts, file_id) of showcase images, kept unless --transient
scratch = []  # thread test messages and their files, always deleted


def report(name, problem=None):
    if problem:
        failed.append(name)
        print(f"FAIL {name}: {problem}")
    else:
        print(f"PASS {name}")


def run(name, fn):
    try:
        problem = fn()
    except Exception as e:  # noqa: BLE001 - a failing check must not stop the others
        problem = f"{type(e).__name__}: {e}"
    report(name, problem if isinstance(problem, str) else None)


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else None


def history(limit):
    return api("conversations.history", {"channel": CHANNEL, "limit": limit}, get=True)["messages"]


def check_showcase(label, context, spec, tmp):
    path = os.path.join(tmp, f"{label.replace(' ', '_')}-{len(posted)}.png")

    def render_and_post():
        out = plots.post_plot(channel_id=CHANNEL, save_to=path, text=f"slack_post_plot ({label}): {context}", **spec)
        posted.append((out["ts"], out["file_id"]))
        size = png_size(path)
        if size != (1600, 900):
            return f"image is {size}, expected (1600, 900)"
        if os.path.getsize(path) > MAX_PNG_BYTES:
            return f"png is {os.path.getsize(path)} bytes, over {MAX_PNG_BYTES}"
        msg = next((m for m in history(10) if m["ts"] == out["ts"]), None)
        if not msg:
            return "posted message not found in history"
        image = next((b for b in msg.get("blocks", []) if b["type"] == "image"), None)
        if not image or "slack_file" not in image or not image.get("alt_text", "").startswith(spec["type"].replace("_", " ")):
            return f"image block wrong: {image}"
        shared = api("files.info", {"file": out["file_id"]}, get=True)["file"]
        visible = shared.get("channels", []) + shared.get("groups", []) + shared.get("ims", [])
        return None if visible == [CHANNEL] else f"file should only be shared into the E2E channel, got {visible}"

    run(f"post_plot.{label}", render_and_post)


def cleanup(items):
    for ts, file_id in items:
        for method, payload in [("chat.delete", {"channel": CHANNEL, "ts": ts})] + ([("files.delete", {"file": file_id})] if file_id else []):
            try:
                api(method, payload)
            except RuntimeError as e:
                print(f"warn: {method} {ts}: {e}")


def main():
    transient = "--transient" in sys.argv
    if not CHANNEL or CHANNEL not in (settings.write_channels or ()):
        sys.exit("refusing to run: set SLACK_MCP_E2E_CHANNEL and list it in SLACK_MCP_WRITE_CHANNELS")
    shown = northwind_plots.showcases()
    by_label = {label: spec for label, _context, spec in shown}
    with tempfile.TemporaryDirectory(prefix="e2e-plots-") as tmp:
        try:
            for label, context, spec in shown:
                check_showcase(label, context, spec, tmp)

            def bad_spec_posts_nothing():
                before = history(1)[0]["ts"]
                try:
                    plots.post_plot(channel_id=CHANNEL, type="waterfall", title="bad", steps=[{"label": "a", "value": 1}, {"label": "t", "kind": "total", "value": 5}])
                except ValueError as e:
                    return None if "running sum" in str(e) and history(1)[0]["ts"] == before else f"unexpected {e}"
                return "invalid spec was accepted"

            run("post_plot.invalid spec posts nothing", bad_spec_posts_nothing)

            def render_only():
                path = os.path.join(tmp, "only.png")
                out = plots.post_plot(save_to=path, **by_label["waterfall"])
                return None if out["path"] == path and png_size(path) == (1600, 900) and "ts" not in out else f"unexpected {out}"

            run("post_plot.render only (save_to)", render_only)

            def thread_reply():
                root = api("chat.postMessage", {"channel": CHANNEL, "text": "slack_post_plot e2e thread root (transient)"})["ts"]
                scratch.append((root, None))
                out = plots.post_plot(channel_id=CHANNEL, thread_ts=root, **by_label["response_curve"])
                scratch.append((out["ts"], out["file_id"]))
                replies = api("conversations.replies", {"channel": CHANNEL, "ts": root}, get=True)["messages"]
                return None if [m["ts"] for m in replies] == [root, out["ts"]] else "image reply not in thread"

            run("post_plot.thread_ts", thread_reply)
        finally:
            cleanup(scratch + (posted if transient else []))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
