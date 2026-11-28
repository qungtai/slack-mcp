"""Live E2E for lists.py: the raw list tools, the name-based list tools, comments and the task board.

Lists are not channel writes. Every list is deleted at the end; the launch tracker stays as a showcase unless --transient is given.
Usage: python3 -I tests/e2e_lists.py [--transient]
Prints PASS name / FAIL name: reason / SKIP name: reason, exits 1 on any FAIL.
"""
import csv
import io
import os
import sys
import time
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_ws as live  # noqa: E402
from live_ws import CHANNEL, ME, Skip, check, expect, made  # noqa: E402

from slack_mcp.tools import lists  # noqa: E402
from slack_mcp.webapi import api  # noqa: E402

TITLE = f"{live.SHOWCASE} Launch tracker (slack_create_list)"
state = {}


def rich(text):
    return lists._rich_text(text)


def refused(fn, *words):
    """True when fn raises a ValueError mentioning every word."""
    try:
        fn()
    except ValueError as e:
        return all(w in str(e) for w in words) or f"wrong message: {e}"
    return "accepted bad input"


def read(**kw):
    return lists.slack_read_list(list_id=state["list"], **kw)


def raw_list_items():
    made_ = api("slackLists.create", {"name": "slack-mcp e2e raw list", "schema": [
        {"key": "task", "name": "Task", "type": "text", "is_primary_column": True},
        {"key": "status", "name": "Status", "type": "select",
         "options": {"choices": [{"value": "todo", "label": "Todo", "color": "red"}, {"value": "done", "label": "Done", "color": "green"}]}}]})
    lid = made("list", made_["list_id"])
    col = {c["key"]: c["id"] for c in made_["list_metadata"]["schema"]}
    first = lists.slack_list_items("create", list_id=lid, initial_fields=[
        {"column_id": col["task"], "rich_text": rich("first")}, {"column_id": col["status"], "select": ["todo"]}])["item"]["id"]
    lists.slack_list_items("update", list_id=lid, cells=[{"row_id": first, "column_id": col["status"], "select": ["done"]}])
    info = lists.slack_list_items("info", list_id=lid, id=first)
    extra = [lists.slack_list_items("create", list_id=lid, initial_fields=[{"column_id": col["task"], "rich_text": rich(t)}])["item"]["id"]
             for t in ("second", "third")]
    listed = lists.slack_list_items("list", list_id=lid)["items"]
    lists.slack_list_items("delete", list_id=lid, id=first)
    lists.slack_list_items("delete_multiple", list_id=lid, ids=extra)
    left = lists.slack_list_items("list", list_id=lid)["items"]
    lists.slack_list_items("create", list_id=lid, initial_fields=[{"column_id": col["task"], "rich_text": rich("export me")}])
    job = lists.slack_list_items("download_start", list_id=lid, format="json")["job_id"]
    for _ in range(10):
        got = lists.slack_list_items("download_get", list_id=lid, job_id=job, format="json")
        if got.get("status") == "COMPLETED":
            break
        time.sleep(1.5)
    lists.slack_list_items("access_set", list_id=lid, channel_ids=[CHANNEL], access_level="read")
    lists.slack_list_items("access_delete", list_id=lid, channel_ids=[CHANNEL])
    return expect("done" in str(info) and len(listed) == 3 and left == [] and got.get("download_url"), (info, len(listed), left, got))


def create_list():
    out = lists.slack_create_list(TITLE, description="Synthetic launch plan for Northwind Travel", columns=[
        {"name": "Task", "type": "text"}, {"name": "Notes", "type": "rich_text"},
        {"name": "Status", "type": "select", "options": ["To do", {"label": "In progress", "color": "blue"}, {"label": "Done", "value": "done"}]},
        {"name": "Tags", "type": "multi_select", "options": {"choices": [{"label": "Web"}, {"label": "Email"}, {"label": "Paid"}]}},
        {"name": "Due", "type": "date"}, {"name": "Owner", "type": "user"}, {"name": "Shipped", "type": "checkbox"},
        {"name": "Budget", "type": "currency"}, {"name": "Score", "type": "number"}, {"name": "Priority", "type": "rating"},
        {"name": "Contact", "type": "email"}, {"name": "Phone", "type": "phone"}, {"name": "Home channel", "type": "channel"}])
    state["list"] = made("list", out["list_id"], showcase=True)
    keys = [c["key"] for c in out["columns"]]
    return expect(out["url"].startswith("https://") and keys[:3] == ["task", "notes", "status"] and "home_channel" in keys, out)


def schema_only():
    out = read(schema_only=True)
    types = {c["name"]: c["type"] for c in out["columns"]}
    return expect(out["title"] == TITLE and "content" not in out and types["Status"] == "select" and types["Shipped"] == "checkbox", out)


