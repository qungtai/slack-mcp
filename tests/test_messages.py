"""Offline tests for tools/messages.py payload building and validation."""
import os
import tempfile
import unittest
from unittest import mock

from slack_mcp.tools import messages


def bar(**over):
    chart = {"title": "Late tickets", "type": "bar", "categories": ["NT-1", "NT-2"],
             "series": [{"name": "Days", "values": [3, 5]}], "y_label": "Days"}
    return {**chart, **over}


class ChartTests(unittest.TestCase):
    def test_bar_payload(self):
        block = messages.chart_block(bar())
        self.assertEqual(block["type"], "data_visualization")
        self.assertEqual(block["chart"]["series"][0]["data"], [{"label": "NT-1", "value": 3}, {"label": "NT-2", "value": 5}])
        self.assertEqual(block["chart"]["axis_config"], {"categories": ["NT-1", "NT-2"], "y_label": "Days"})

    def test_pie_payload(self):
        block = messages.chart_block({"title": "Status", "type": "pie", "segments": [{"label": "open", "value": 4}]})
        self.assertEqual(block["chart"], {"type": "pie", "segments": [{"label": "open", "value": 4}]})

    def test_limits(self):
        cases = {
            "title": bar(title="x" * 51),
            "type": bar(type="scatter"),
            "category label": bar(categories=["x" * 21, "b"]),
            "series name": bar(series=[{"name": "n" * 21, "values": [1, 2]}]),
            "unique": bar(series=[{"name": "a", "values": [1, 2]}, {"name": "a", "values": [1, 2]}]),
            "1-12 series": bar(series=[]),
            "1-20 categories": bar(categories=[str(i) for i in range(21)]),
            "one per category": bar(series=[{"name": "a", "values": [1]}]),
            "must be a number": bar(series=[{"name": "a", "values": [1, "2"]}]),
            "unique labels": bar(categories=["a", "a"]),
            "y_label": bar(y_label="y" * 51),
        }
        for needle, chart in cases.items():
            with self.subTest(needle):
                with self.assertRaises(ValueError) as ctx:
                    messages.chart_block(chart)
                self.assertIn(needle.split()[0], str(ctx.exception))

    def test_series_count_over_12(self):
        series = [{"name": f"s{i}", "values": [1, 2]} for i in range(13)]
        with self.assertRaisesRegex(ValueError, "1-12 series"):
            messages.chart_block(bar(series=series))

    def test_pie_rules(self):
        pie = {"title": "p", "type": "pie"}
        with self.assertRaisesRegex(ValueError, "1-12 segments"):
            messages.chart_block({**pie, "segments": []})
        with self.assertRaisesRegex(ValueError, "1-12 segments"):
            messages.chart_block({**pie, "segments": [{"label": str(i), "value": 1} for i in range(13)]})
        with self.assertRaisesRegex(ValueError, "greater than 0"):
            messages.chart_block({**pie, "segments": [{"label": "a", "value": 0}]})

    def test_max_two_charts(self):
        with self.assertRaisesRegex(ValueError, "1-2"):
            messages.chart_blocks([bar(), bar(), bar()])
        with self.assertRaisesRegex(ValueError, "1-2"):
            messages.chart_blocks([])


