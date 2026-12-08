"""Offline tests for tools/reading.py: names resolved, pagination, filters and file reading."""
import base64
import unittest
from unittest import mock

import pytest

from slack_mcp.tools import reading


@pytest.fixture(autouse=True)
def fake_identity():
    reading._USER_CACHE.clear()
    reading._BOT_CACHE.clear()
    with mock.patch.object(reading, "get_token", return_value="fake-token"):
        yield

USERS = {
    "U1": {"id": "U1", "name": "maya", "real_name": "Maya Ortiz", "tz": "Europe/Lisbon", "profile": {"display_name": "maya", "title": "Ops", "email": "maya@example.com"}},
    "U2": {"id": "U2", "name": "ravi", "real_name": "Ravi Shah", "profile": {"display_name": ""}},
    "U3": {"id": "U3", "name": "gone", "real_name": "Gone", "deleted": True, "profile": {}},
    "U4": {"id": "U4", "name": "buildbot", "real_name": "Build Bot", "is_bot": True, "profile": {}},
}


class FakeSlack:
    """Answers users.info from USERS and everything else from `responses`; records every call."""

    def __init__(self, responses=None):
        self.responses, self.calls = responses or {}, []

    def __call__(self, method, payload=None, get=False):
        payload = {k: v for k, v in (payload or {}).items() if v is not None}
        self.calls.append((method, payload, get))
        if method == "users.info":
            if payload["user"] not in USERS:
                raise RuntimeError("slack users.info failed: user_not_found")
            return {"ok": True, "user": USERS[payload["user"]]}
        response = self.responses[method]
        return response.pop(0) if isinstance(response, list) else response

    def methods(self):
        return [c[0] for c in self.calls]


def run(fn, responses=None, **kw):
    slack = FakeSlack(responses)
    with mock.patch.object(reading, "api", slack):
        return fn(**kw), slack


class ReadChannelTest(unittest.TestCase):
    HISTORY = {"conversations.history": {"ok": True, "has_more": True, "response_metadata": {"next_cursor": "n1"}, "messages": [
        {"ts": "1795800000.000100", "user": "U1", "text": "ping <@U2> about <#C2|ops>", "reply_count": 2, "reactions": [{"name": "eyes", "count": 3, "users": ["U1"]}],
         "files": [{"id": "F1", "name": "plan.pdf", "mimetype": "application/pdf", "size": 10}]},
        {"ts": "1795799000.000200", "bot_id": "B1", "username": "deploys", "text": "", "subtype": "bot_message", "attachments": [{"fallback": "deployed v2"}]},
        {"ts": "1795798000.000300", "user": "U9", "text": "who am I", "thread_ts": "1795797000.000000"}]}}

    def test_detailed_page(self):
        out, slack = run(reading.read_channel, dict(self.HISTORY), channel_id="C1", limit=3, detailed=True)
        self.assertEqual((out["channel"], out["has_more"], out["next_cursor"]), ("C1", True, "n1"))
        first, second, third = out["messages"]
        self.assertEqual(first, {"ts": "1795800000.000100", "time": "2026-11-27 17:20 UTC", "user": "maya", "user_id": "U1",
                                 "text": "ping @Ravi Shah about <#C2|ops>", "thread": {"ts": "1795800000.000100", "replies": 2},
                                 "reactions": [{"name": "eyes", "count": 3}], "files": [{"id": "F1", "name": "plan.pdf", "mimetype": "application/pdf"}]})
        self.assertEqual((second["user"], second["subtype"], second["attachments"]), ("deploys", "bot_message", ["deployed v2"]))
        self.assertEqual((third["user"], third["thread"]), ("U9", {"ts": "1795797000.000000"}))
        self.assertEqual(slack.methods().count("users.info"), 3)  # U1, U2 once each, U9 not found

    def test_concise_page_drops_extras(self):
        out, _ = run(reading.read_channel, dict(self.HISTORY), channel_id="C1", response_format="concise")
        self.assertEqual(set(out["messages"][0]), {"ts", "time", "user", "text"})

    def test_the_page_is_compact_by_default(self):
        out, _ = run(reading.read_channel, dict(self.HISTORY), channel_id="C1")
        self.assertEqual(set(out["messages"][0]), {"ts", "time", "user", "text"})

    def test_history_call_uses_get_and_never_marks_read(self):
        _, slack = run(reading.read_channel, dict(self.HISTORY), channel_id="C1", limit=5, cursor="c", latest="9", oldest="1")
        history = [c for c in slack.calls if c[0] == "conversations.history"]
        self.assertEqual(history, [("conversations.history", {"channel": "C1", "limit": 5, "cursor": "c", "latest": "9", "oldest": "1"}, True)])
        self.assertNotIn("conversations.mark", slack.methods())

    def test_user_id_reads_the_open_dm(self):
        with mock.patch.object(reading, "dm_channel", return_value="D1") as dm:
            out, slack = run(reading.read_channel, dict(self.HISTORY), channel_id="U2")
        dm.assert_called_once_with("U2")
        self.assertEqual(out["channel"], "D1")
        self.assertEqual(slack.calls[0][1]["channel"], "D1")

    def test_argument_checks(self):
        for kw in ({"limit": 0}, {"limit": 101}, {"response_format": "full"}):
            with self.assertRaises(ValueError):
                run(reading.read_channel, dict(self.HISTORY), channel_id="C1", **kw)

    def test_other_lookup_errors_are_not_swallowed(self):
        with mock.patch.object(reading, "api", side_effect=RuntimeError("slack users.info failed: ratelimited")):
            with self.assertRaisesRegex(RuntimeError, "ratelimited"):
                reading.Directory().user("U1")


