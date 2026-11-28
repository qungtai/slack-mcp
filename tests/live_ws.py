"""Shared setup for the live E2E scripts of content, canvases and lists (not a test itself, so tests/e2e.py skips it).

Needs SLACK_MCP_E2E_CHANNEL, also listed in SLACK_MCP_WRITE_CHANNELS. Canvases, lists and files are not channel writes, so each
script registers what it makes with made(); finish() deletes it all. With --transient nothing survives; without it the showcases
(made(..., showcase=True), titled with SHOWCASE) stay so the account keeps one example of each tool.
"""
import os
import sys

from slack_mcp.config import settings
from slack_mcp.webapi import api

CHANNEL = os.environ.get("SLACK_MCP_E2E_CHANNEL", "").strip()
TRANSIENT = "--transient" in sys.argv[1:]
SHOWCASE = "[e2e showcase: workspace]"  # not the other scripts' marker, so clear_showcases never touches their messages

if not CHANNEL or CHANNEL not in (settings.write_channels or ()):
    sys.exit("refusing to run: set SLACK_MCP_E2E_CHANNEL to a channel you can spam and list the same id in SLACK_MCP_WRITE_CHANNELS")

ME = api("auth.test")["user_id"]
failed = []
_made = []  # (kind, id) pairs finish() deletes


def check(name, fn):
    """Run one check. A falsy result, a string result or an exception is a FAIL; a missing scope or paid-plan gate is a SKIP."""
    try:
        result = fn()
    except Skip as e:
        print(f"SKIP {name}: {e}", flush=True)
        return None
    except Exception as e:  # noqa: BLE001 - a failed check must not stop the run
        text = f"{type(e).__name__}: {e}"
        if "missing_scope" in text:
            print(f"SKIP {name}: {text}", flush=True)
        else:
            failed.append(name)
            print(f"FAIL {name}: {text}", flush=True)
        return None
    if result is False or isinstance(result, str):
        failed.append(name)
        print(f"FAIL {name}: {result or 'assertion false'}", flush=True)
    else:
        print(f"PASS {name}", flush=True)
    return result


class Skip(Exception):
    pass


def expect(cond, msg):
    return True if cond else msg


def made(kind, file_id, showcase=False):
    """Register a canvas, list, file or channel message (kind "message", by ts) for deletion; a showcase is kept unless --transient."""
    if TRANSIENT or not showcase:
        _made.append((kind, file_id))
    return file_id


def remove(kind, ident):
    """Delete a canvas, list or file by id, or a channel message by ts; something already gone is fine."""
    method, payload = {"canvas": ("canvases.delete", {"canvas_id": ident}), "message": ("chat.delete", {"channel": CHANNEL, "ts": ident})
                       }.get(kind, ("files.delete", {"file": ident}))
    try:
        api(method, payload)
    except RuntimeError as e:
        if not any(code in str(e) for code in ("file_not_found", "canvas_not_found", "file_deleted", "message_not_found")):
            raise


def clear_showcases():
    """Delete showcase canvases, lists and link messages from earlier runs so only one set remains."""
    for f in api("files.list", {"types": "canvases,lists", "user": ME, "count": 200}, get=True)["files"]:
        if (f.get("title") or "").startswith(SHOWCASE):
            remove("canvas" if f.get("filetype") == "quip" else "list", f["id"])
    for m in api("conversations.history", {"channel": CHANNEL, "limit": 200}, get=True)["messages"]:
        if m.get("user") == ME and SHOWCASE in m.get("text", ""):
            api("chat.delete", {"channel": CHANNEL, "ts": m["ts"]})


def finish():
    for kind, file_id in reversed(_made):
        remove(kind, file_id)
    sys.exit(1 if failed else 0)