class TableTests(unittest.TestCase):
    def test_numeric_column_and_link(self):
        block = messages.table_block(["Ticket", "Days"], [[{"text": "NT-1", "url": "https://x/1"}, 3], [{"text": "NT-2", "url": "https://x/2"}, 5.5]],
                                     caption="Late")
        self.assertEqual(block["type"], "data_table")
        header, first, second = block["rows"]
        self.assertEqual(header[0], {"type": "raw_text", "text": "Ticket"})
        self.assertEqual(first[0]["type"], "rich_text")
        self.assertEqual(first[0]["elements"][0]["elements"][0], {"type": "link", "url": "https://x/1", "text": "NT-1"})
        self.assertEqual(first[1], {"type": "raw_number", "value": 3, "text": "3"})
        self.assertEqual(second[1]["value"], 5.5)

    def test_mixed_column_stays_text_and_empty_cell(self):
        block = messages.table_block(["A", "B"], [["x", 1], ["y", None], ["", "n/a"]], caption="c")
        rows = block["rows"]
        self.assertEqual(rows[1][1], {"type": "raw_text", "text": "1"})
        self.assertEqual(rows[2][1], {"type": "raw_text", "text": "none"})
        self.assertEqual(rows[3][0], {"type": "raw_text", "text": "none"})

    def test_empty_placeholder_is_the_callers_choice(self):
        block = messages.table_block(["A"], [[None], [""]], caption="c", empty="n/a")
        self.assertEqual([r[0]["text"] for r in block["rows"][1:]], ["n/a", "n/a"])
        with self.assertRaisesRegex(ValueError, "empty"):
            messages.table_block(["A"], [[None]], caption="c", empty="")

    def test_number_with_display_text(self):
        block = messages.table_block(["Cost"], [[{"value": 1200, "text": "$1,200"}]], caption="c")
        self.assertEqual(block["rows"][1][0], {"type": "raw_number", "value": 1200, "text": "$1,200"})

    def test_bool_is_not_numeric(self):
        block = messages.table_block(["Done"], [[True], [False]], caption="c")
        self.assertEqual(block["rows"][1][0], {"type": "raw_text", "text": "True"})

    def test_page_size_and_caption(self):
        block = messages.table_block(["A"], [["x"]], caption="c", page_size=10)
        self.assertEqual((block["caption"], block["page_size"]), ("c", 10))
        with self.assertRaisesRegex(ValueError, "caption"):
            messages.table_block(["A"], [["x"]])
        with self.assertRaisesRegex(ValueError, "page_size"):
            messages.table_block(["A"], [["x"]], caption="c", page_size=101)

    def test_limits(self):
        with self.assertRaisesRegex(ValueError, "1-20 column"):
            messages.table_block([str(i) for i in range(21)], [["x"] * 21], caption="c")
        with self.assertRaisesRegex(ValueError, "1-200 rows"):
            messages.table_block(["A"], [["x"]] * 201, caption="c")
        with self.assertRaisesRegex(ValueError, "1-200 rows"):
            messages.table_block(["A"], [], caption="c")
        with self.assertRaisesRegex(ValueError, "row 1 has 1 cells, expected 2"):
            messages.table_block(["A", "B"], [["x", "y"], ["x"]], caption="c")
        with self.assertRaisesRegex(ValueError, "20000"):
            messages.table_block(["A"], [["x" * 1000]] * 21, caption="c")

    def test_header_cannot_be_rich(self):
        with self.assertRaisesRegex(ValueError, "header cell"):
            messages.table_block([{"text": "A", "url": "https://x"}], [["x"]], caption="c")

    def test_simple_style(self):
        block = messages.table_block(["A", "B"], [["x", 1]], style="simple", align=["left", "right"])
        self.assertEqual(block["type"], "table")
        self.assertNotIn("caption", block)
        self.assertEqual(block["column_settings"], [{"align": "left"}, {"align": "right"}])
        with self.assertRaisesRegex(ValueError, "align"):
            messages.table_block(["A"], [["x"]], style="simple", align=["middle"])
        with self.assertRaisesRegex(ValueError, "1-99 rows"):
            messages.table_block(["A"], [["x"]] * 100, style="simple")
        with self.assertRaisesRegex(ValueError, "10000"):
            messages.table_block(["A"], [["x" * 1000]] * 11, style="simple")

    def test_unknown_style(self):
        with self.assertRaisesRegex(ValueError, "style"):
            messages.table_block(["A"], [["x"]], caption="c", style="grid")