class ReadThreadTest(unittest.TestCase):
    def test_replies_call(self):
        resp = {"conversations.replies": {"ok": True, "messages": [{"ts": "1.0", "user": "U1", "text": "root", "reply_count": 1}, {"ts": "2.0", "user": "U2", "text": "answer", "thread_ts": "1.0"}]}}
        out, slack = run(reading.read_thread, resp, channel_id="C1", message_ts="1.0", limit=1000)
        self.assertEqual([m["user"] for m in out["messages"]], ["maya", "Ravi Shah"])
        self.assertEqual(slack.calls[0], ("conversations.replies", {"channel": "C1", "ts": "1.0", "limit": 1000}, True))

    def test_limit_bounds(self):
        with self.assertRaises(ValueError):
            run(reading.read_thread, {}, channel_id="C1", message_ts="1.0", limit=1001)


class ReactionsTest(unittest.TestCase):
    def test_names_and_count(self):
        resp = {"reactions.get": {"ok": True, "message": {"reactions": [{"name": "eyes", "count": 2, "users": ["U1", "U2"]}]}}}
        out, slack = run(reading.get_reactions, resp, channel_id="C1", message_ts="1.0")
        self.assertEqual(out["reactions"], [{"name": "eyes", "count": 2, "users": [{"id": "U1", "name": "maya"}, {"id": "U2", "name": "Ravi Shah"}]}])
        self.assertEqual(slack.calls[0], ("reactions.get", {"channel": "C1", "timestamp": "1.0", "full": True}, True))

    def test_user_list_is_capped_but_count_is_exact(self):
        users = [f"U{i}" for i in range(60)]
        resp = {"reactions.get": {"ok": True, "message": {"reactions": [{"name": "tada", "count": 60, "users": users}]}}}
        with mock.patch.object(reading, "Directory") as directory:
            directory.return_value.name.side_effect = lambda u: u
            out, _ = run(reading.get_reactions, resp, channel_id="C1", message_ts="1.0")
        self.assertEqual((out["reactions"][0]["count"], len(out["reactions"][0]["users"])), (60, 50))

    def test_no_reactions(self):
        out, _ = run(reading.get_reactions, {"reactions.get": {"ok": True, "message": {}}}, channel_id="C1", message_ts="1.0")
        self.assertEqual((out["reactions"], out["message"]), ([], "no reactions"))