def add_records():
    first = lists.slack_add_list_record(state["list"], {
        "task": "Write launch brief", "NOTES": "Draft in [the doc](https://example.com/brief), owner <@%s>" % ME, "status": "in progress",
        "Tags": ["web", "Paid"], "due": "2026-12-08", "Owner": ME, "Shipped": False, "Budget": 1200.5, "Score": 7, "Priority": 4,
        "Contact": "pm@example.com", "Phone": "+1-555-123-4567", "Home channel": CHANNEL})
    state["first"] = first["record_id"]
    row = first["record"]
    state["second"] = lists.slack_add_list_record(state["list"], {"Task": "Book the venue", "Status": "To do", "Due": "2026-12-20"})["record_id"]
    state["third"] = lists.slack_add_list_record(state["list"], {"Task": "Send invitations", "Status": "done", "Shipped": True})["record_id"]
    return expect(row["Status"] == "In progress" and row["Tags"] == "Web, Paid" and row["Due"] == "2026-12-08" and row["Shipped"] == "false"
                  and row["Score"] == "7" and "[the doc](https://example.com/brief)" in row["Notes"] and f"<@{ME}>" in row["Owner"]
                  and row["Home channel"] == f"<#{CHANNEL}>", row)


def read_markdown_and_csv():
    md = read()
    rows = [line for line in md["content"].splitlines()[2:]]
    csv_out = read(format="csv")
    parsed = list(csv.reader(io.StringIO(csv_out["content"])))
    by_id = {r[0]: r for r in parsed[1:]}
    return expect(md["count"] == 3 and len(rows) == 3 and md["content"].startswith("| Record ID | Task |") and parsed[0][:3] == ["Record ID", "Task", "Notes"]
                  and by_id[state["third"]][parsed[0].index("Shipped")] == "true" and md["url"].startswith("https://"), (md["content"][:300], parsed[:2]))


def pagination():
    page = read(limit=2)
    more = read(limit=2, cursor=page.get("next_cursor"))
    return expect(page["count"] == 2 and page.get("next_cursor") and more["count"] == 1 and "next_cursor" not in more, (page["count"], more["count"]))


def update_record():
    out = lists.slack_update_list_record(state["list"], state["first"], {
        "Status": "Done", "shipped": True, "Score": "9", "Tags": [], "Notes": "", "Due": None})
    row = out["record"]
    return expect(row["Status"] == "Done" and row["Shipped"] == "true" and row["Score"] == "9" and "Tags" not in row and "Notes" not in row
                  and "Due" not in row and row["Task"] == "Write launch brief", row)


def subtask():
    sub = lists.slack_add_list_record(state["list"], {"Task": "Pick a date"}, parent_record_id=state["second"])
    md = read()["content"]
    return expect(sub["record"]["Task"] == "Pick a date" and "Parent ID" in md.splitlines()[0] and state["second"] in md, md[:400])


def bad_input_creates_nothing():
    before = read()["count"]
    problems = [refused(lambda: lists.slack_add_list_record(state["list"], {"Nope": 1}), "column names not found", "Nope"),
                refused(lambda: lists.slack_add_list_record(state["list"], {"Task": "x", "Status": "Maybe"}), "not an option", "Maybe"),
                refused(lambda: lists.slack_add_list_record(state["list"], {"Task": "x", "task": "y"}), "named twice"),
                refused(lambda: lists.slack_add_list_record(state["list"], {"Task": "x", "Due": "12/08/2026"}), "YYYY-MM-DD"),
                refused(lambda: lists.slack_add_list_record(state["list"], {"Task": "x", "Shipped": "maybe"}), "true or false"),
                refused(lambda: lists.slack_add_list_record(state["list"], {}), "non-empty")]
    bad = [p for p in problems if p is not True]
    return bad[0] if bad else expect(read()["count"] == before, "a record was created")


def update_list():
    out = lists.slack_update_list(state["list"], name=TITLE, description="Synthetic launch plan, edited")
    again = lists.slack_update_list(state["list"], todo_mode=False)
    return expect(out["updated"] == ["name", "description"] and again["updated"] == ["todo_mode"] and read(schema_only=True)["title"] == TITLE
                  and refused(lambda: lists.slack_update_list(state["list"]), "at least one") is True, (out, again))


