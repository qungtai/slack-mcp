"""Shared setup for the live E2E scripts of messages, personal, channels and reading (not a test itself, so tests/e2e.py skips it).

Needs SLACK_MCP_E2E_CHANNEL, also listed in SLACK_MCP_WRITE_CHANNELS. With --transient every run cleans up after itself;
without it the showcase messages (marked SHOWCASE) stay so the channel keeps one visible example of each tool.
"""
import os
import struct
import sys
import zlib

from slack_mcp.config import settings
from slack_mcp.webapi import api

CHANNEL = os.environ.get("SLACK_MCP_E2E_CHANNEL", "").strip()
TRANSIENT = "--transient" in sys.argv[1:]
SHOWCASE = "[e2e showcase]"

if not CHANNEL or CHANNEL not in (settings.write_channels or ()):
    sys.exit("refusing to run: set SLACK_MCP_E2E_CHANNEL to a channel you can spam and list the same id in SLACK_MCP_WRITE_CHANNELS")

ME = api("auth.test")["user_id"]
failed = []


def check(name, fn):
    """Run one check. A falsy result, a string result or an exception is a FAIL; a missing scope is a SKIP."""
    try:
        result = fn()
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


def skip(name, reason):
    print(f"SKIP {name}: {reason}", flush=True)


def expect(cond, msg):
    return True if cond else msg


def post(text, **extra):
    return api("chat.postMessage", {"channel": CHANNEL, "text": text, **extra})["ts"]


def delete(ts):
    api("chat.delete", {"channel": CHANNEL, "ts": ts})


def fetch(ts, **extra):
    """The stored message, as conversations.history returns it."""
    resp = api("conversations.history", {"channel": CHANNEL, "latest": ts, "inclusive": True, "limit": 1, **extra}, get=True)
    msg = resp["messages"][0]
    assert msg["ts"] == ts, f"history returned {msg['ts']}, expected {ts}"
    return msg


def tidy(*timestamps):
    """Delete showcase messages when running transient; plain test messages are deleted by their own check."""
    if TRANSIENT:
        for ts in timestamps:
            delete(ts)


def clear_showcases():
    """Remove showcase messages (and the images they uploaded) from earlier runs so the channel keeps one set."""
    history = api("conversations.history", {"channel": CHANNEL, "limit": 200}, get=True)["messages"]
    for m in history:
        if m.get("user") == ME and SHOWCASE in m.get("text", ""):
            thread = api("conversations.replies", {"channel": CHANNEL, "ts": m["ts"], "limit": 100}, get=True)["messages"] if m.get("reply_count") else [m]
            for msg in thread:
                for b in msg.get("blocks", []):
                    if b["type"] == "image" and b.get("slack_file", {}).get("id"):
                        api("files.delete", {"file": b["slack_file"]["id"]})
            for msg in reversed(thread):
                delete(msg["ts"])


def make_png(path, values, w=720, h=300):
    """A plain bar image written with the standard library only."""
    top, bw = max(values), w // (len(values) * 2 + 1)
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            i = x // bw
            bar = i % 2 == 1 and i // 2 < len(values) and y >= h - int(values[i // 2] / top * (h - 20))
            raw += bytes((24, 90, 160) if bar else (247, 249, 252))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


def finish():
    print(f"DONE: {len(failed)} failed" + (f" ({', '.join(failed)})" if failed else ""))
    return 1 if failed else 0