class DashboardTests(unittest.TestCase):
    def test_order_and_parts(self):
        blocks, attachments = messages.dashboard_blocks(
            title="Tasks", stats=[{"value": 9, "label": "open"}] * 4,
            charts=[bar()], table={"header": ["A"], "rows": [["x"]], "caption": "t"},
            cards=[{"title": "Sophia", "body": "check v3", "url": "https://x"}],
            tasks=[{"title": "Call", "status": "complete", "details": "done", "url": "https://x"}],
            collapsible=[{"title": "Late", "text": "more", "table": {"header": ["A"], "rows": [["x"]]}}],
            footer="from msi", markdown="**hi**",
            buttons=[{"text": "Open", "url": "https://x", "style": "primary"}])
        self.assertEqual(attachments, [])
        self.assertEqual([b["type"] for b in blocks],
                         ["header", "markdown", "layout", "data_visualization", "data_table", "carousel", "plan",
                          "container", "actions", "context"])
        layout = blocks[2]
        self.assertEqual([len(r["items"]) for r in layout["rows"]], [3, 1])
        self.assertEqual(layout["fallback"][0]["type"], "section")
        self.assertEqual(blocks[6]["tasks"][0]["sources"][0]["url"], "https://x")
        self.assertEqual(blocks[6]["tasks"][0]["details"]["type"], "rich_text")
        self.assertEqual(blocks[8]["elements"][0], {"type": "button", "text": {"type": "plain_text", "text": "Open"}, "url": "https://x",
                                                    "action_id": "link_0", "style": "primary"})
        container = blocks[7]
        self.assertTrue(container["is_collapsible"] and container["default_collapsed"])
        self.assertEqual([c["type"] for c in container["child_blocks"]], ["section", "table"])

    def test_card_limits_and_button(self):
        card = messages._card(0, {"title": "t", "url": "https://x", "button_text": "Go"})
        self.assertEqual(card["actions"][0]["text"]["text"], "Go")
        self.assertNotIn("body", card)
        with self.assertRaisesRegex(ValueError, "card body"):
            messages._card(0, {"title": "t", "body": "b" * 201})
        with self.assertRaisesRegex(ValueError, "1-10"):
            messages.dashboard_blocks(cards=[{"title": "t"}] * 11)
        with self.assertRaisesRegex(ValueError, "task_cards"):
            messages.dashboard_blocks(task_cards=[{"title": "t", "status": "complete"}] * 21)

    def test_validation(self):
        with self.assertRaisesRegex(ValueError, "at least one"):
            messages.dashboard_blocks(title="empty", footer="only a footer")
        with self.assertRaisesRegex(ValueError, "1-15"):
            messages.dashboard_blocks(stats=[{"value": 1, "label": "x"}] * 16)
        with self.assertRaisesRegex(ValueError, "status"):
            messages.dashboard_blocks(tasks=[{"title": "t", "status": "pending"}])
        with self.assertRaisesRegex(ValueError, "child blocks"):
            messages.dashboard_blocks(collapsible=[{"title": "t"}])
        with self.assertRaisesRegex(ValueError, "1-2"):
            messages.dashboard_blocks(charts=[bar()] * 3)

    def test_accent_color_moves_charts_into_attachment(self):
        blocks, attachments = messages.dashboard_blocks(title="T", charts=[bar()], accent_color="#4A154B")
        self.assertEqual([b["type"] for b in blocks], ["header"])
        self.assertEqual(attachments[0]["color"], "#4A154B")
        self.assertEqual([b["type"] for b in attachments[0]["blocks"]], ["data_visualization"])
        with self.assertRaisesRegex(ValueError, "accent_color"):
            messages.dashboard_blocks(charts=[bar()], accent_color="purple")
        with self.assertRaisesRegex(ValueError, "accent_color"):
            messages.dashboard_blocks(stats=[{"value": 1, "label": "x"}], accent_color="good")

    def test_task_cards_and_plan_are_exclusive(self):
        blocks = messages.dashboard_blocks(task_cards=[{"title": "One", "status": "error", "details": "d"}])[0]
        self.assertEqual((blocks[0]["type"], blocks[0]["task_id"]), ("task_card", "c1"))
        with self.assertRaisesRegex(ValueError, "plan block"):
            messages.dashboard_blocks(tasks=[{"title": "a", "status": "complete"}], task_cards=[{"title": "b", "status": "complete"}])

    def test_container_rejects_blocks_slack_refuses(self):
        chart = messages.chart_block(bar())
        with self.assertRaisesRegex(ValueError, "data_visualization block cannot go inside"):
            messages.dashboard_blocks(collapsible=[{"title": "t", "blocks": [chart]}])
        ok = messages.dashboard_blocks(collapsible=[{"title": "t", "blocks": [{"type": "divider"}]}])[0]
        self.assertEqual(ok[0]["child_blocks"], [{"type": "divider"}])

    def test_buttons_and_markdown_limits(self):
        with self.assertRaisesRegex(ValueError, "style"):
            messages.dashboard_blocks(buttons=[{"text": "a", "url": "https://x", "style": "green"}])
        with self.assertRaisesRegex(ValueError, "1-25"):
            messages.dashboard_blocks(buttons=[{"text": "a", "url": "https://x"}] * 26)
        with self.assertRaisesRegex(ValueError, "markdown"):
            messages.dashboard_blocks(markdown="x" * 12_001)

    def test_zero_stat_value_is_kept(self):
        blocks = messages.dashboard_blocks(stats=[{"value": 0, "label": "late"}])[0]
        self.assertIn("*0*", blocks[0]["rows"][0]["items"][0]["block"]["text"]["text"])


