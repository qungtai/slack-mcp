"""Offline tests for tools/canvases.py: read/create/update, admin and the report builder."""
import os
import unittest
from unittest import mock

from slack_mcp import guard
from slack_mcp.tools import canvases, people


class Calls:
    """Fake api(): records calls and answers from a method -> response table (or one response for every method)."""

    def __init__(self, resp=None, by_method=None):
        self.resp, self.by_method, self.calls = resp or {}, by_method or {}, []

    def __call__(self, method, payload=None, get=False):
        self.calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return {"ok": True, **self.by_method.get(method, self.resp)}


class AdminTest(unittest.TestCase):
    def test_sections_lookup_builds_criteria(self):
        fake = Calls({"sections": [{"id": "temp:C:1"}]})
        with mock.patch.object(people, "api", fake):
            out = canvases.slack_canvas_admin("sections_lookup", canvas_id="F1", section_types=["h1"], contains_text="Plan")
        self.assertEqual(fake.calls, [("canvases.sections.lookup", {"canvas_id": "F1", "criteria": {"section_types": ["h1"], "contains_text": "Plan"}}, False)])
        self.assertEqual(out, {"sections": [{"id": "temp:C:1"}]})

    def test_sections_lookup_needs_criteria(self):
        with self.assertRaisesRegex(ValueError, "needs: criteria"):
            canvases.slack_canvas_admin("sections_lookup", canvas_id="F1")

    def test_section_types_rejected_elsewhere(self):
        with self.assertRaisesRegex(ValueError, "does not take"):
            canvases.slack_canvas_admin("delete", canvas_id="F1", contains_text="x")

    def test_channel_canvas_markdown(self):
        fake = Calls({"canvas_id": "F9"})
        with mock.patch.object(people, "api", fake):
            canvases.slack_canvas_admin("channel_canvas_create", channel_id="C1", title="T", markdown="# hi")
        self.assertEqual(fake.calls[0][1], {"channel_id": "C1", "title": "T", "document_content": {"type": "markdown", "markdown": "# hi"}})

    def test_markdown_rejected_on_other_action(self):
        with self.assertRaisesRegex(ValueError, "does not take: markdown"):
            canvases.slack_canvas_admin("delete", canvas_id="F1", markdown="x")

    def test_access_set_requires_level(self):
        with self.assertRaisesRegex(ValueError, "needs: access_level"):
            canvases.slack_canvas_admin("access_set", canvas_id="F1", user_ids=["U1"])


class ReadCanvasTest(unittest.TestCase):
    def read(self, content, ids, title="Plan"):
        fake = Calls(by_method={"canvases.getContent": {"content": content}, "files.info": {"file": {"title": title, "permalink": "https://x/F1"}},
                                "canvases.sections.lookup": {"sections": [{"id": i} for i in ids]}})
        with mock.patch.object(canvases, "api", fake):
            return canvases.slack_read_canvas("F1"), fake

    def test_strips_title_and_labels_headings(self):
        out, fake = self.read("# Plan\n\n# Goals\n\ntext\n\n## Risks\n\n- a\n", ["s1", "s2"])
        self.assertEqual(out["content"], "# Goals\n\ntext\n\n## Risks\n\n- a\n")
        self.assertEqual(out["sections"], [{"section_id": "s1", "level": 1, "heading": "Goals"}, {"section_id": "s2", "level": 2, "heading": "Risks"}])
        self.assertEqual((out["title"], out["url"]), ("Plan", "https://x/F1"))
        self.assertEqual(fake.calls[2], ("canvases.sections.lookup", {"canvas_id": "F1", "criteria": {"section_types": ["any_header"]}}, False))

    def test_headings_in_code_fences_are_not_sections(self):
        out, _ = self.read("# Plan\n\n```\n# not a heading\n```\n\n## Real\n", ["s1"])
        self.assertEqual([s["heading"] for s in out["sections"]], ["Real"])

    def test_count_mismatch_keeps_ids_only(self):
        out, _ = self.read("# Plan\n\n## One\n\n## Two\n", ["s1"])
        self.assertEqual(out["sections"], [{"section_id": "s1"}])

    def test_title_not_at_start_is_left_alone(self):
        out, _ = self.read("# Other\n\ntext", [], title="Plan")
        self.assertEqual(out["content"], "# Other\n\ntext")


