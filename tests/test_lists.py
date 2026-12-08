"""Offline tests for tools/lists.py: raw list tools, the task board, the name-based list tools and comments."""
import csv
import io
import unittest
from unittest import mock

from slack_mcp import guard
from slack_mcp.tools import lists, people


class Calls:
    """Fake api(): records calls and answers from a method -> response table (or one response for every method)."""

    def __init__(self, resp=None, by_method=None):
        self.resp, self.by_method, self.calls = resp or {}, by_method or {}, []

    def __call__(self, method, payload=None, get=False):
        self.calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return {"ok": True, **self.by_method.get(method, self.resp)}

    def sent(self, method):
        return [p for m, p, _ in self.calls if m == method]


def text(t):
    return [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [{"type": "text", "text": t}]}]}]


class ListItemsTest(unittest.TestCase):
    def test_update_passes_cells(self):
        fake = Calls()
        cells = [{"row_id": "Rec1", "column_id": "Col1", "select": ["a"]}]
        with mock.patch.object(people, "api", fake):
            lists.slack_list_items("update", list_id="F1", cells=cells)
        self.assertEqual(fake.calls, [("slackLists.items.update", {"list_id": "F1", "cells": cells}, False)])

    def test_list_returns_next_cursor(self):
        fake = Calls({"items": [], "response_metadata": {"next_cursor": "abc"}})
        with mock.patch.object(people, "api", fake):
            self.assertEqual(lists.slack_list_items("list", list_id="F1"), {"items": [], "next_cursor": "abc"})

    def test_delete_needs_item(self):
        with self.assertRaisesRegex(ValueError, "needs: id"):
            lists.slack_list_items("delete", list_id="F1")

    def test_every_action_has_known_method(self):
        self.assertEqual(len(lists.LISTS), 10)
        for method, *_ in lists.LISTS.values():
            self.assertTrue(method.startswith("slackLists."))


class RichTextTest(unittest.TestCase):
    def test_plain_text_is_one_element(self):
        self.assertEqual(lists._rich_text("Pay invoice"), text("Pay invoice"))

    def test_links_and_mentions(self):
        els = lists._rich_text("see [doc](https://x.io/a?b=1) for <@U123> in <#C456|general>!")[0]["elements"][0]["elements"]
        self.assertEqual(els, [{"type": "text", "text": "see "}, {"type": "link", "url": "https://x.io/a?b=1", "text": "doc"},
                               {"type": "text", "text": " for "}, {"type": "user", "user_id": "U123"}, {"type": "text", "text": " in "},
                               {"type": "channel", "channel_id": "C456"}, {"type": "text", "text": "!"}])

    def test_empty_text_clears(self):
        self.assertEqual(lists._rich_text(""), [])

    def test_round_trip_through_markdown(self):
        md = "see [doc](https://x.io) for <@U123> in <#C456>"
        self.assertEqual(lists._rich_md(lists._rich_text(md)), md)

    def test_lists_and_emoji_render(self):
        block = [{"type": "rich_text", "elements": [
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "Todo "}, {"type": "emoji", "name": "tada"}]},
            {"type": "rich_text_list", "elements": [{"type": "rich_text_section", "elements": [{"type": "text", "text": "one"}]},
                                                    {"type": "rich_text_section", "elements": [{"type": "text", "text": "two"}]}]}]}]
        self.assertEqual(lists._rich_md(block), "Todo :tada:\n- one\n- two")


SCHEMA = [{"key": k, "id": f"Col_{k}"} for k in ("task", "status", "due", "area", "link", "notes")]


def board_schema(areas=("work", "personal", "other")):
    out = [dict(c) for c in SCHEMA]
    next(c for c in out if c["key"] == "area")["options"] = {"choices": [{"value": a, "label": a.title()} for a in areas]}
    return out


def rec(i, title, status, area=None, due=None):
    fields = [{"key": "task", "text": title}, {"key": "status", "select": [status]}]
    if area:
        fields.append({"key": "area", "select": [area]})
    if due:
        fields.append({"key": "due", "date": [due]})
    return {"id": i, "fields": fields}


