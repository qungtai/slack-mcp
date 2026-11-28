"""Live E2E for tools/reading.py and tools/files.py, in the E2E channel (reads elsewhere leave no trace). Usage: python -I tests/e2e_reading.py [--transient]"""
import base64
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_msg as live  # noqa: E402
from live_msg import CHANNEL as C  # noqa: E402
from live_msg import ME, api, check, delete, expect, make_png, post, skip

from slack_mcp.tools import files, reading  # noqa: E402


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    return False


def test_channel_and_thread(parent, reply, reply2):
    def detailed():
        out = reading.read_channel(C, limit=20, oldest=str(float(parent) - 1))
        msg = next((m for m in out["messages"] if m["ts"] == parent), None)
        if not msg:
            return "test message not read"
        who = reading.Directory().name(ME)
        ok = (msg["user"] == who and msg["user_id"] == ME and f"@{who}" in msg["text"] and "<@" not in msg["text"]
              and msg["thread"] == {"ts": parent, "replies": 2} and msg["reactions"] == [{"name": "white_check_mark", "count": 1}]
              and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC", msg["time"]) and out["channel"] == C)
        return expect(ok, msg)

    check("read_channel detailed (names, mentions, thread, reactions)", detailed)
    check("read_channel concise", lambda: expect(
        set(reading.read_channel(C, limit=1, response_format="concise")["messages"][0]) == {"ts", "time", "user", "text"}, "concise has extras"))

    def paging():
        first = reading.read_channel(C, limit=1)
        second = reading.read_channel(C, limit=1, cursor=first["next_cursor"])
        return expect(first["has_more"] and first["next_cursor"] and second["messages"][0]["ts"] != first["messages"][0]["ts"], "cursor did not advance")

    check("read_channel limit + cursor", paging)
    def time_range():
        got = [m["ts"] for m in reading.read_channel(C, oldest=str(float(parent) - 0.001), latest=str(float(parent) + 0.001))["messages"]]
        return expect(got == [parent], f"range returned {got}, expected [{parent}]")

    check("read_channel time range", time_range)
    check("read_channel rejects limit 101", lambda: expect(raises(ValueError, lambda: reading.read_channel(C, limit=101)), "accepted"))

    def thread():
        out = reading.read_thread(C, parent)
        return expect([m["ts"] for m in out["messages"]] == [parent, reply, reply2] and out["messages"][1]["thread"] == {"ts": parent}
                      and out["messages"][1]["text"] == "reply for read_thread e2e", out["messages"])

    def thread_paging():
        first = reading.read_thread(C, parent, limit=1, response_format="concise")
        second = reading.read_thread(C, parent, limit=1, cursor=first["next_cursor"], response_format="concise")
        return expect(first["has_more"] and first["next_cursor"] and reply2 in [m["ts"] for m in second["messages"]] and set(first["messages"][0]) == {"ts", "time", "user", "text"},
                      (first, second))

    check("read_thread", thread)
    check("read_thread limit + cursor (concise)", thread_paging)


def test_user_dm_read():
    ims = api("users.conversations", {"types": "im", "limit": 1}, get=True)["channels"]
    if not ims:
        skip("read_channel via user id", "the user has no open DM")
        return
    im = ims[0]

    def dm():
        out = reading.read_channel(im["user"], limit=1)
        return expect(out["channel"] == im["id"] and "messages" in out, "wrong channel")

    check("read_channel via user id (DM, read only)", dm)
    check("read_channel via user id without a DM", lambda: expect(raises(ValueError, lambda: reading.read_channel("U00000000")), "no error"))


def test_reactions(ts):
    api("reactions.add", {"channel": C, "timestamp": ts, "name": "eyes"})
    try:
        def reactions():
            out = reading.get_reactions(C, ts)
            names = {r["name"]: r for r in out["reactions"]}
            who = reading.Directory().name(ME)
            return expect(names["eyes"]["count"] == 1 and names["eyes"]["users"] == [{"id": ME, "name": who}], out)

        check("get_reactions", reactions)
    finally:
        api("reactions.remove", {"channel": C, "timestamp": ts, "name": "eyes"})
    bare = post("slack-mcp e2e: no reactions here")
    try:
        check("get_reactions (none)", lambda: expect(reading.get_reactions(C, bare) == {"channel": C, "ts": bare, "reactions": [], "message": "no reactions"}, "unexpected"))
    finally:
        delete(bare)


def test_members_and_channels():
    def members():
        detailed = reading.list_channel_members(C)
        mine = next((m for m in detailed["members"] if m["id"] == ME), None)
        return expect(mine and mine["real_name"] and mine["is_bot"] is False, detailed)

    check("list_channel_members detailed", members)
    check("list_channel_members concise", lambda: expect(
        set(reading.list_channel_members(C, response_format="concise")["members"][0]) == {"id", "username", "display_name"}, "concise fields"))
    check("list_channel_members ids_only", lambda: expect(ME in reading.list_channel_members(C, response_format="ids_only")["members"], "me missing"))
    check("list_channel_members limit over 30", lambda: expect(raises(ValueError, lambda: reading.list_channel_members(C, limit=31)), "accepted"))

    name = api("conversations.info", {"channel": C}, get=True)["channel"]["name"]

    def listing():
        out = reading.list_user_channels(types="public_channel,private_channel", name_prefix=name[:6].upper(), limit=200)
        mine = next((c for c in out["channels"] if c["id"] == C), None)
        return expect(mine and mine["name"] == name and mine["type"] in ("private_channel", "public_channel") and mine["slack_connect"] is False, out["channels"][:3])

    check("list_user_channels full + prefix", listing)
    check("list_user_channels ids_only", lambda: expect(C in reading.list_user_channels(format="ids_only", limit=200, name_prefix=name)["channels"], "id missing"))
    check("list_user_channels names_only", lambda: expect(name in reading.list_user_channels(format="names_only", limit=200, name_prefix=name)["channels"], "name missing"))
    check("list_user_channels internal", lambda: expect(C in [c["id"] for c in reading.list_user_channels(shared="internal", name_prefix=name, limit=200)["channels"]], "filtered out"))
    check("list_user_channels slack_connect excludes it", lambda: expect(C not in [c["id"] for c in reading.list_user_channels(shared="slack_connect", name_prefix=name, limit=200)["channels"]], "listed"))

    def paging():
        first = reading.list_user_channels(limit=1)
        return expect(len(first["channels"]) >= 1 and (not first["next_cursor"] or reading.list_user_channels(limit=1, cursor=first["next_cursor"])["channels"]), first)

    check("list_user_channels limit + cursor", paging)

    def dms():
        out = reading.list_user_channels(types="im,mpim", limit=5)
        return expect(all(c["type"] in ("im", "mpim") and c["name"] for c in out["channels"]), out)

    check("list_user_channels im,mpim named", dms)
    check("list_user_channels bad type", lambda: expect(raises(ValueError, lambda: reading.list_user_channels(types="channel")), "accepted"))


def test_files():
    created = []
    with tempfile.TemporaryDirectory() as d:
        text_path, png_path = os.path.join(d, "notes.txt"), os.path.join(d, "bars.png")
        with open(text_path, "w", encoding="utf-8") as f:
            f.write("slack-mcp e2e file body\nline two")
        make_png(png_path, [3, 5, 2])
        try:
            def upload():
                out = files.upload_to_channel(C, text_path, title="notes", initial_comment="slack-mcp e2e upload")
                created.append(out["file_id"])
                return expect(out["channel_id"] == C and out["file_id"].startswith("F"), out)

            check("upload_file", upload)
            if not created:
                return
            text_id = created[0]
            check("read_file text", lambda: (lambda out: expect(
                out["format"] == "text" and re.fullmatch(r"<(file_content_[0-9a-f]{8})>\nslack-mcp e2e file body\nline two\n</\1>", out["content"]) and out["name"] == "notes.txt", out))(
                    reading.read_file(text_id)))

            def unshared():
                out = files.upload_unshared(png_path)
                created.append(out["file_id"])
                return expect(out["permalink"].startswith("https://") and out["file_id"].startswith("F"), out)

            check("upload_unshared", unshared)

            def binary():
                out = reading.read_file(created[-1])
                with open(png_path, "rb") as f:
                    return expect(out["format"] == "base64" and out["mimetype"] == "image/png" and base64.b64decode(out["content"]) == f.read(), "png bytes differ")

            if len(created) > 1:
                check("read_file binary", binary)

            def download():
                out = files.download_file(text_id, d)
                with open(out["path"], encoding="utf-8") as f:
                    return expect(f.read() == "slack-mcp e2e file body\nline two" and out["name"] == "notes.txt" and out["size"] == 31, out)

            check("download_file", download)
            check("read_file missing id", lambda: expect(raises(RuntimeError, lambda: reading.read_file("F00000000")), "no error"))
        finally:
            for file_id in created:
                api("files.delete", {"file": file_id})
    # the upload posted a message with the file; deleting the file removes its content, so clear the shell message too
    for m in api("conversations.history", {"channel": C, "limit": 10}, get=True)["messages"]:
        if m.get("user") == ME and m.get("text") == "slack-mcp e2e upload":
            delete(m["ts"])


def main():
    parent = reply = reply2 = None
    try:
        parent = post(f"slack-mcp e2e: read_channel test, hello <@{ME}>")
        reply = api("chat.postMessage", {"channel": C, "thread_ts": parent, "text": "reply for read_thread e2e"})["ts"]
        reply2 = api("chat.postMessage", {"channel": C, "thread_ts": parent, "text": "second reply for read_thread e2e"})["ts"]
        api("reactions.add", {"channel": C, "timestamp": parent, "name": "white_check_mark"})
        test_channel_and_thread(parent, reply, reply2)
        test_user_dm_read()
        test_reactions(parent)
        test_members_and_channels()
        test_files()
    except Exception as e:  # noqa: BLE001 - report the setup failure, still clean up
        live.failed.append("setup")
        print(f"FAIL setup: {type(e).__name__}: {e}")
    finally:
        for ts in (reply2, reply, parent):
            if ts:
                delete(ts)
    return live.finish()


if __name__ == "__main__":
    sys.exit(main())