class CreateCanvasTest(unittest.TestCase):
    def test_creates_and_returns_url(self):
        fake = Calls(by_method={"canvases.create": {"canvas_id": "F1"}, "files.info": {"file": {"permalink": "https://x/F1"}}})
        with mock.patch.object(canvases, "api", fake), mock.patch("slack_mcp.tools.content.api", fake):
            out = canvases.slack_create_canvas("Plan", "# Goals")
        self.assertEqual(out, {"canvas_id": "F1", "url": "https://x/F1"})
        self.assertEqual(fake.calls[0], ("canvases.create", {"title": "Plan", "document_content": {"type": "markdown", "markdown": "# Goals"}}, False))

    def test_validation_sends_nothing(self):
        fake = Calls()
        with mock.patch.object(canvases, "api", fake):
            for title, content, msg in [("", "x", "title must be"), ("x" * 256, "x", "limit is 255"), ("T", "", "content must be"),
                                        ("T", "x" * (canvases.CANVAS_MARKDOWN_LIMIT + 1), "content is")]:
                with self.assertRaisesRegex(ValueError, msg):
                    canvases.slack_create_canvas(title, content)
        self.assertEqual(fake.calls, [])


class UpdateCanvasTest(unittest.TestCase):
    def update(self, **kw):
        fake = Calls(by_method={"files.info": {"file": {"permalink": "https://x/F1"}}})
        with mock.patch.object(canvases, "api", fake), mock.patch("slack_mcp.tools.content.api", fake):
            out = canvases.slack_update_canvas("F1", **kw)
        return out, [c for c in fake.calls if c[0] == "canvases.edit"]

    def test_edit_types_map_to_one_change_per_call_in_order(self):
        out, edits = self.update(title="New", sections=[
            {"edit_type": "append", "section_id": "s1", "content": "a"}, {"edit_type": "prepend", "section_id": "s2", "content": "b"},
            {"edit_type": "replace", "section_id": "s3", "content": "# c"}, {"edit_type": "delete", "section_id": "s4"},
            {"edit_type": "append", "content": "end"}, {"edit_type": "prepend", "content": "start"}])
        doc = lambda md: {"type": "markdown", "markdown": md}  # noqa: E731
        self.assertEqual([c[1]["changes"] for c in edits], [
            [{"operation": "insert_after", "section_id": "s1", "document_content": doc("a")}],
            [{"operation": "insert_before", "section_id": "s2", "document_content": doc("b")}],
            [{"operation": "replace", "section_id": "s3", "document_content": doc("# c")}],
            [{"operation": "delete", "section_id": "s4"}],
            [{"operation": "insert_at_end", "document_content": doc("end")}],
            [{"operation": "insert_at_start", "document_content": doc("start")}],
            [{"operation": "rename", "title_content": doc("New")}]])
        self.assertEqual(out, {"canvas_id": "F1", "url": "https://x/F1", "applied": 7})

    def test_single_edit_form(self):
        _, edits = self.update(action="append", section_id="s1", content="x")
        self.assertEqual(edits[0][1]["changes"][0]["operation"], "insert_after")
        with self.assertRaisesRegex(ValueError, "not both"):
            self.update(sections=[{"edit_type": "append", "content": "x"}], action="append", content="y")

    def test_validated_before_any_call(self):
        fake = Calls()
        bad = [({}, "pass sections or title"), ({"sections": [{"edit_type": "replace", "content": "x"}]}, "replace section_id"),
               ({"sections": [{"edit_type": "delete"}]}, "delete section_id"), ({"sections": [{"edit_type": "append"}]}, "content must be"),
               ({"sections": [{"edit_type": "swap", "content": "x"}]}, "edit_type must be"),
               ({"sections": [{"edit_type": "append", "content": "x", "bogus": 1}]}, "unknown keys"),
               ({"sections": [{"edit_type": "append", "content": "x"}] * 101}, "at most 100"),
               ({"sections": [{"edit_type": "append", "content": "ok"}, {"edit_type": "append"}]}, "edit 2 content")]
        with mock.patch.object(canvases, "api", fake):
            for kw, msg in bad:
                with self.subTest(msg=msg), self.assertRaisesRegex(ValueError, msg):
                    canvases.slack_update_canvas("F1", **kw)
        self.assertEqual(fake.calls, [])

    def test_failure_says_how_many_edits_were_applied(self):
        def fake(method, payload=None, get=False):
            if payload["changes"][0].get("section_id") == "bad":
                raise RuntimeError("slack canvases.edit failed: canvas_editing_failed")
            return {"ok": True}
        sections = [{"edit_type": "append", "section_id": "s1", "content": "a"}, {"edit_type": "delete", "section_id": "bad"}]
        with mock.patch.object(canvases, "api", fake):
            with self.assertRaisesRegex(RuntimeError, r"canvas_editing_failed \(edit 2 of 2; the 1 before it were applied\)"):
                canvases.slack_update_canvas("F1", sections=sections)