class TaskBoardTest(unittest.TestCase):
    def board_api(self, items=None, areas=("work", "personal", "other"), **by_method):
        responses = {"slackLists.items.list": {"items": items or [], "list": {"list_metadata": {"schema": board_schema(areas)}}}, **by_method}
        return Calls(by_method=responses)

    def test_schema_has_the_requested_columns_and_choices(self):
        by_key = {c["key"]: c for c in lists._board_schema(["client", "Internal"])}
        self.assertEqual(list(by_key), ["task", "status", "due", "area", "link", "notes"])
        self.assertTrue(by_key["task"]["is_primary_column"])
        self.assertEqual([c["value"] for c in by_key["status"]["options"]["choices"]], ["todo", "doing", "done", "snoozed"])
        area = by_key["area"]["options"]["choices"]
        self.assertEqual([(c["value"], c["label"]) for c in area], [("client", "Client"), ("Internal", "Internal")])
        self.assertEqual(len({c["color"] for c in area}), 2)

    def test_create_board_defaults_and_custom_areas(self):
        fake = Calls({"list_id": "F1", "list_metadata": {"schema": SCHEMA}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_task_board("create_board", name="Todo")
            lists.slack_task_board("create_board", name="Todo 2", areas=["a", "b"])
        sent = fake.sent("slackLists.create")
        self.assertEqual([c["value"] for c in sent[0]["schema"][3]["options"]["choices"]], list(lists.DEFAULT_AREAS))
        self.assertEqual([c["value"] for c in sent[1]["schema"][3]["options"]["choices"]], ["a", "b"])
        self.assertEqual(out["columns"], {c["key"]: c["id"] for c in SCHEMA})

    def test_area_validation_on_create(self):
        fake = Calls()
        with mock.patch.object(lists, "api", fake):
            for areas, msg in [([], "needs 1 to 100"), (["a", "a"], "unique"), ([" "], "non-empty"), (["x"] * 101, "needs 1 to 100")]:
                with self.assertRaisesRegex(ValueError, msg):
                    lists.slack_task_board("create_board", name="T", areas=areas)
        self.assertEqual(fake.calls, [])

    def test_areas_only_for_create(self):
        with self.assertRaisesRegex(ValueError, "only applies to create_board"):
            lists.slack_task_board("add", list_id="F1", title="t", areas=["x"])

    def test_add_builds_cells_and_defaults_status(self):
        fake = self.board_api(**{"slackLists.items.create": {"item": rec("Rec1", "Pay invoice", "todo", "work", "2026-12-05")}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_task_board("add", list_id="F1", title="Pay invoice", area="work", due="2026-12-05", link="https://x.io", link_title="Inv", notes="n")
        fields = {f["column_id"]: f for f in fake.sent("slackLists.items.create")[0]["initial_fields"]}
        self.assertEqual(fields["Col_status"]["select"], ["todo"])
        self.assertEqual(fields["Col_due"]["date"], ["2026-12-05"])
        self.assertEqual(fields["Col_link"]["link"], [{"original_url": "https://x.io", "display_name": "Inv"}])
        self.assertEqual(fields["Col_task"]["rich_text"], text("Pay invoice"))
        self.assertEqual(out["task"], {"id": "Rec1", "title": "Pay invoice", "status": "todo", "area": "work", "due": "2026-12-05"})

    def test_area_is_checked_against_the_boards_own_areas(self):
        fake = self.board_api(areas=("client", "internal"))
        with mock.patch.object(lists, "api", fake):
            with self.assertRaisesRegex(ValueError, "area must be one of client, internal"):
                lists.slack_task_board("add", list_id="F1", title="t", area="work")
        self.assertEqual(fake.sent("slackLists.items.create"), [])

    def test_validation_before_any_write(self):
        fake = self.board_api()
        with mock.patch.object(lists, "api", fake):
            for kw in ({"status": "later"}, {"area": "home"}, {"due": "05/12/2026"}, {"link": "ftp://x"}):
                with self.assertRaises(ValueError, msg=kw):
                    lists.slack_task_board("add", list_id="F1", title="t", **kw)
            with self.assertRaisesRegex(ValueError, "add needs title"):
                lists.slack_task_board("add", list_id="F1")
            with self.assertRaisesRegex(ValueError, "pass list_id or list_name"):
                lists.slack_task_board("list")
            with self.assertRaisesRegex(ValueError, "unknown action"):
                lists.slack_task_board("archive", list_id="F1")
        self.assertEqual(fake.sent("slackLists.items.create"), [])

    def test_complete_and_update_use_row_cells(self):
        fake = self.board_api(**{"slackLists.items.info": {"record": rec("Rec1", "t", "done")}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_task_board("complete", list_id="F1", item_id="Rec1")
            self.assertEqual(fake.sent("slackLists.items.update")[0], {"list_id": "F1", "cells": [{"column_id": "Col_status", "select": ["done"], "row_id": "Rec1"}]})
            self.assertEqual(out["task"]["status"], "done")
            with self.assertRaisesRegex(ValueError, "at least one of"):
                lists.slack_task_board("update", list_id="F1", item_id="Rec1")

    def test_filters_and_sort(self):
        tasks = [lists._task(r) for r in (rec("a", "A", "todo", "work", "2026-12-09"), rec("b", "B", "done", "personal", "2026-11-01"),
                                          rec("c", "C", "doing", "work"), rec("d", "D", "todo", "other", "2026-11-20"))]
        areas = list(lists.DEFAULT_AREAS)
        ids = lambda **kw: [t["id"] for t in lists._filter_tasks(tasks, areas, kw.get("status"), kw.get("area"), kw.get("due_before"),  # noqa: E731
                                                                  kw.get("due_after"), kw.get("overdue", False))]
        self.assertEqual(ids(), ["b", "d", "a", "c"])
        self.assertEqual(ids(status="todo"), ["d", "a"])
        self.assertEqual(ids(status=["todo", "doing"], area="work"), ["a", "c"])
        self.assertEqual(ids(due_before="2026-11-30"), ["b", "d"])
        self.assertEqual(ids(due_after="2026-11-30"), ["a"])
        self.assertEqual(ids(overdue=True), ["d"])  # b is overdue but done
        with self.assertRaises(ValueError):
            ids(status="nope")
        with self.assertRaises(ValueError):
            ids(area="legacy")

    def test_list_by_name(self):
        files = [{"id": "F1", "title": "Weekly todo"}, {"id": "F2", "title": "Other"}]
        with mock.patch.object(lists, "paginate", return_value=files):
            self.assertEqual(lists._resolve_list(None, "weekly TODO"), "F1")
            self.assertEqual(lists._resolve_list("F9", "ignored"), "F9")
            with self.assertRaisesRegex(ValueError, "0 lists named"):
                lists._resolve_list(None, "missing")
            with self.assertRaisesRegex(ValueError, "pass list_id or list_title"):
                lists._resolve_list(None, None, "list_title")
        with mock.patch.object(lists, "paginate", return_value=files + [{"id": "F3", "title": "Weekly todo"}]):
            with self.assertRaisesRegex(ValueError, "2 lists named"):
                lists._resolve_list(None, "Weekly todo")

    def test_not_a_board(self):
        fake = Calls({"items": [], "list": {"list_metadata": {"schema": [{"key": "task", "id": "c"}]}}})
        with mock.patch.object(lists, "api", fake):
            with self.assertRaisesRegex(ValueError, "not a task board"):
                lists.slack_task_board("add", list_id="F1", title="t")

    def test_delete_needs_no_schema_call(self):
        fake = Calls()
        with mock.patch.object(lists, "api", fake):
            self.assertEqual(lists.slack_task_board("delete", list_id="F1", item_id="Rec1"), {"list_id": "F1", "id": "Rec1", "deleted": True})
        self.assertEqual(fake.calls, [("slackLists.items.delete", {"list_id": "F1", "id": "Rec1"}, False)])


class CreateListTest(unittest.TestCase):
    def create(self, **kw):
        made_schema = [{"key": "task", "name": "Task", "type": "text", "id": "C1"}]
        fake = Calls(by_method={"slackLists.create": {"list_id": "F1", "list_metadata": {"schema": made_schema}}, "files.info": {"file": {"permalink": "https://x/F1"}}})
        with mock.patch.object(lists, "api", fake), mock.patch("slack_mcp.tools.content.api", fake):
            out = lists.slack_create_list("Tracker", **kw)
        return out, fake.sent("slackLists.create")[0]

    def test_no_columns_sends_no_schema(self):
        out, sent = self.create()
        self.assertEqual(sent, {"name": "Tracker"})
        self.assertEqual(out, {"list_id": "F1", "name": "Tracker", "url": "https://x/F1", "columns": [{"key": "task", "name": "Task", "type": "text"}]})

    def test_columns_keys_primary_and_selects(self):
        _, sent = self.create(description="About [it](https://x.io)", todo_mode=True, columns=[
            {"name": "Status", "type": "select", "options": ["To do", {"label": "Done", "value": "d", "color": "green"}]},
            {"name": "Tags", "type": "multi_select", "options": {"choices": [{"label": "Web"}]}},
            {"name": "Due date!", "type": "date"}, {"name": "Due date?", "type": "date"}, {"name": "Notes", "type": "rich_text"}])
        schema_ = {c["key"]: c for c in sent["schema"]}
        self.assertEqual([c["key"] for c in sent["schema"]], ["task", "status", "tags", "due_date", "due_date_2", "notes"])
        self.assertEqual(schema_["task"], {"key": "task", "name": "Task", "type": "text", "is_primary_column": True})
        self.assertEqual(schema_["status"]["options"], {"choices": [{"value": "to_do", "label": "To do", "color": "blue"},
                                                                    {"value": "d", "label": "Done", "color": "green"}], "format": "single_select"})
        self.assertEqual((schema_["tags"]["type"], schema_["tags"]["options"]["format"]), ("select", "multi_select"))
        self.assertTrue(sent["todo_mode"])
        self.assertEqual(sent["description_blocks"][0]["elements"][0]["elements"][1], {"type": "link", "url": "https://x.io", "text": "it"})

    def test_first_text_column_is_primary(self):
        _, sent = self.create(columns=[{"name": "Due", "type": "date"}, {"name": "Name", "type": "text"}, {"name": "Other", "type": "text"}])
        self.assertEqual([(c["key"], c.get("is_primary_column", False)) for c in sent["schema"]], [("due", False), ("name", True), ("other", False)])

    def test_task_key_collision(self):
        _, sent = self.create(columns=[{"name": "Task", "type": "number"}])
        self.assertEqual([(c["key"], c["type"]) for c in sent["schema"]], [("task_2", "text"), ("task", "number")])
        self.assertTrue(sent["schema"][0]["is_primary_column"])

    def test_validation_sends_nothing(self):
        fake = Calls()
        bad = [({"columns": [{"name": "A", "type": "bogus"}]}, "type must be one of"), ({"columns": [{"name": "A", "type": "select"}]}, "need 1 to 100 options"),
               ({"columns": [{"name": "", "type": "text"}]}, "name must be"), ({"columns": [{"name": f"c{i}", "type": "text"} for i in range(31)]}, "at most 30"),
               ({"columns": [{"name": "A", "type": "select", "options": [{"label": "x", "color": "teal"}]}]}, "option color must be one of")]
        with mock.patch.object(lists, "api", fake):
            for kw, msg in bad:
                with self.subTest(msg=msg), self.assertRaisesRegex(ValueError, msg):
                    lists.slack_create_list("T", **kw)
            with self.assertRaisesRegex(ValueError, "name must be"):
                lists.slack_create_list(" ")
        self.assertEqual(fake.calls, [])


class UpdateListTest(unittest.TestCase):
    def test_sends_only_what_changed(self):
        fake = Calls(by_method={"files.info": {"file": {"permalink": "https://x/F1"}}})
        with mock.patch.object(lists, "api", fake), mock.patch("slack_mcp.tools.content.api", fake):
            out = lists.slack_update_list("F1", name="New", description="Plan", todo_mode=False)
        sent = fake.sent("slackLists.update")[0]
        self.assertEqual((sent["id"], sent["name"], sent["todo_mode"]), ("F1", "New", False))
        self.assertEqual(sent["description_blocks"], text("Plan"))
        self.assertEqual(out, {"list_id": "F1", "url": "https://x/F1", "updated": ["name", "description", "todo_mode"]})

    def test_needs_a_change(self):
        fake = Calls()
        with mock.patch.object(lists, "api", fake):
            with self.assertRaisesRegex(ValueError, "at least one of"):
                lists.slack_update_list("F1")
        self.assertEqual(fake.calls, [])


COLS = [
    {"id": "Ct", "key": "task", "name": "Task", "type": "text"},
    {"id": "Cs", "key": "status", "name": "Status", "type": "select", "options": {"format": "single_select", "choices": [
        {"value": "todo", "label": "To Do"}, {"value": "done", "label": "Done"}]}},
    {"id": "Cg", "key": "tags", "name": "Tags", "type": "select", "options": {"format": "multi_select", "choices": [
        {"value": "a", "label": "Alpha"}, {"value": "b", "label": "Beta"}]}},
    {"id": "Cd", "key": "due", "name": "Due", "type": "date"}, {"id": "Cu", "key": "owner", "name": "Owner", "type": "user"},
    {"id": "Cc", "key": "ok", "name": "OK", "type": "checkbox"}, {"id": "Cn", "key": "score", "name": "Score", "type": "number"},
    {"id": "Cl", "key": "link", "name": "Link", "type": "link"}, {"id": "Cr", "key": "rate", "name": "Rate", "type": "rating"},
    {"id": "Ce", "key": "mail", "name": "Mail", "type": "email"}, {"id": "Ch", "key": "chan", "name": "Channel", "type": "channel"},
    {"id": "Cx", "key": "made", "name": "Created", "type": "created_time"},
]


class CellsTest(unittest.TestCase):
    def cells(self, **values):
        return lists._cells(COLS, values)

    def test_typed_cells(self):
        got = {c["column_id"]: c for c in self.cells(
            task="[x](https://x.io)", Status="done", tags=["alpha", "B"], DUE="2026-12-01", owner="<@U123|ana>", ok="true", Score="3.5",
            Link={"url": "https://x.io", "text": "X"}, rate=4, mail=["a@b.io"], Channel="<#C9|gen>")}
        self.assertEqual(got["Ct"]["rich_text"][0]["elements"][0]["elements"], [{"type": "link", "url": "https://x.io", "text": "x"}])
        self.assertEqual(got["Cs"], {"column_id": "Cs", "select": ["done"]})
        self.assertEqual(got["Cg"]["select"], ["a", "b"])
        self.assertEqual(got["Cd"]["date"], ["2026-12-01"])
        self.assertEqual(got["Cu"]["user"], ["U123"])
        self.assertIs(got["Cc"]["checkbox"], True)
        self.assertEqual(got["Cn"]["number"], [3.5])
        self.assertEqual(got["Cl"]["link"], [{"original_url": "https://x.io", "display_name": "X"}])
        self.assertEqual((got["Cr"]["rating"], got["Ce"]["email"], got["Ch"]["channel"]), ([4], ["a@b.io"], ["C9"]))

    def test_clearing(self):
        got = {c["column_id"]: c for c in self.cells(task="", Tags=[], Due=None, OK=None, Owner="")}
        self.assertEqual(got["Ct"], {"column_id": "Ct", "rich_text": []})
        self.assertEqual((got["Cg"]["select"], got["Cd"]["date"], got["Cu"]["user"]), ([], [], []))
        self.assertIs(got["Cc"]["checkbox"], False)

    def test_name_matching(self):
        self.assertEqual([c["column_id"] for c in self.cells(STATUS="todo", owner=None)], ["Cs", "Cu"])
        dup = COLS + [{"id": "Cz", "key": "status2", "name": "status", "type": "text"}]
        with self.assertRaisesRegex(ValueError, r"ambiguous column names \(use the column key\): STATUS"):
            lists._cells(dup, {"STATUS": "x"})
        self.assertEqual(lists._cells(dup, {"status": "done"})[0]["column_id"], "Cs")  # an exact key wins over a display name

    def test_rejections(self):
        bad = [({"nope": 1}, "column names not found: nope"), ({"task": "a", "Task": "b"}, "columns named twice: Task"),
               ({"status": "Maybe"}, "'Maybe' is not an option; options are To Do, Done"), ({"status": ["todo", "done"]}, "takes a single option"),
               ({"due": "12/01/2026"}, "YYYY-MM-DD"), ({"ok": "maybe"}, "true or false"), ({"score": "abc"}, "needs a number"),
               ({"score": True}, "needs a number"), ({"link": "ftp://x"}, "http:// or https://"), ({"rate": 2.5}, "needs an integer"),
               ({"made": "x"}, "filled in by Slack"), ({}, "non-empty object")]
        for values, msg in bad:
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, msg):
                lists._cells(COLS, values)

    def test_unsupported_types_are_named(self):
        with self.assertRaisesRegex(ValueError, "type vote, which this tool cannot write"):
            lists._cells([{"id": "V", "key": "v", "name": "Votes", "type": "vote"}], {"Votes": 1})


def field(col, **kw):
    return {"column_id": col, "key": col, **kw}


ITEM = {"id": "Rec1", "fields": [
    field("Ct", rich_text=[{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
        {"type": "text", "text": "Ship "}, {"type": "link", "url": "https://x.io", "text": "it"}]}]}], text="Ship it"),
    field("Cs", select=["done"]), field("Cg", select=["a", "b"]), field("Cd", date=["2026-12-01"]), field("Cu", user=["U1", "U2"]),
    field("Cc", checkbox=True), field("Cn", number=[3.5]), field("Cl", link=[{"originalUrl": "https://x.io", "displayName": "X"}]),
    field("Cr", rating=[4]), field("Ce", email=["a@b.io"]), field("Ch", channel=["C9"]), field("Cx", timestamp=[1795837378])]}


class ReadListTest(unittest.TestCase):
    def read(self, items=None, **kw):
        fake = Calls({"items": [ITEM] if items is None else items, "list": {"title": "Tracker", "permalink": "https://x/F1", "list_metadata": {
            "schema": COLS, "description_blocks": text("About")}}})
        with mock.patch.object(lists, "api", fake):
            return lists.slack_read_list(list_id="F1", **kw), fake

    def test_row_rendering(self):
        row = lists._row(ITEM, COLS)
        self.assertEqual(row, {"Task": "Ship [it](https://x.io)", "Status": "Done", "Tags": "Alpha, Beta", "Due": "2026-12-01", "Owner": "<@U1>, <@U2>",
                               "OK": "true", "Score": "3.5", "Link": "[X](https://x.io)", "Rate": "4", "Mail": "a@b.io", "Channel": "<#C9>",
                               "Created": "2026-11-28 03:42"})

    def test_markdown_table(self):
        out, fake = self.read(items=[{"id": "Rec1", "fields": [field("Ct", text="a|b\nc", rich_text=[]), field("Cs", select=["todo"])]}], limit=500)
        lines = out["content"].splitlines()
        self.assertEqual(lines[0], "| Record ID | Task | Status | Tags | Due | Owner | OK | Score | Link | Rate | Mail | Channel | Created |")
        self.assertEqual(lines[1], "|" + "---|" * 13)
        self.assertTrue(lines[2].startswith("| Rec1 | a\\|b<br>c | To Do |"))
        self.assertEqual((out["title"], out["url"], out["description"], out["count"], out["format"]), ("Tracker", "https://x/F1", "About", 1, "markdown"))
        self.assertEqual(fake.calls[0], ("slackLists.items.list", {"list_id": "F1", "include_list": True, "limit": 100}, False))

    def test_csv_and_parent_column(self):
        sub = {"id": "Rec2", "parent_record_id": "Rec1", "fields": [field("Ct", text="child", rich_text=[])]}
        out, _ = self.read(items=[ITEM, sub], format="csv")
        rows = list(csv.reader(io.StringIO(out["content"])))
        self.assertEqual(rows[0][:3], ["Record ID", "Parent ID", "Task"])
        self.assertEqual((rows[1][:3], rows[2][:3]), (["Rec1", "", "Ship [it](https://x.io)"], ["Rec2", "Rec1", "child"]))

    def test_schema_only_reads_one_row_and_no_content(self):
        out, fake = self.read(schema_only=True)
        self.assertNotIn("content", out)
        self.assertEqual(out["columns"][0], {"key": "task", "name": "Task", "type": "text"})
        self.assertEqual(fake.calls[0][1]["limit"], 1)

    def test_cursor_in_and_out(self):
        fake = Calls({"items": [], "list": {"list_metadata": {"schema": COLS}}, "response_metadata": {"next_cursor": "next"}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_read_list(list_id="F1", cursor="cur", limit=2)
        self.assertEqual((out["next_cursor"], fake.calls[0][1]["cursor"], fake.calls[0][1]["limit"]), ("next", "cur", 2))

    def test_title_lookup_and_arguments(self):
        fake = Calls({"items": [], "list": {"list_metadata": {"schema": COLS}}})
        with mock.patch.object(lists, "api", fake), mock.patch.object(lists, "paginate", return_value=[{"id": "F7", "title": "Tracker"}]):
            self.assertEqual(lists.slack_read_list(list_title="tracker")["list_id"], "F7")
        with self.assertRaisesRegex(ValueError, "pass list_id or list_title"):
            lists.slack_read_list()
        with self.assertRaisesRegex(ValueError, "format must be one of"):
            lists.slack_read_list(list_id="F1", format="xml")


class RecordTest(unittest.TestCase):
    def fake(self):
        return Calls(by_method={"slackLists.items.list": {"items": [], "list": {"list_metadata": {"schema": COLS}}},
                                "slackLists.items.create": {"item": ITEM}, "slackLists.items.info": {"record": ITEM}})

    def test_add_record(self):
        fake = self.fake()
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_add_list_record("F1", {"task": "Ship it", "status": "done"}, parent_record_id="Rec0")
        self.assertEqual(fake.sent("slackLists.items.create")[0], {"list_id": "F1", "parent_item_id": "Rec0", "initial_fields": [
            {"column_id": "Ct", "rich_text": text("Ship it")}, {"column_id": "Cs", "select": ["done"]}]})
        self.assertEqual((out["record_id"], out["record"]["Status"]), ("Rec1", "Done"))

    def test_bad_value_creates_nothing(self):
        fake = self.fake()
        with mock.patch.object(lists, "api", fake), self.assertRaisesRegex(ValueError, "not an option"):
            lists.slack_add_list_record("F1", {"task": "x", "status": "Maybe"})
        self.assertEqual(fake.sent("slackLists.items.create"), [])

    def test_update_record_adds_row_id_and_rereads(self):
        fake = self.fake()
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_update_list_record("F1", "Rec1", {"Status": "todo", "Due": None})
        self.assertEqual(fake.sent("slackLists.items.update")[0], {"list_id": "F1", "cells": [
            {"column_id": "Cs", "select": ["todo"], "row_id": "Rec1"}, {"column_id": "Cd", "date": [], "row_id": "Rec1"}]})
        self.assertEqual(fake.sent("slackLists.items.info"), [{"list_id": "F1", "id": "Rec1"}])
        self.assertEqual(out["record"]["Task"], "Ship [it](https://x.io)")

    def test_update_needs_record_id(self):
        with self.assertRaisesRegex(ValueError, "record_id must be"):
            lists.slack_update_list_record("F1", "", {"Status": "done"})


class CommentsTest(unittest.TestCase):
    def test_add(self):
        fake = Calls({"comment": {"ts": "1.2", "text": "hi", "user_id": "U1"}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_add_list_comment("F1", "Rec1", "hi")
        self.assertEqual(fake.calls, [("slackLists.items.comments.add", {"list_id": "F1", "item_id": "Rec1", "text": "hi"}, False)])
        self.assertEqual(out, {"list_id": "F1", "record_id": "Rec1", "comment_ts": "1.2"})

    def test_update(self):
        fake = Calls({"comment": {"ts": "1.2"}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_update_list_comment("F1", "Rec1", "1.2", "edited")
        self.assertEqual(fake.calls[0], ("slackLists.items.comments.update", {"list_id": "F1", "item_id": "Rec1", "ts": "1.2", "text": "edited"}, False))
        self.assertEqual(out["comment_ts"], "1.2")

    def test_read_with_cursor(self):
        fake = Calls({"comments": [{"ts": "1.2", "text": "hi", "user_id": "U1"}], "response_metadata": {"next_cursor": "more"}})
        with mock.patch.object(lists, "api", fake):
            out = lists.slack_read_list_comments("F1", "Rec1", cursor="c")
        self.assertEqual(fake.calls[0], ("slackLists.items.comments.list", {"list_id": "F1", "item_id": "Rec1", "cursor": "c"}, False))
        self.assertEqual(out, {"list_id": "F1", "record_id": "Rec1", "comments": [{"comment_ts": "1.2", "user_id": "U1", "text": "hi"}], "next_cursor": "more"})

    def test_empty_thread_has_no_cursor(self):
        with mock.patch.object(lists, "api", Calls({"comments": [], "response_metadata": {"next_cursor": ""}})):
            self.assertEqual(lists.slack_read_list_comments("F1", "Rec1"), {"list_id": "F1", "record_id": "Rec1", "comments": []})

    def test_text_limits(self):
        fake = Calls()
        with mock.patch.object(lists, "api", fake):
            with self.assertRaisesRegex(ValueError, "comment_text must be"):
                lists.slack_add_list_comment("F1", "Rec1", " ")
            with self.assertRaisesRegex(ValueError, "limit is 4000"):
                lists.slack_update_list_comment("F1", "Rec1", "1.2", "x" * 4001)
        self.assertEqual(fake.calls, [])


class RegistryTest(unittest.TestCase):
    def test_flags(self):
        self.assertEqual(lists.TOOLSET, "lists")
        self.assertEqual(set(lists.TOOLS), {"slack_list_items", "slack_task_board", "slack_create_list", "slack_update_list", "slack_read_list",
                                            "slack_add_list_record", "slack_update_list_record", "slack_add_list_comment",
                                            "slack_update_list_comment", "slack_read_list_comments"})
        self.assertEqual(lists.READ_ONLY, {"slack_read_list", "slack_read_list_comments"})
        self.assertTrue(lists.DESTRUCTIVE <= set(lists.TOOLS))
        for _fn, desc, sch in lists.TOOLS.values():
            self.assertTrue(desc)
            self.assertEqual(sch["type"], "object")

    def test_hosted_argument_names_are_kept(self):
        props = {name: set(spec[2]["properties"]) for name, spec in lists.TOOLS.items()}
        self.assertEqual(props["slack_create_list"], {"name", "description", "columns", "todo_mode"})
        self.assertEqual(props["slack_read_list"], {"list_id", "list_title", "format", "limit", "cursor", "schema_only", "detailed"})
        self.assertEqual(props["slack_add_list_record"], {"list_id", "columns", "parent_record_id"})
        self.assertEqual(props["slack_update_list_record"], {"list_id", "record_id", "updated_columns"})
        self.assertEqual(props["slack_add_list_comment"], {"list_id", "record_id", "comment_text"})
        self.assertEqual(props["slack_update_list_comment"], {"list_id", "record_id", "comment_ts", "comment_text"})
        self.assertEqual(props["slack_read_list_comments"], {"list_id", "record_id", "cursor"})

    def test_guard_treats_reads_as_reads_and_edits_as_writes(self):
        for method in ("slackLists.items.list", "slackLists.items.info", "slackLists.items.comments.list", "slackLists.download.start"):
            self.assertTrue(guard.is_read(method), method)
        for method in ("slackLists.create", "slackLists.update", "slackLists.items.create", "slackLists.items.update",
                       "slackLists.items.comments.add", "slackLists.items.comments.update"):
            self.assertFalse(guard.is_read(method), method)

    def test_every_tool_function_accepts_its_schema_properties(self):
        import inspect
        for name, (fn, _desc, sch) in lists.TOOLS.items():
            params = inspect.signature(fn).parameters
            if any(p.kind is p.VAR_KEYWORD for p in params.values()):
                continue
            self.assertLessEqual(set(sch["properties"]), set(params), name)


if __name__ == "__main__":
    unittest.main()
