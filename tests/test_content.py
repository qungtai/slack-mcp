"""Offline tests for tools/content.py: files, skills and the shared helpers."""
import unittest
from unittest import mock

from slack_mcp.tools import content, people


class Calls:
    def __init__(self, resp=None):
        self.resp, self.calls = resp or {}, []

    def __call__(self, method, payload=None, get=False):
        self.calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return {"ok": True, **self.resp}


class FilesTest(unittest.TestCase):
    def test_list_is_get_and_compact(self):
        fake = Calls({"files": [{"id": "F1", "name": "a.png", "url_private": "u", "size": 3}], "paging": {"total": 1}})
        with mock.patch.object(people, "api", fake):
            out = content.slack_files("list", channel="C1", types="images")
        self.assertEqual(fake.calls, [("files.list", {"channel": "C1", "types": "images"}, True)])
        self.assertEqual(out["files"], [{"id": "F1", "name": "a.png", "size": 3}])

    def test_info_is_compacted(self):
        fake = Calls({"file": {"id": "F1", "title": "T", "comments": [1], "channels": []}})
        with mock.patch.object(people, "api", fake):
            self.assertEqual(content.slack_files("info", file="F1")["file"], {"id": "F1", "title": "T"})

    def test_delete_needs_file(self):
        with self.assertRaisesRegex(ValueError, "needs: file"):
            content.slack_files("delete")

    def test_delete_posts(self):
        fake = Calls()
        with mock.patch.object(people, "api", fake):
            content.slack_files("delete", file="F1")
        self.assertEqual(fake.calls, [("files.delete", {"file": "F1"}, False)])


class SkillsTest(unittest.TestCase):
    def test_create(self):
        fake = Calls({"skill": {"id": "Sk1"}})
        with mock.patch.object(people, "api", fake):
            content.slack_skills("create", display_name="T", instructions="# do it", category="other")
        self.assertEqual(fake.calls, [("slackbot.skills.create", {"display_name": "T", "instructions": "# do it", "category": "other"}, False)])

    def test_update_cannot_take_canvas(self):
        with self.assertRaisesRegex(ValueError, "does not take: canvas_id"):
            content.slack_skills("update", skill_id="S", canvas_id="F1")

    def test_library_methods(self):
        self.assertEqual(content.SKILLS["library_add"][0], "slackbot.skills.library.add")
        self.assertEqual(content.SKILLS["library_remove"][0], "slackbot.skills.library.remove")


class HelpersTest(unittest.TestCase):
    def test_need_text(self):
        self.assertEqual(content.need_text("x", "title"), "x")
        for bad in ("", "  ", None, 3):
            with self.assertRaisesRegex(ValueError, "title must be a non-empty string"):
                content.need_text(bad, "title")

    def test_file_permalink_retries_file_not_found(self):
        answers = [RuntimeError("slack files.info failed: file_not_found"), {"file": {"permalink": "https://x/F1"}}]

        def fake(method, payload=None, get=False):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.object(content, "api", fake), mock.patch.object(content.time, "sleep") as sleep:
            self.assertEqual(content.file_permalink("F1"), "https://x/F1")
        sleep.assert_called_once_with(1)

    def test_file_permalink_gives_up_and_passes_other_errors(self):
        def missing(*a, **k):
            raise RuntimeError("slack files.info failed: file_not_found")

        def denied(*a, **k):
            raise RuntimeError("slack files.info failed: missing_scope")
        with mock.patch.object(content.time, "sleep"):
            with mock.patch.object(content, "api", missing), self.assertRaisesRegex(RuntimeError, "file_not_found"):
                content.file_permalink("F1", attempts=2)
            with mock.patch.object(content, "api", denied), self.assertRaisesRegex(RuntimeError, "missing_scope"):
                content.file_permalink("F1")


class RegistryTest(unittest.TestCase):
    def test_flags(self):
        self.assertEqual(content.TOOLSET, "content")
        self.assertEqual(set(content.TOOLS), {"slack_files", "slack_skills"})
        self.assertTrue(content.DESTRUCTIVE <= set(content.TOOLS))
        self.assertFalse(content.READ_ONLY)
        for _fn, desc, sch in content.TOOLS.values():
            self.assertTrue(desc)
            self.assertEqual(sch["type"], "object")


if __name__ == "__main__":
    unittest.main()