class CanvasTableTest(unittest.TestCase):
    def test_numbers_right_aligned_and_formatted(self):
        (md,) = canvases.canvas_table(["Channel", "Spend"], [["Search", 1234.5], ["Meta", 10]], caption="Spend")
        self.assertEqual(md, "_Spend_\n\n| Channel | Spend |\n|:---|---:|\n| Search | 1,234.5 |\n| Meta | 10 |")

    def test_splits_at_300_cells_and_repeats_header(self):
        rows = [[f"r{i}", i, i] for i in range(250)]
        chunks = canvases.canvas_table(["a", "b", "c"], rows, caption="Big")
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            cells = sum(line.count("|") - 1 for line in chunk.splitlines() if line.startswith("| "))
            self.assertLessEqual(cells, 300)
            self.assertIn("| a | b | c |", chunk)
        self.assertEqual(sum(c.count("| r") for c in chunks), 250)
        self.assertIn("_Big (continued)_", chunks[1])

    def test_escapes_pipes_newlines_and_leading_markup(self):
        (md,) = canvases.canvas_table(["h"], [["0.96"], ["-5%"], ["- item"], ["a|b"], ["x\ny"], ["> quote"], ["1. one"], [None],
                                              [{"text": "go", "url": "https://x.io"}]])
        self.assertIn("| 0.96 |", md)
        self.assertIn("| -5% |", md)
        self.assertIn("| \\- item |", md)
        self.assertIn("| a\\|b |", md)
        self.assertIn("| x<br>y |", md)
        self.assertIn("| \\> quote |", md)
        self.assertIn("| \\1. one |", md)
        self.assertIn("| [go](https://x.io) |", md)

    def test_row_width_and_align_validation(self):
        with self.assertRaisesRegex(ValueError, "row 1 has 1 cells"):
            canvases.canvas_table(["a", "b"], [["x"]])
        with self.assertRaisesRegex(ValueError, "align"):
            canvases.canvas_table(["a"], [["x"]], align=["middle"])


class ReportMarkdownTest(unittest.TestCase):
    def md(self, sections):
        return canvases.report_markdown(sections, lambda p: "https://files/x.png")

    def test_order_and_syntax(self):
        md = self.md([{"divider": True, "heading": "Plan", "level": 1, "callout": "Heads up", "markdown": "Body",
                       "columns": ["L", "R"], "checklist": ["a", {"text": "b", "done": True}]}])
        self.assertEqual(md, "---\n\n# Plan\n\n::: {.callout}\nHeads up\n:::\n\nBody\n\n"
                             "::: {.layout}\n::: {.column}\nL\n:::\n::: {.column}\nR\n:::\n:::\n\n- [ ] a\n- [x] b")

    def test_image_validation(self):
        with self.assertRaisesRegex(ValueError, "canvas images must be"):
            self.md([{"images": [os.path.abspath(__file__)]}])
        with self.assertRaises(FileNotFoundError):
            self.md([{"images": ["/nonexistent/a.png"]}])

    def test_rejections(self):
        bad = [({"heading": "x", "level": 4}, "level must be"), ({"columns": ["only"]}, "columns takes 2 to 3"),
               ({"columns": ["a", "b", "c", "d"]}, "columns takes 2 to 3"), ({"callout": "| a |\n|---|"}, "cannot sit inside"),
               ({"columns": ["x", "{.callout}"]}, "cannot sit inside"), ({"markdown": "#### deep"}, "only support headings"),
               ({}, "is empty"), ({"heading": "x", "bogus": 1}, "unknown keys"), ({"heading": " "}, "non-empty")]
        for sec, msg in bad:
            with self.subTest(sec=sec), self.assertRaisesRegex(ValueError, msg):
                self.md([sec])

    def test_size_limit(self):
        with self.assertRaisesRegex(ValueError, "limit is"):
            self.md([{"markdown": "x" * (canvases.CANVAS_MARKDOWN_LIMIT + 1)}])
        with self.assertRaisesRegex(ValueError, "non-empty list"):
            self.md([])