def comments():
    rid = state["first"]
    added = lists.slack_add_list_comment(state["list"], rid, "Brief approved by the whole team")
    edited = lists.slack_update_list_comment(state["list"], rid, added["comment_ts"], "Brief approved, ship it")
    got = lists.slack_read_list_comments(state["list"], rid)
    empty = lists.slack_read_list_comments(state["list"], state["third"])
    too_long = refused(lambda: lists.slack_add_list_comment(state["list"], rid, "x" * 4001), "limit is 4000")
    return too_long if too_long is not True else expect(
        edited["comment_ts"] == added["comment_ts"] and [c["text"] for c in got["comments"]] == ["Brief approved, ship it"]
        and got["comments"][0]["user_id"] == ME and empty["comments"] == [], (added, edited, got, empty))


def read_by_title():
    for _ in range(20):  # files.list lags behind new lists
        try:
            out = lists.slack_read_list(list_title=TITLE.upper(), schema_only=True)
            return expect(out["list_id"] == state["list"], out)
        except ValueError:
            time.sleep(2)
    raise Skip("files.list does not show the new list yet (index lag); list_id path verified")


def todo_mode_list():
    out = lists.slack_create_list("slack-mcp e2e todo list", todo_mode=True)
    lid = made("list", out["list_id"])
    rec = lists.slack_add_list_record(lid, {"Name": "Water the plants", "Completed": True, "Assignee": ME, "Due Date": "2026-12-01"})
    row = rec["record"]
    return expect(row["Completed"] == "true" and row["Due Date"] == "2026-12-01" and f"<@{ME}>" in row["Assignee"], row)


def task_board():
    today = date.today()
    board = lists.slack_task_board("create_board", name="slack-mcp e2e task board", areas=["client work", "internal"])
    lid = made("list", board["list_id"])
    a = lists.slack_task_board("add", list_id=lid, title="Send invoice", area="client work", due=(today - timedelta(days=2)).isoformat(), notes="monthly")["task"]
    b = lists.slack_task_board("add", list_id=lid, title="Plan offsite", area="internal", status="doing", due=(today + timedelta(days=5)).isoformat(),
                               link="https://example.com/offsite", link_title="Offsite")["task"]
    c = lists.slack_task_board("add", list_id=lid, title="Tidy the wiki")["task"]
    ids = lambda **kw: [t["id"] for t in lists.slack_task_board("list", list_id=lid, **kw)["tasks"]]  # noqa: E731
    done = lists.slack_task_board("complete", list_id=lid, item_id=a["id"])["task"]
    upd = lists.slack_task_board("update", list_id=lid, item_id=c["id"], status="snoozed", area="internal", due=(today + timedelta(days=30)).isoformat(),
                                 notes="after the holidays", title="Tidy the wiki now")["task"]
    problems = [refused(lambda: lists.slack_task_board("add", list_id=lid, title="x", area="work"), "area must be one of", "client work"),
                refused(lambda: lists.slack_task_board("add", list_id=lid, title="x", status="later"), "status must be one of"),
                refused(lambda: lists.slack_task_board("list", list_id=lid, areas=["x"]), "only applies to create_board")]
    if [p for p in problems if p is not True]:
        return [p for p in problems if p is not True][0]
    lists.slack_task_board("delete", list_id=lid, item_id=c["id"])
    return expect(a["status"] == "todo" and b["status"] == "doing" and b["link"] == "https://example.com/offsite" and "due" not in c
                  and ids(area=["internal"]) == [b["id"]] and ids(due_after=today.isoformat()) == [b["id"]] and ids(overdue=True) == []
                  and done["status"] == "done" and upd["status"] == "snoozed" and upd["area"] == "internal" and upd["title"] == "Tidy the wiki now"
                  and ids() == [a["id"], b["id"]], (a, b, c, done, upd))


def default_board_areas():
    lid = made("list", lists.slack_task_board("create_board", name="slack-mcp e2e default board")["list_id"])
    task = lists.slack_task_board("add", list_id=lid, title="Default area", area="personal")["task"]
    return expect(task["area"] == "personal" and lists._board(lid)[1] == list(lists.DEFAULT_AREAS), task)


def main():
    live.clear_showcases()
    for name, fn in [("list_items", raw_list_items), ("create_list", create_list), ("read_list.schema_only", schema_only),
                     ("add_list_record", add_records), ("read_list.markdown_csv", read_markdown_and_csv), ("read_list.pagination", pagination),
                     ("update_list_record", update_record), ("add_list_record.subtask", subtask),
                     ("add_list_record.bad_input", bad_input_creates_nothing), ("update_list", update_list), ("list_comments", comments),
                     ("read_list.by_title", read_by_title), ("create_list.todo_mode", todo_mode_list), ("task_board.custom_areas", task_board),
                     ("task_board.default_areas", default_board_areas)]:
        if name != "create_list" and name != "list_items" and "list" not in state:
            print(f"SKIP {name}: create_list failed")
            continue
        check(name, fn)
    live.finish()


if __name__ == "__main__":
    main()