class ApiCallTests(unittest.TestCase):
    def test_send_and_update_only_send_blocks_when_given(self):
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2"}) as api:
            messages.send_message("C1", "hi")
            self.assertEqual(api.call_args.args, ("chat.postMessage", {"channel": "C1", "text": "hi", "blocks": None, "metadata": None}))
            messages.update_message("C1", "1.2", "new")
            self.assertEqual(api.call_args.args[1]["blocks"], None)
            messages.update_message("C1", "1.2", "new", blocks=[])
            self.assertEqual(api.call_args.args[1]["blocks"], [])

    def test_send_thread_broadcast(self):
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2"}) as api:
            messages.send_message("C1", "hi", thread_ts="1.1", reply_broadcast=True, blocks=[{"type": "divider"}])
            payload = api.call_args.args[1]
            self.assertEqual((payload["thread_ts"], payload["reply_broadcast"], payload["blocks"]), ("1.1", True, [{"type": "divider"}]))

    def test_schedule_accepts_iso_and_unix(self):
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "scheduled_message_id": "Q1", "post_at": 1}) as api:
            messages.schedule_message("C1", "hi", "2030-01-01T00:00:00Z", blocks=[{"type": "divider"}])
            payload = api.call_args.args[1]
            self.assertEqual(payload["post_at"], 1893456000)
            self.assertEqual(payload["blocks"], [{"type": "divider"}])
            messages.schedule_message("C1", "hi", 1893456000.0)
            self.assertEqual(api.call_args.args[1]["post_at"], 1893456000)

    def test_post_chart_adds_intro_section(self):
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2"}) as api:
            out = messages.post_chart("C1", [bar()], text="*Late* tickets", thread_ts="1.1")
            payload = api.call_args.args[1]
            self.assertEqual([b["type"] for b in payload["blocks"]], ["section", "data_visualization"])
            self.assertEqual((payload["text"], payload["thread_ts"]), ("*Late* tickets", "1.1"))
            self.assertEqual(out, {"channel": "C1", "ts": "1.2", "blocks": 2})

    def test_dashboard_post_sends_attachments(self):
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2"}) as api:
            out = messages.post_dashboard("C1", title="T", charts=[bar()], accent_color="good")
            payload = api.call_args.args[1]
            self.assertEqual(payload["attachments"][0]["color"], "good")
            self.assertEqual(out["blocks"], 2)
            messages.post_dashboard("C1", title="T", stats=[{"value": 1, "label": "x"}])
            self.assertIsNone(api.call_args.args[1]["attachments"])

    def test_post_chart_rejects_before_calling_slack(self):
        with mock.patch.object(messages, "api") as api:
            with self.assertRaises(ValueError):
                messages.post_chart("C1", [bar(title="")])
            api.assert_not_called()

    def test_ephemeral_and_me(self):
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2", "message_ts": "9.9"}) as api:
            self.assertEqual(messages.post_ephemeral("C1", "U1", "psst")["message_ts"], "9.9")
            self.assertEqual(api.call_args.args[1]["user"], "U1")
            messages.me_message("C1", "is away")
            self.assertEqual(api.call_args.args, ("chat.meMessage", {"channel": "C1", "text": "is away"}))