class CanvasReportTest(unittest.TestCase):
    def test_nothing_is_sent_when_a_section_is_invalid(self):
        fake = Calls()
        with mock.patch.object(canvases, "api", fake), mock.patch.object(canvases, "upload_unshared", side_effect=AssertionError("uploaded")):
            with self.assertRaises(ValueError):
                canvases.slack_canvas_report("T", [{"heading": "ok", "markdown": "x"}, {"columns": ["only one"]}])
            with self.assertRaises(FileNotFoundError):
                canvases.slack_canvas_report("T", [{"images": ["/nonexistent/a.png"]}])
        self.assertEqual(fake.calls, [])

    def run_report(self, **kw):
        fake = Calls({"canvas_id": "F1", "ts": "1.2", "file": {"permalink": "https://x.slack.com/docs/T/F1"}})
        with mock.patch.object(canvases, "api", fake), mock.patch("slack_mcp.tools.content.api", fake):
            return canvases.slack_canvas_report("Report", [{"markdown": "hi"}], **kw), fake

    def test_standalone_create_then_link_message(self):
        out, fake = self.run_report(channel_id="C1")
        self.assertEqual([c[0] for c in fake.calls], ["canvases.create", "files.info", "chat.postMessage"])
        self.assertEqual(out, {"canvas_id": "F1", "url": "https://x.slack.com/docs/T/F1", "images": 0, "message_ts": "1.2"})
        self.assertEqual(fake.calls[0][1]["document_content"], {"type": "markdown", "markdown": "hi"})

    def test_channel_canvas_mode(self):
        _, fake = self.run_report(channel_id="C1", channel_as="channel_canvas")
        self.assertEqual(fake.calls[0][0], "conversations.canvases.create")
        self.assertEqual(fake.calls[0][1]["channel_id"], "C1")
        self.assertNotIn("chat.postMessage", [c[0] for c in fake.calls])

    def test_argument_checks(self):
        with self.assertRaisesRegex(ValueError, "needs channel_id"):
            canvases.slack_canvas_report("R", [{"markdown": "hi"}], channel_as="channel_canvas")
        with self.assertRaisesRegex(ValueError, "limit is 255"):
            canvases.slack_canvas_report("x" * 256, [{"markdown": "hi"}])
        with self.assertRaisesRegex(ValueError, "link or channel_canvas"):
            canvases.slack_canvas_report("R", [{"markdown": "hi"}], channel_as="tab")

    def test_images_are_uploaded_once_and_embedded_by_permalink(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chart.png")
        uploads = []

        def upload(p):
            uploads.append(p)
            return {"file_id": "F7", "permalink": "https://x.slack.com/files/F7"}
        fake = Calls({"canvas_id": "F1", "file": {"permalink": "u"}})
        with mock.patch.object(canvases, "api", fake), mock.patch("slack_mcp.tools.content.api", fake), \
                mock.patch.object(canvases, "upload_unshared", upload), mock.patch.object(canvases.os.path, "isfile", return_value=True):
            out = canvases.slack_canvas_report("R", [{"images": [path, {"path": path, "alt": "again"}]}])
        self.assertEqual((uploads, out["images"]), ([path], 1))
        self.assertEqual(fake.calls[0][1]["document_content"]["markdown"], "![chart](https://x.slack.com/files/F7)\n\n![again](https://x.slack.com/files/F7)")


class RegistryTest(unittest.TestCase):
    def test_flags(self):
        self.assertEqual(canvases.TOOLSET, "canvases")
        self.assertEqual(set(canvases.TOOLS), {"slack_read_canvas", "slack_create_canvas", "slack_update_canvas", "slack_canvas_admin", "slack_canvas_report"})
        self.assertEqual(canvases.READ_ONLY, {"slack_read_canvas"})
        self.assertTrue(canvases.DESTRUCTIVE <= set(canvases.TOOLS))
        for _fn, desc, sch in canvases.TOOLS.values():
            self.assertTrue(desc)
            self.assertEqual(sch["type"], "object")

    def test_guard_treats_reads_as_reads_and_edits_as_writes(self):
        for method in ("canvases.getContent", "canvases.sections.lookup", "files.info"):
            self.assertTrue(guard.is_read(method), method)
        for method in ("canvases.create", "canvases.edit", "canvases.delete", "canvases.access.set", "conversations.canvases.create"):
            self.assertFalse(guard.is_read(method), method)

    def test_hosted_argument_names_are_kept(self):
        props = {name: set(spec[2]["properties"]) for name, spec in canvases.TOOLS.items()}
        self.assertEqual(props["slack_read_canvas"], {"canvas_id"})
        self.assertEqual(props["slack_create_canvas"], {"title", "content"})
        self.assertLessEqual({"canvas_id", "sections", "action", "content", "section_id"}, props["slack_update_canvas"])


if __name__ == "__main__":
    unittest.main()
