"""Live E2E for tools/channels.py, confined to the E2E channel. Usage: python -I tests/e2e_channels.py [--transient] [--admin]
--admin also opens a DM with the authenticated user and creates, renames and archives a private channel (see run_admin)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_msg as live  # noqa: E402
from live_msg import CHANNEL as C  # noqa: E402
from live_msg import ME, api, check, delete, expect, post, skip

from slack_mcp.tools.channels import TOOLS  # noqa: E402

pins, bookmarks, conversation, history, reactions_list, add_reaction, remove_reaction, create_conversation = (TOOLS[n][0] for n in (
    "slack_pins", "slack_bookmarks", "slack_conversation", "slack_history", "slack_reactions_list", "slack_add_reaction", "slack_remove_reaction",
    "slack_create_conversation"))


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    return False


def test_pins(ts):
    pinned = lambda: any(i.get("message", {}).get("ts") == ts for i in pins("list", channel=C))  # noqa: E731
    try:
        check("pins.add", lambda: expect(pins("add", channel=C, timestamp=ts)["pinned"], "no ack"))
        check("pins.list", lambda: expect(pinned(), "pinned message not listed"))
        check("pins.remove", lambda: (pins("remove", channel=C, timestamp=ts), expect(not pinned(), "still pinned"))[1])
    finally:
        if pinned():
            pins("remove", channel=C, timestamp=ts)


def test_bookmarks():
    state = {}
    listed = lambda: bookmarks("list", channel_id=C)  # noqa: E731
    try:
        def add():
            state["id"] = bookmarks("add", channel_id=C, title="slack-mcp e2e", link="https://example.com", emoji=":link:")["id"]
            return True

        check("bookmarks.add", add)
        if "id" not in state:
            return
        check("bookmarks.edit", lambda: expect(bookmarks("edit", channel_id=C, bookmark_id=state["id"], title="slack-mcp e2e edited")["title"] == "slack-mcp e2e edited", "title not changed"))
        check("bookmarks.list", lambda: expect(any(b["id"] == state["id"] and b["title"] == "slack-mcp e2e edited" for b in listed()), "edited bookmark not listed"))
        check("bookmarks.remove", lambda: (bookmarks("remove", channel_id=C, bookmark_id=state["id"]), expect(all(b["id"] != state["id"] for b in listed()), "still listed"))[1])
    finally:
        if "id" in state and any(b["id"] == state["id"] for b in listed()):
            bookmarks("remove", channel_id=C, bookmark_id=state["id"])


def test_topic_purpose():
    started = time.time()
    before = conversation("info", channel=C)
    topic, purpose = before["topic"]["value"], before["purpose"]["value"]
    try:
        check("conversation.set_topic", lambda: expect(conversation("set_topic", channel=C, topic="slack-mcp e2e topic")["topic"]["value"] == "slack-mcp e2e topic", "topic not set"))
        check("conversation.set_purpose", lambda: expect(conversation("set_purpose", channel=C, purpose="slack-mcp e2e purpose")["purpose"]["value"] == "slack-mcp e2e purpose", "purpose not set"))
    finally:
        conversation("set_topic", channel=C, topic=topic)
        conversation("set_purpose", channel=C, purpose=purpose)
    after = conversation("info", channel=C)
    check("conversation.restore topic/purpose", lambda: expect((after["topic"]["value"], after["purpose"]["value"]) == (topic, purpose), "not restored"))
    # Slack posts a channel_topic / channel_purpose event message for each change above
    for m in api("conversations.history", {"channel": C, "limit": 10}, get=True)["messages"]:
        if m.get("subtype") in ("channel_topic", "channel_purpose") and m.get("user") == ME and float(m["ts"]) >= started:
            delete(m["ts"])


def test_info_members():
    check("conversation.info", lambda: (lambda c: expect(c["id"] == C and c.get("num_members", 0) >= 1, f"unexpected {c.get('name')} {c.get('num_members')}"))(conversation("info", channel=C)))
    check("conversation.members", lambda: (lambda m: expect(ME in m["members"], f"members {m}"))(conversation("members", channel=C)))


def test_history(parent_ts, reply_ts):
    last_read = lambda: conversation("info", channel=C).get("last_read")  # noqa: E731

    def full_history():
        before = last_read()
        r = history("history", channel=C, oldest=str(float(parent_ts) - 1), limit=20)
        m = next((m for m in r["messages"] if m["ts"] == parent_ts), None)
        if not m:
            return "test message not in history"
        if not m.get("blocks") or m["blocks"][0]["type"] != "section":
            return f"blocks missing: {m.get('blocks')}"
        if "reactions" not in m:
            return "reactions missing on reacted message"
        return expect(last_read() == before, f"history moved last_read {before} -> {last_read()}")

    check("history.history (blocks, reactions, read marker untouched)", full_history)

    def replies():
        r = history("replies", channel=C, ts=parent_ts)
        stamps = [m["ts"] for m in r["messages"]]
        return expect(stamps == [parent_ts, reply_ts] and r["messages"][1].get("blocks"), f"unexpected thread {stamps}")

    check("history.replies", replies)
    check("history.limit+cursor", lambda: (lambda r: expect(len(r["messages"]) == 1 and isinstance(r["next_cursor"], str), f"bad page {len(r['messages'])}"))(history("history", channel=C, limit=1)))
    check("history.replies requires ts", lambda: expect(raises(ValueError, lambda: history("replies", channel=C)), "no error without ts"))


def test_reactions(ts):
    def listed():
        return any(i.get("type") == "message" and i["message"].get("ts") == ts for i in reactions_list(limit=50)["items"])

    def add_twice():
        first = add_reaction(C, ts, ":tada:")
        second = add_reaction(C, ts, "tada")  # Slack answers already_reacted; the tool treats it as success
        stored = [r["name"] for r in api("reactions.get", {"channel": C, "timestamp": ts}, get=True)["message"]["reactions"]]
        return expect(first == second == {"channel": C, "ts": ts, "added": "tada"} and "tada" in stored, f"{first} {second} {stored}")

    try:
        check("add_reaction (+duplicate)", add_twice)
        check("reactions_list", lambda: expect(listed(), "reacted message not in reactions.list"))
        check("reactions_list limit is a hard cap", lambda: (lambda r: expect(len(r["items"]) == 1 and r["next_cursor"], f"{len(r['items'])} items, cursor {r['next_cursor']!r}"))(reactions_list(limit=1)))
        check("remove_reaction", lambda: (remove_reaction(C, ts, "tada"), expect(not any(r["name"] == "tada" for r in api(
            "reactions.get", {"channel": C, "timestamp": ts}, get=True)["message"]["reactions"]), "still reacted"))[1])
        check("add_reaction bad emoji", lambda: expect(raises(RuntimeError, lambda: add_reaction(C, ts, "no_such_emoji_zz")), "bad emoji accepted"))
    finally:
        try:
            remove_reaction(C, ts, "tada")
        except RuntimeError as e:
            if "no_reaction" not in str(e):
                raise


def test_create_conversation_input():
    check("create_conversation validation", lambda: expect(
        raises(ValueError, lambda: create_conversation(user_ids=[])) and raises(ValueError, lambda: create_conversation(channel_name="!!!")), "bad input accepted"))


def run_admin():
    """Create a private channel named like the tool's cleaning rules require, rename it and archive it. The guard needs the new id on the write list."""
    name, cid = f"msg-e2e-{int(time.time())}", None
    try:
        out = create_conversation(channel_name=name.upper().replace("-", " "), is_private=True)
        cid = out["channel_id"]
        check("create_conversation (channel)", lambda: expect(out["name"] == name and out["kind"] == "private_channel", out))
        os.environ["SLACK_MCP_WRITE_CHANNELS"] += f",{cid}"
        renamed = conversation("rename", channel=cid, name=name + "-r")
        check("conversation.rename", lambda: expect(renamed["name"] == name + "-r", renamed))
        check("conversation.archive", lambda: expect(conversation("archive", channel=cid)["done"] == "archive", "no ack"))
        check("conversation.unarchive", lambda: expect(conversation("unarchive", channel=cid)["done"] == "unarchive", "no ack"))
    finally:
        if cid:
            conversation("archive", channel=cid)
    previous = os.environ.get("SLACK_MCP_ALLOW_DMS")
    os.environ["SLACK_MCP_ALLOW_DMS"] = "true"  # opening a DM is refused otherwise; this one is the user's own
    try:
        check("create_conversation (DM with self)", lambda: expect(create_conversation(user_ids=[ME])["channel_id"].startswith(("D", "G")), "no DM channel"))
    finally:
        if previous is None:
            del os.environ["SLACK_MCP_ALLOW_DMS"]
        else:
            os.environ["SLACK_MCP_ALLOW_DMS"] = previous


def main():
    parent = reply = None
    try:
        parent = post("slack-mcp e2e: slack_history / slack_pins test thread", blocks=[
            {"type": "section", "text": {"type": "mrkdwn", "text": "slack-mcp e2e: slack_history / slack_pins test thread"}}])
        reply = api("chat.postMessage", {"channel": C, "thread_ts": parent, "text": "reply for slack_history e2e", "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": "reply for slack_history e2e"}}]})["ts"]
        api("reactions.add", {"channel": C, "timestamp": parent, "name": "white_check_mark"})
        test_pins(parent)
        test_bookmarks()
        test_topic_purpose()
        test_info_members()
        test_history(parent, reply)
        test_reactions(parent)
        test_create_conversation_input()
        if "--admin" in sys.argv[1:]:
            run_admin()
        else:
            skip("create_conversation (channel, DM)", "creates and archives a private channel; run with --admin")
    except Exception as e:  # noqa: BLE001 - report the setup failure, still clean up
        live.failed.append("setup")
        print(f"FAIL setup: {type(e).__name__}: {e}")
    finally:
        for ts in (reply, parent):
            if ts:
                delete(ts)
    return live.finish()


if __name__ == "__main__":
    sys.exit(main())