class MembersTest(unittest.TestCase):
    RESP = {"conversations.members": {"ok": True, "members": ["U1", "U2", "U3", "U4"], "response_metadata": {"next_cursor": "m2"}}}

    def test_detailed_skips_deleted_and_bots(self):
        out, slack = run(reading.list_channel_members, dict(self.RESP), channel_id="C1")
        self.assertEqual([m["id"] for m in out["members"]], ["U1", "U2"])
        self.assertEqual(out["next_cursor"], "m2")
        self.assertEqual(out["members"][0], {"id": "U1", "username": "maya", "display_name": "maya", "real_name": "Maya Ortiz", "title": "Ops",
                                             "email": "maya@example.com", "timezone": "Europe/Lisbon", "is_bot": False, "deleted": False})
        self.assertEqual(slack.calls[0], ("conversations.members", {"channel": "C1", "limit": 30}, True))

    def test_include_flags(self):
        out, _ = run(reading.list_channel_members, dict(self.RESP), channel_id="C1", response_format="concise", include_deleted=True, include_bots=True)
        self.assertEqual([m["id"] for m in out["members"]], ["U1", "U2", "U3", "U4"])
        self.assertEqual(set(out["members"][0]), {"id", "username", "display_name"})
        self.assertEqual(out["members"][1]["display_name"], "Ravi Shah")

    def test_ids_only_skips_profiles_and_filters(self):
        out, slack = run(reading.list_channel_members, dict(self.RESP), channel_id="C1", response_format="ids_only")
        self.assertEqual(out["members"], ["U1", "U2", "U3", "U4"])
        self.assertEqual(slack.methods(), ["conversations.members"])

    def test_limit_is_capped_at_30(self):
        with self.assertRaises(ValueError):
            run(reading.list_channel_members, dict(self.RESP), channel_id="C1", limit=31)


class UserChannelsTest(unittest.TestCase):
    def page(self, cursor=""):
        return {"ok": True, "response_metadata": {"next_cursor": cursor}, "channels": [
            {"id": "C1", "name": "ops-daily", "is_channel": True, "num_members": 5, "topic": {"value": "daily"}, "purpose": {"value": ""}},
            {"id": "C2", "name": "ops-vendors", "is_private": True, "is_ext_shared": True, "is_archived": True},
            {"id": "D1", "is_im": True, "user": "U2"},
            {"id": "G1", "name": "mpdm-maya--ravi--me-1", "is_mpim": True}]}

    def test_full_listing(self):
        out, slack = run(reading.list_user_channels, {"users.conversations": self.page("nx")}, types="public_channel,private_channel,im,mpim", limit=4)
        names = [(c["id"], c["name"], c["type"]) for c in out["channels"]]
        self.assertEqual(names, [("C1", "ops-daily", "public_channel"), ("C2", "ops-vendors", "private_channel"), ("D1", "Ravi Shah", "im"), ("G1", "maya, ravi, me", "mpim")])
        self.assertEqual(out["channels"][0]["topic"], "daily")
        self.assertNotIn("purpose", out["channels"][0])
        self.assertEqual((out["channels"][1]["slack_connect"], out["channels"][1]["is_archived"]), (True, True))
        self.assertEqual(out["next_cursor"], "nx")
        self.assertEqual(slack.calls[0][1], {"types": "public_channel,private_channel,im,mpim", "limit": 4})

    def test_shared_and_prefix_filters(self):
        out, _ = run(reading.list_user_channels, {"users.conversations": self.page()}, types="public_channel,private_channel", shared="slack_connect")
        self.assertEqual([c["id"] for c in out["channels"]], ["C2"])
        out, _ = run(reading.list_user_channels, {"users.conversations": self.page()}, shared="internal", name_prefix="OPS-")
        self.assertEqual([c["id"] for c in out["channels"]], ["C1"])

    def test_formats(self):
        out, _ = run(reading.list_user_channels, {"users.conversations": self.page()}, format="ids_only")
        self.assertEqual(out["channels"], ["C1", "C2", "D1", "G1"])
        out, _ = run(reading.list_user_channels, {"users.conversations": self.page()}, format="names_only")
        self.assertEqual(out["channels"][:2], ["ops-daily", "ops-vendors"])

    def test_keeps_paging_until_the_limit_is_met(self):
        pages = [self.page("p2"), {"ok": True, "response_metadata": {"next_cursor": ""}, "channels": [{"id": "C3", "name": "ops-late"}]}]
        out, slack = run(reading.list_user_channels, {"users.conversations": pages}, name_prefix="ops", limit=3, exclude_archived=True, team_id="T1")
        self.assertEqual([c["id"] for c in out["channels"]], ["C1", "C2", "C3"])
        listing = [c[1] for c in slack.calls if c[0] == "users.conversations"]
        self.assertEqual(listing[1]["cursor"], "p2")
        self.assertEqual((listing[0]["exclude_archived"], listing[0]["team_id"]), (True, "T1"))
        self.assertEqual(out["next_cursor"], "")

    def test_validation(self):
        for kw in ({"types": "channel"}, {"shared": "all"}, {"format": "csv"}, {"limit": 201}):
            with self.assertRaises(ValueError):
                run(reading.list_user_channels, {}, **kw)


