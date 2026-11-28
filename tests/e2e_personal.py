"""Live E2E for tools/personal.py. Writes touch only the authenticated user's own status, presence, reminders and stars, plus the E2E channel.
Usage: python -I tests/e2e_personal.py [--transient]"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_msg as live  # noqa: E402
from live_msg import CHANNEL, ME, api, check, delete, expect, post, skip  # noqa: E402

from slack_mcp.tools.personal import TOOLS  # noqa: E402

reminders, status, saved, profile, get_presence, mark_read = (
    TOOLS[n][0] for n in ("slack_reminders", "slack_status", "slack_saved", "slack_profile", "slack_get_presence", "slack_mark_read"))


def test_status():
    snap = status("get")
    state = {}

    def set_and_verify():
        status("set_status", text="slack-mcp e2e", emoji="test_tube", expires_in_minutes=10)
        state["now"] = status("get")
        now = state["now"]
        return expect(now["status_text"] == "slack-mcp e2e" and now["status_emoji"] == ":test_tube:" and 0 < now["status_expiration"] - time.time() <= 601,
                      f"unexpected status {now}")

    try:
        check("status.set_status", set_and_verify)
    finally:
        if snap["status_text"] or snap["status_emoji"]:
            exp = snap["status_expiration"] if snap["status_expiration"] > time.time() + 5 else None
            status("set_status", text=snap["status_text"], emoji=snap["status_emoji"], expiration=exp)
        else:
            status("clear_status")
    check("status.restore", lambda: (lambda now: expect((now["status_text"], now["status_emoji"]) == (snap["status_text"], snap["status_emoji"]), f"{now} != {snap}"))(status("get")))

    def presence_round_trip():
        status("set_presence", presence="away")
        try:
            away = status("get")["presence"]
            ok = expect(away.get("presence") == "away", f"expected away, got {away}")
        finally:
            status("set_presence", presence="auto")
        back = status("get")["presence"]
        # auto with no live Slack client connected reads as away, so only the manual flag has to be gone
        return ok if ok is not True else expect(not back.get("manual_away") and (back.get("presence") == "active" or not back.get("connection_count")), f"not restored: {back}")

    if snap["presence"].get("manual_away"):
        skip("status.set_presence", "presence was manually away before the test")
    else:
        check("status.set_presence", presence_round_trip)

    dnd = snap["dnd"]
    in_window = dnd.get("dnd_enabled") and dnd.get("next_dnd_start_ts", 0) <= time.time() < dnd.get("next_dnd_end_ts", 0)
    if dnd.get("snooze_enabled") or in_window:
        skip("status.dnd_snooze", f"DND already active (snooze={dnd.get('snooze_enabled')}, in scheduled window={bool(in_window)})")
        return

    def snooze_round_trip():
        r = status("dnd_snooze", minutes=1)
        try:
            ok = expect(r.get("snooze_enabled") is True and r.get("snooze_remaining", 0) <= 60, f"bad snooze {r}")
            ok = ok if ok is not True else expect(status("get")["dnd"].get("snooze_enabled") is True, "snooze not visible in dnd.info")
        finally:
            status("dnd_end_snooze")
        return ok if ok is not True else expect(status("get")["dnd"].get("snooze_enabled") is False, "snooze still on")

    check("status.dnd_snooze+end", snooze_round_trip)


def test_presence_lookup():
    check("get_presence", lambda: expect(get_presence(ME)["presence"] in ("active", "away"), "no presence"))


def test_reminders():
    rid = {}

    def add():
        r = reminders("add", text="slack-mcp e2e (delete me)", time=int(time.time()) + 86400, recurrence={"frequency": "daily"})
        rid["id"] = r["id"]
        return expect(r["recurring"] is True, f"not recurring {r}")

    check("reminders.add (recurring)", add)
    skip("reminders.add (one-time)", "Slack cannot list, read or delete one-time reminders (reminders.delete answers not_found), so the test would leave one behind")
    if "id" not in rid:
        return
    try:
        check("reminders.list", lambda: expect(any(r["id"] == rid["id"] for r in reminders("list")), "added reminder missing"))
        check("reminders.info", lambda: expect(reminders("info", reminder=rid["id"])["id"] == rid["id"], "wrong reminder"))

        def complete_recurring():
            try:
                reminders("complete", reminder=rid["id"])
            except RuntimeError as e:
                return expect("cannot_complete_recurring" in str(e), str(e))
            return "complete unexpectedly succeeded on a recurring reminder"

        check("reminders.complete (recurring rejects)", complete_recurring)
    finally:
        reminders("delete", reminder=rid["id"])
    check("reminders.delete", lambda: expect(all(r["id"] != rid["id"] for r in reminders("list")), "reminder still listed"))


def test_saved():
    ts = post("slack-mcp e2e saved-for-later probe")

    def listed():
        return any(i.get("message", {}).get("ts") == ts for i in saved("list", limit=200)["items"])

    try:
        check("saved.add", lambda: expect(saved("add", channel=CHANNEL, timestamp=ts)["action"] == "add", "no ack"))
        check("saved.list", lambda: expect(listed(), "starred message not in list"))
        check("saved.list limit is a hard cap", lambda: (lambda r: expect(len(r["items"]) == 1 and r["next_cursor"], f"{len(r['items'])} items, cursor {r['next_cursor']!r}"))(saved("list", limit=1)))
        check("saved.remove", lambda: (saved("remove", channel=CHANNEL, timestamp=ts), expect(not listed(), "still listed"))[1])
    finally:
        if listed():
            saved("remove", channel=CHANNEL, timestamp=ts)
        delete(ts)


def test_profile():
    check("profile.get", lambda: (lambda p: expect(bool(p.get("real_name")) and "status_text" in p, f"thin profile {sorted(p)}"))(profile("get")))
    check("profile.get(user)", lambda: expect(bool(profile("get", user=ME).get("real_name")), "no name"))

    def noop_set():
        before = profile("get")
        after = profile("set", title=before.get("title", ""))
        return expect(after.get("title") == before.get("title") and after.get("phone") == before.get("phone"), "profile changed by no-op set")

    check("profile.set (no-op on title)", noop_set)

    def rejects_bad():
        try:
            profile("set", status_text="x")
        except ValueError:
            return True
        return "unsupported field accepted"

    check("profile.set validation", rejects_bad)


def test_mark_read():
    ts = post("slack-mcp e2e mark_read probe")
    try:
        def mark():
            out = mark_read(CHANNEL, ts)
            last_read = api("conversations.info", {"channel": CHANNEL}, get=True)["channel"].get("last_read")
            return expect(out == {"channel": CHANNEL, "read_up_to": ts} and float(last_read) >= float(ts), f"{out}, last_read {last_read}")

        check("mark_read", mark)
    finally:
        delete(ts)


def main():
    for t in (test_status, test_presence_lookup, test_reminders, test_saved, test_profile, test_mark_read):
        try:
            t()
        except Exception as e:  # noqa: BLE001 - report and carry on with the next group
            live.failed.append(t.__name__)
            print(f"FAIL {t.__name__}: unhandled {type(e).__name__}: {e}")
    return live.finish()


if __name__ == "__main__":
    sys.exit(main())