class ValidateTests(unittest.TestCase):
    def test_valid(self):
        with mock.patch.object(messages, "api", return_value={"ok": True}):
            out = messages.validate_blocks([{"type": "divider"}])
        self.assertTrue(out["valid"])
        self.assertTrue(out["preview_url"].startswith("https://app.slack.com/block-kit-builder/#%7B%22blocks%22:"))

    def test_invalid_errors_are_parsed(self):
        err = RuntimeError("slack blocks.validate failed: invalid_blocks [{'code': 'failed_constraint', 'message': 'unsupported type: bogus', 'pointer': '/0/text/type'}]")
        with mock.patch.object(messages, "api", side_effect=err):
            out = messages.validate_blocks([{"type": "section"}])
        self.assertFalse(out["valid"])
        self.assertEqual(out["errors"][0]["pointer"], "/0/text/type")

    def test_other_errors_propagate(self):
        with mock.patch.object(messages, "api", side_effect=RuntimeError("slack blocks.validate failed: invalid_auth")):
            with self.assertRaisesRegex(RuntimeError, "invalid_auth"):
                messages.validate_blocks([])


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.png = os.path.join(self.dir.name, "chart.png")
        with open(self.png, "wb") as f:
            f.write(b"\x89PNG")

    def test_rejects_missing_and_non_image(self):
        with self.assertRaises(FileNotFoundError):
            messages.post_image("C1", os.path.join(self.dir.name, "nope.png"))
        pdf = os.path.join(self.dir.name, "a.pdf")
        open(pdf, "wb").close()
        with self.assertRaisesRegex(ValueError, "image block supports"):
            messages.post_image("C1", pdf)

    def test_upload_then_post_image_block(self):
        with mock.patch.object(messages, "upload_unshared", return_value={"file_id": "F1", "permalink": "https://x/f1"}), \
                mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2"}) as api:
            out = messages.post_image("C1", self.png, title="Chart", text="intro")
        payload = api.call_args.args[1]
        self.assertEqual([b["type"] for b in payload["blocks"]], ["section", "image"])
        image = payload["blocks"][1]
        self.assertEqual((image["slack_file"], image["alt_text"], image["title"]["text"]), ({"id": "F1"}, "Chart", "Chart"))
        self.assertEqual(out["file_id"], "F1")

    def test_waits_until_slack_has_processed_the_file(self):
        not_ready = RuntimeError("slack chat.postMessage failed: invalid_blocks ['[ERROR] invalid slack file [json-pointer:/blocks/0/slack_file.id/slack_file]']")
        with mock.patch.object(messages, "api", side_effect=[not_ready, not_ready, {"channel": "C1", "ts": "1.2"}]) as api, \
                mock.patch.object(messages.time, "sleep") as sleep:
            resp = messages._post_when_file_ready({"channel": "C1"})
        self.assertEqual(resp["ts"], "1.2")
        self.assertEqual((api.call_count, sleep.call_count), (3, 2))

    def test_other_post_errors_are_not_retried(self):
        with mock.patch.object(messages, "api", side_effect=RuntimeError("slack chat.postMessage failed: channel_not_found")) as api, \
                mock.patch.object(messages.time, "sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, "channel_not_found"):
                messages._post_when_file_ready({"channel": "C1"})
        self.assertEqual((api.call_count, sleep.call_count), (1, 0))

    def test_gives_up_after_the_attempt_budget(self):
        not_ready = RuntimeError("invalid slack file")
        with mock.patch.object(messages, "api", side_effect=not_ready) as api, mock.patch.object(messages.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "invalid slack file"):
                messages._post_when_file_ready({"channel": "C1"})
        self.assertEqual(api.call_count, messages.FILE_READY_ATTEMPTS)


class MetadataTests(unittest.TestCase):
    MD = {"event_type": "gr_report", "event_payload": {"month": "2026-11"}}

    def test_validation(self):
        self.assertEqual(messages._metadata(self.MD), self.MD)
        self.assertIsNone(messages._metadata(None))
        for bad in ({"event_type": "a.b", "event_payload": {}}, {"event_type": "x"}, {"event_type": "x", "event_payload": "s"}, "x"):
            with self.subTest(bad):
                with self.assertRaisesRegex(ValueError, "metadata"):
                    messages._metadata(bad)

    def test_sent_with_every_posting_tool(self):
        table = {"header": ["A"], "rows": [["x"]], "caption": "c"}
        with mock.patch.object(messages, "api", return_value={"channel": "C1", "ts": "1.2"}) as api:
            messages.send_message("C1", "hi", metadata=self.MD)
            messages.post_chart("C1", [bar()], metadata=self.MD)
            messages.post_table("C1", **table, metadata=self.MD)
            messages.post_dashboard("C1", summary="s", metadata=self.MD)
            for call in api.call_args_list:
                self.assertEqual(call.args[1]["metadata"], self.MD, call.args[0])

    def test_bad_metadata_stops_before_calling_slack(self):
        with mock.patch.object(messages, "api") as api:
            with self.assertRaises(ValueError):
                messages.post_chart("C1", [bar()], metadata={"event_type": "a b", "event_payload": {}})
            api.assert_not_called()


class DateTests(unittest.TestCase):
    def test_token_and_fallback(self):
        self.assertEqual(messages.date_token(1795801446, "date"), "<!date^1795801446^{date_short_pretty}|2026-11-27 17:44 UTC>")
        self.assertIn("{ago}", messages.date_token("1795801446", "ago"))
        with self.assertRaisesRegex(ValueError, "style"):
            messages.date_token(1795801446, "weird")

    def test_iso_input(self):
        self.assertIn("^1893456000^", messages.date_token("2030-01-01T00:00:00Z"))

    def test_expand_markers(self):
        out = messages.expand_dates("a {{date:1795801446}} b {{date:1795801446:time}} c {{date:12}}")
        self.assertIn("<!date^1795801446^{date_short_pretty} {time}|", out)
        self.assertIn("^{time}|", out)
        self.assertIn("{{date:12}}", out)

    def test_mrkdwn_texts_expand_everywhere(self):
        blocks = messages.dashboard_blocks(summary="Run {{date:1795801446:ago}}", stats=[{"value": 1, "label": "since {{date:1795801446:date}}"}],
                                           footer="at {{date:1795801446}}")[0]
        text = str(blocks)
        self.assertNotIn("{{date", text)
        self.assertEqual(text.count("<!date^"), 4)  # summary, stat label, its layout fallback, footer

    def test_rich_date_element_and_table_cell(self):
        el = messages.rich_date(1795801446)
        self.assertEqual((el["type"], el["timestamp"], el["format"]), ("date", 1795801446, "{date_short_pretty} {time}"))
        block = messages.table_block(["When"], [[{"date": 1795801446, "style": "ago"}]], caption="c")
        cell = block["rows"][1][0]
        self.assertEqual(cell["elements"][0]["elements"][0]["format"], "{ago}")


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.png = os.path.join(self.dir.name, "a.png")
        with open(self.png, "wb") as f:
            f.write(b"\x89PNG")
        self.calls = []

    def fake_api(self, method, payload=None, get=False):
        self.calls.append((method, payload))
        if method == "blocks.validate":
            return {"ok": True}
        if method == "chat.postMessage":
            return {"channel": "C1", "ts": f"1.{len([c for c in self.calls if c[0] == 'chat.postMessage'])}"}
        if method == "chat.getPermalink":
            return {"permalink": "https://x/p1"}
        return {"ok": True}

    def methods(self):
        return [m for m, _ in self.calls]

    def run_report(self, **kw):
        args = {"title": "Report", "summary": ["one", "two"], "kpis": [{"value": 1, "label": "a"}]}
        args.update(kw)
        with mock.patch.object(messages, "api", side_effect=self.fake_api), \
                mock.patch.object(messages, "upload_unshared", return_value={"file_id": "F1", "permalink": "https://x/f1"}) as up:
            self.upload = up
            return messages.post_report("C1", **args)

    def test_root_and_thread_posted_after_validation(self):
        out = self.run_report(charts=[bar()], metadata={"event_type": "r", "event_payload": {}}, text="notify",
                              thread=[{"title": "Detail", "text": "body", "charts": [bar()], "table": {"header": ["A"], "rows": [["x"]], "caption": "c"}},
                                      {"title": "Pics", "images": [self.png, {"path": self.png, "alt_text": "alt", "title": "T"}]}])
        self.assertEqual(self.methods(), ["blocks.validate"] * 3 + ["chat.postMessage"] * 3 + ["chat.getPermalink"])
        posts = [p for m, p in self.calls if m == "chat.postMessage"]
        root, r1, r2 = posts
        self.assertEqual((root["text"], root["metadata"]["event_type"]), ("notify", "r"))
        self.assertNotIn("thread_ts", root)
        self.assertEqual([b["type"] for b in root["blocks"]], ["header", "section", "layout", "data_visualization"])
        self.assertEqual(root["blocks"][1]["text"]["text"], "• one\n• two")
        self.assertEqual([b["type"] for b in r1["blocks"]], ["section", "data_visualization", "data_table"])
        self.assertEqual((r1["thread_ts"], r1["text"]), ("1.1", "Detail"))
        self.assertEqual(r1["blocks"][0]["text"]["text"], "*Detail*\nbody")
        images = [b for b in r2["blocks"] if b["type"] == "image"]
        self.assertEqual([i["slack_file"] for i in images], [{"id": "F1"}] * 2)
        self.assertEqual((images[1]["alt_text"], images[1]["title"]["text"]), ("alt", "T"))
        self.assertEqual(out, {"channel": "C1", "ts": "1.1", "reply_ts": ["1.2", "1.3"], "permalink": "https://x/p1"})

    def test_validation_uses_placeholder_images_and_accent_attachment(self):
        self.run_report(charts=[bar()], accent_color="good", thread=[{"title": "Pics", "images": [self.png]}])
        validated = [p["blocks"] for m, p in self.calls if m == "blocks.validate"]
        self.assertEqual([b["type"] for b in validated[0]], ["header", "section", "layout"])
        self.assertEqual([b["type"] for b in validated[1]], ["data_visualization"])
        self.assertEqual(validated[2][1]["image_url"], messages.PLACEHOLDER_IMAGE)
        root = [p for m, p in self.calls if m == "chat.postMessage"][0]
        self.assertEqual(root["attachments"][0]["color"], "good")

    def test_local_error_posts_nothing(self):
        with mock.patch.object(messages, "api", side_effect=self.fake_api), mock.patch.object(messages, "upload_unshared", return_value={"file_id": "F1", "permalink": "https://x/f1"}) as up:
            with self.assertRaisesRegex(ValueError, "chart title"):
                messages.post_report("C1", "R", summary="s", thread=[{"title": "ok"}, {"title": "bad", "charts": [bar(title="x" * 51)]}])
            with self.assertRaises(FileNotFoundError):
                messages.post_report("C1", "R", summary="s", thread=[{"title": "pic", "images": ["/no/such.png"]}])
            with self.assertRaisesRegex(ValueError, "at least one"):
                messages.post_report("C1", "R")
        self.assertEqual(self.calls, [])
        up.assert_not_called()

    def test_slack_validation_error_posts_nothing(self):
        def api(method, payload=None, get=False):
            self.calls.append((method, payload))
            if method == "blocks.validate" and any(b["type"] == "header" for b in payload["blocks"]):
                return {"ok": True}
            raise RuntimeError("slack blocks.validate failed: invalid_blocks [{'pointer': '/0', 'message': 'nope'}]")
        with mock.patch.object(messages, "api", side_effect=api), mock.patch.object(messages, "upload_unshared", return_value={"file_id": "F1", "permalink": "https://x/f1"}) as up:
            with self.assertRaisesRegex(ValueError, "thread section 1 \\(Detail\\) rejected by blocks.validate, nothing was posted"):
                messages.post_report("C1", "R", summary="s", thread=[{"title": "Detail"}])
        self.assertNotIn("chat.postMessage", self.methods())
        up.assert_not_called()

    def test_upload_failure_deletes_uploaded_files_and_posts_nothing(self):
        uploads = iter([{"file_id": "F1", "permalink": "https://x/f1"}, RuntimeError("upload broke")])

        def upload(path):
            v = next(uploads)
            if isinstance(v, Exception):
                raise v
            return v
        with mock.patch.object(messages, "api", side_effect=self.fake_api), mock.patch.object(messages, "upload_unshared", side_effect=upload):
            with self.assertRaisesRegex(RuntimeError, "upload broke"):
                messages.post_report("C1", "R", summary="s", thread=[{"title": "P", "images": [self.png, self.png]}])
        self.assertNotIn("chat.postMessage", self.methods())
        self.assertIn(("files.delete", {"file": "F1"}), self.calls)

    def test_failure_after_root_names_what_was_posted(self):
        def api(method, payload=None, get=False):
            self.calls.append((method, payload))
            if method == "chat.postMessage" and payload.get("thread_ts"):
                raise RuntimeError("slack chat.postMessage failed: ratelimited")
            return {"ok": True, "channel": "C1", "ts": "1.1"}
        with mock.patch.object(messages, "api", side_effect=api):
            with self.assertRaisesRegex(RuntimeError, r"report partly posted \(root 1.1, 0 of 1 replies\)"):
                messages.post_report("C1", "R", summary="s", thread=[{"title": "T"}])

    def test_section_limit(self):
        with self.assertRaisesRegex(ValueError, "at most 20"):
            messages.post_report("C1", "R", summary="s", thread=[{"title": "t"}] * 21)

    def test_summary_forms_and_limit(self):
        self.assertEqual(messages._summary_text("plain"), "plain")
        self.assertEqual(messages._summary_text(["a", "b"]), "• a\n• b")
        with self.assertRaisesRegex(ValueError, "summary"):
            messages._summary_text("x" * 3001)


class CatalogTests(unittest.TestCase):
    EXPECTED = {"header", "section", "divider", "context", "context_actions", "actions", "image", "video", "rich_text", "markdown",
                "table", "data_table", "data_visualization", "layout", "container", "card", "carousel", "plan", "task_card", "file", "alert"}

    def test_covers_every_block(self):
        self.assertEqual(set(messages.block_catalog()), self.EXPECTED)

    def test_templates_match_their_type_and_are_json(self):
        import json
        for name, entry in messages.block_catalog().items():
            with self.subTest(name):
                self.assertEqual(entry["template"]["type"], name)
                self.assertTrue(entry["works_in"] and entry["limits"])
                json.dumps(entry)
                for variant in entry.get("variants", {}).values():
                    self.assertEqual(variant["type"], name)

    def test_chart_variants_cover_all_types(self):
        variants = messages.block_catalog("data_visualization")["data_visualization"]
        kinds = {variants["template"]["chart"]["type"]} | {v["chart"]["type"] for v in variants["variants"].values()}
        self.assertEqual(kinds, set(messages.CHART_TYPES))

    def test_single_and_unknown(self):
        self.assertEqual(list(messages.block_catalog("divider")), ["divider"])
        with self.assertRaisesRegex(ValueError, "unknown block_type"):
            messages.block_catalog("sparkline")

    def test_alert_is_marked_modal_only(self):
        self.assertIn("modals only", messages.block_catalog("alert")["alert"]["works_in"])


class BaseToolTests(unittest.TestCase):
    def test_delete_and_permalink(self):
        with mock.patch.object(messages, "api", return_value={"permalink": "https://x/p"}) as api:
            self.assertEqual(messages.delete_message("C1", "1.2"), {"channel": "C1", "ts": "1.2", "deleted": True})
            self.assertEqual(messages.get_permalink("C1", "1.2"), {"permalink": "https://x/p"})
        self.assertEqual(api.call_args_list[0].args, ("chat.delete", {"channel": "C1", "ts": "1.2"}))
        self.assertEqual(api.call_args_list[1].args, ("chat.getPermalink", {"channel": "C1", "message_ts": "1.2"}))
        self.assertTrue(api.call_args_list[1].kwargs["get"])

    def test_list_scheduled_filters_by_channel(self):
        resp = {"scheduled_messages": [{"id": "Q1", "channel_id": "C1", "post_at": 5, "text": "hi"}]}
        with mock.patch.object(messages, "api", return_value=resp) as api:
            self.assertEqual(messages.list_scheduled_messages("C1")["messages"], [{"id": "Q1", "channel": "C1", "post_at": 5, "text": "hi"}])
            messages.list_scheduled_messages()
        self.assertEqual([c.args[1] for c in api.call_args_list], [{"channel": "C1", "cursor": None, "limit": 100}, {"channel": None, "cursor": None, "limit": 100}])

    def test_delete_scheduled(self):
        with mock.patch.object(messages, "api") as api:
            out = messages.delete_scheduled_message("C1", "Q1")
        api.assert_called_once_with("chat.deleteScheduledMessage", {"channel": "C1", "scheduled_message_id": "Q1"})
        self.assertTrue(out["deleted"])


class DraftTests(unittest.TestCase):
    DRAFT = {"draft": {"id": "Dr1", "team_id": "T1"}}

    def test_draft_payload(self):
        with mock.patch.object(messages, "api", return_value=self.DRAFT) as api:
            out = messages.send_message_draft("C1", "**hello**", thread_ts="1.2")
        method, payload = api.call_args.args
        self.assertEqual(method, "drafts.create")
        self.assertEqual(payload["destinations"], [{"channel_id": "C1", "thread_ts": "1.2"}])
        self.assertEqual(payload["blocks"], [{"type": "markdown", "text": "**hello**"}])
        self.assertEqual((payload["file_ids"], payload["is_from_composer"]), ([], False))
        self.assertEqual(out, {"draft_id": "Dr1", "channel_id": "C1", "channel_link": "https://app.slack.com/client/T1/C1"})

    def test_draft_without_thread_has_no_thread_key(self):
        with mock.patch.object(messages, "api", return_value=self.DRAFT) as api:
            messages.send_message_draft("C1", "x")
        self.assertEqual(api.call_args.args[1]["destinations"], [{"channel_id": "C1"}])

    def test_user_id_resolves_to_open_dm(self):
        with mock.patch.object(messages, "dm_channel", return_value="D9") as dm, mock.patch.object(messages, "api", return_value=self.DRAFT) as api:
            out = messages.send_message_draft("U1", "x")
        dm.assert_called_once_with("U1")
        self.assertEqual(api.call_args.args[1]["destinations"], [{"channel_id": "D9"}])
        self.assertEqual(out["channel_id"], "D9")

    def test_rejects_empty_and_oversized_text(self):
        for bad in ("", "x" * 12_001):
            with self.assertRaises(ValueError):
                messages.send_message_draft("C1", bad)

    def test_existing_draft_error_surfaces(self):
        with mock.patch.object(messages, "api", side_effect=RuntimeError("slack drafts.create failed: attached_draft_exists")):
            with self.assertRaisesRegex(RuntimeError, "attached_draft_exists"):
                messages.send_message_draft("C1", "x")


class RegistryTests(unittest.TestCase):
    def test_every_tool_is_well_formed(self):
        for name, (fn, desc, sch) in messages.TOOLS.items():
            with self.subTest(name):
                self.assertTrue(callable(fn) and desc)
                self.assertEqual(sch["type"], "object")
                for req in sch["required"]:
                    self.assertIn(req, sch["properties"])

    def test_report_tool_registered(self):
        fn, desc, sch = messages.TOOLS["slack_post_report"]
        self.assertEqual(sch["required"], ["channel_id", "title"])
        for tool in ("slack_send_message", "slack_post_chart", "slack_post_table", "slack_post_dashboard", "slack_post_report"):
            self.assertIn("metadata", messages.TOOLS[tool][2]["properties"], tool)
        self.assertNotIn("metadata", messages.TOOLS["slack_schedule_message"][2]["properties"])

    def test_flags(self):
        self.assertEqual(messages.READ_ONLY, {"slack_validate_blocks", "slack_block_catalog", "slack_list_scheduled_messages", "slack_get_permalink"})
        self.assertLessEqual(messages.READ_ONLY | messages.DESTRUCTIVE, set(messages.TOOLS))
        self.assertEqual(messages.DESTRUCTIVE, {"slack_update_message", "slack_delete_message", "slack_delete_scheduled_message"})


if __name__ == "__main__":
    unittest.main()