class ReadFileTest(unittest.TestCase):
    def info(self, **over):
        return {"files.info": {"ok": True, "file": {"id": "F1", "name": "notes.txt", "mimetype": "text/plain", "size": 5, "url_private_download": "https://files.example/n", **over}}}

    def read(self, data, **over):
        with mock.patch.object(reading, "fetch_private", return_value=data) as fetch:
            out, slack = run(reading.read_file, self.info(**over), file_id="F1")
        return out, fetch, slack

    def test_text_is_wrapped_in_random_tags(self):
        out, fetch, _ = self.read(b"hello")
        fetch.assert_called_once_with("https://files.example/n", reading.MAX_FILE_BYTES)
        self.assertEqual((out["format"], out["name"], out["mimetype"]), ("text", "notes.txt", "text/plain"))
        tag = out["content"].split(">", 1)[0][1:]
        self.assertRegex(tag, r"^file_content_[0-9a-f]{8}$")
        self.assertEqual(out["content"], f"<{tag}>\nhello\n</{tag}>")
        second, _, _ = self.read(b"hello")
        self.assertNotEqual(second["content"], out["content"])

    def test_binary_is_base64(self):
        out, _, _ = self.read(b"\x89PNG\x00", mimetype="image/png", name="a.png")
        self.assertEqual((out["format"], out["content"]), ("base64", base64.b64encode(b"\x89PNG\x00").decode()))

    def test_undecodable_text_falls_back_to_base64(self):
        out, _, _ = self.read(b"\xff\xfe", filetype="text")
        self.assertEqual(out["format"], "base64")

    def test_canvas_uses_get_content(self):
        responses = {**self.info(mimetype=reading.CANVAS_MIMETYPE), "canvases.getContent": {"ok": True, "content": "# Plan\n"}}
        out, slack = run(reading.read_file, responses, file_id="F1")
        self.assertEqual((out["format"], out["content"]), ("markdown", "# Plan\n"))
        self.assertEqual(slack.calls[1][:2], ("canvases.getContent", {"canvas_id": "F1"}))

    def test_too_big_is_refused_before_download(self):
        with mock.patch.object(reading, "fetch_private") as fetch:
            with self.assertRaisesRegex(ValueError, "over the"):
                run(reading.read_file, self.info(size=reading.MAX_FILE_BYTES + 1), file_id="F1")
        fetch.assert_not_called()

    def test_no_url(self):
        with self.assertRaisesRegex(RuntimeError, "no readable content"):
            run(reading.read_file, self.info(url_private_download=None), file_id="F1")


class ContractTest(unittest.TestCase):
    def test_tools(self):
        self.assertEqual(set(reading.TOOLS), {"slack_read_channel", "slack_read_thread", "slack_get_reactions", "slack_list_channel_members",
                                              "slack_list_user_channels", "slack_read_file", "slack_resolve_entity", "slack_read_permalink"})
        self.assertEqual(reading.READ_ONLY, set(reading.TOOLS))
        for fn, desc, sch in reading.TOOLS.values():
            self.assertTrue(callable(fn) and desc)
            self.assertEqual(sch["type"], "object")
            for req in sch["required"]:
                self.assertIn(req, sch["properties"])


if __name__ == "__main__":
    unittest.main()
