"""Offline tests for tools/search.py: request building and result shaping, with the Web API mocked."""
import unittest
from unittest import mock

from slack_mcp.tools import search


class Calls:
    """Replacement for search.api that records calls and returns a canned response."""

    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def __call__(self, method, payload=None, get=False):
        self.calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return {"ok": True, **self.resp}


MESSAGE = {"author_name": "Ada Ng", "author_user_id": "U2", "channel_id": "C1", "channel_name": "launch", "message_ts": "1795000000.000100",
           "content": "chart is live", "permalink": "https://x.slack.com/archives/C1/p1", "reply_count": 2, "is_author_bot": False,
           "context_messages": {"before": [{"author_name": "Bo", "ts": "1794999999.000100", "text": "x" * 600}], "after": []}}
FILE = {"file_id": "F1", "title": "plan.pdf", "file_type": "pdf", "author_name": "Ada Ng", "uploader_user_id": "U2", "date_created": 1795000000,
        "size": 99, "permalink": "https://x.slack.com/files/F1", "content": "page one"}


def results(**sections):
    return {"results": {"messages": [], "files": [], "channels": [], "users": [], **sections}, "response_metadata": {"next_cursor": ""}}


class ContentSearchTest(unittest.TestCase):
    def run_search(self, fn, resp=None, **args):
        fake = Calls(resp or results(messages=[MESSAGE]))
        with mock.patch.object(search, "api", fake):
            out = fn(**args)
        return out, fake.calls

    def test_public_search_is_pinned_to_public_channels(self):
        out, calls = self.run_search(search.slack_search_public, keywords=["chart", '"launch plan"'], filters="in:<#C1> after:2026-01-01",
                                     natural_language_query="when did the chart go live?", limit=5, detailed=True)
        self.assertEqual(calls, [("assistant.search.context", {
            "query": "when did the chart go live?", "term_clauses": ["chart", '"launch plan"'], "modifiers": "in:<#C1> after:2026-01-01", "limit": 5,
            "content_types": "messages", "channel_types": "public_channel", "include_context_messages": True}, False)])
        self.assertEqual(out["messages"][0]["channel"], "launch")

    def test_public_search_takes_no_channel_types(self):
        with self.assertRaises(TypeError):
            search.slack_search_public(keywords=["x"], channel_types="im")

    def test_public_and_private_defaults_to_every_type_and_validates(self):
        _out, calls = self.run_search(search.slack_search_public_and_private, keywords=["chart"])
        self.assertEqual(calls[0][1]["channel_types"], "public_channel,private_channel,mpim,im")
        _out, calls = self.run_search(search.slack_search_public_and_private, keywords=["chart"], channel_types="im, mpim")
        self.assertEqual(calls[0][1]["channel_types"], "im,mpim")
        with self.assertRaisesRegex(ValueError, "channel_types"):
            search.slack_search_public_and_private(keywords=["chart"], channel_types="public_channel,secret")

    def test_needs_something_to_search_for(self):
        with self.assertRaisesRegex(ValueError, "keywords, filters or natural_language_query"):
            search.slack_search_public()
        with self.assertRaisesRegex(ValueError, "max 5"):
            search.slack_search_public(keywords=list("abcdef"))
        with self.assertRaisesRegex(ValueError, "limit"):
            search.slack_search_public(keywords=["a"], limit=50)

    def test_filter_only_search_sends_just_the_modifiers(self):
        _out, calls = self.run_search(search.slack_search_public, filters="from:<@U2>")
        self.assertEqual((calls[0][1]["query"], calls[0][1]["modifiers"]), ("", "from:<@U2>"))
        self.assertNotIn("term_clauses", calls[0][1])

    def test_timestamps_become_integers_and_flags_pass_through(self):
        _out, calls = self.run_search(search.slack_search_public, keywords=["a"], after="1790000000", before="1795000000.5", include_bots=True,
                                      sort="timestamp", sort_dir="asc", cursor="abc", context_channel_id="C9")
        sent = calls[0][1]
        self.assertEqual((sent["after"], sent["before"], sent["include_bots"], sent["sort"], sent["sort_dir"], sent["cursor"], sent["context_channel_id"]),
                         (1790000000, 1795000000, True, "timestamp", "asc", "abc", "C9"))
        with self.assertRaisesRegex(ValueError, "unix timestamp"):
            search.slack_search_public(keywords=["a"], after="yesterday")

    def test_detailed_messages_carry_context_and_concise_do_not(self):
        out, calls = self.run_search(search.slack_search_public, keywords=["chart"], max_context_length=20, detailed=True)
        hit = out["messages"][0]
        self.assertEqual((hit["user_id"], hit["replies"], hit["time"]), ("U2", 2, "2026-11-18 11:06:40 UTC"))
        self.assertEqual(hit["context"]["before"][0]["text"], "x" * 20 + "...")
        self.assertNotIn("after", hit["context"])
        out, calls = self.run_search(search.slack_search_public, keywords=["chart"], response_format="concise")
        self.assertNotIn("include_context_messages", calls[0][1])
        self.assertEqual(set(out["messages"][0]), {"channel", "channel_id", "user", "ts", "time", "text", "permalink"})

    def test_searches_are_compact_by_default(self):
        out, calls = self.run_search(search.slack_search_public, keywords=["chart"])
        self.assertNotIn("include_context_messages", calls[0][1])
        self.assertEqual(set(out["messages"][0]), {"channel", "channel_id", "user", "ts", "time", "text", "permalink"})

    def test_files_and_paging(self):
        resp = {**results(files=[FILE]), "response_metadata": {"next_cursor": "NEXT"}, "page_limit_reached": True}
        out, calls = self.run_search(search.slack_search_public, resp, keywords=["plan"], content_types="messages,files", detailed=True)
        self.assertEqual(calls[0][1]["content_types"], "messages,files")
        self.assertEqual(out["files"], [{"file_id": "F1", "title": "plan.pdf", "type": "pdf", "user": "Ada Ng", "created": "2026-11-18 11:06:40 UTC",
                                         "permalink": "https://x.slack.com/files/F1", "user_id": "U2", "size": 99, "snippet": "page one"}])
        self.assertEqual((out["next_cursor"], out["page_limit_reached"]), ("NEXT", True))
        with self.assertRaisesRegex(ValueError, "content_types"):
            search.slack_search_public(keywords=["a"], content_types="canvases")

    def test_only_my_channels_keeps_member_channels(self):
        other = {**MESSAGE, "channel_id": "C2", "channel_name": "elsewhere"}
        with mock.patch.object(search, "api", Calls(results(messages=[MESSAGE, other]))), \
                mock.patch.object(search, "paginate", return_value=[{"id": "C1"}]) as pag:
            out = search.slack_search_public(keywords=["chart"], only_my_channels=True)
        self.assertEqual([m["channel_id"] for m in out["messages"]], ["C1"])
        self.assertEqual(out["hidden"], 1)
        self.assertEqual(pag.call_args.args[:2], ("users.conversations", "channels"))
        self.assertEqual(pag.call_args.args[2]["types"], "public_channel")


class ReadScopeTest(unittest.TestCase):
    """SLACK_MCP_READ_CHANNELS also limits what a search may show."""

    def setUp(self):
        patcher = mock.patch.dict("os.environ", {"SLACK_MCP_READ_CHANNELS": "C1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_hits_from_unlisted_channels_and_dms_are_hidden(self):
        dm = {**MESSAGE, "channel_id": "D5"}
        other = {**MESSAGE, "channel_id": "C2"}
        with mock.patch.object(search, "api", Calls(results(messages=[MESSAGE, other, dm]))):
            out = search.slack_search_public_and_private(keywords=["chart"])
        self.assertEqual([m["channel_id"] for m in out["messages"]], ["C1"])
        self.assertEqual(out["hidden"], 2)

    def test_dms_pass_when_allowed(self):
        dm = {**MESSAGE, "channel_id": "D5"}
        with mock.patch.dict("os.environ", {"SLACK_MCP_ALLOW_DMS": "true"}), mock.patch.object(search, "api", Calls(results(messages=[dm]))):
            out = search.slack_search_public_and_private(keywords=["chart"])
        self.assertEqual(len(out["messages"]), 1)

    def test_file_search_is_refused_because_hits_have_no_channel(self):
        with mock.patch.object(search, "api") as api:
            with self.assertRaisesRegex(PermissionError, "SLACK_MCP_READ_CHANNELS"):
                search.slack_search_public(keywords=["plan"], content_types="files")
            with self.assertRaisesRegex(PermissionError, "SLACK_MCP_READ_CHANNELS"):
                search.slack_search_messages("plan", scope="all")
        api.assert_not_called()

    def test_channel_hits_are_checked_by_the_id_in_their_link(self):
        listed = {"name": "launch", "permalink": "https://x.slack.com/archives/C1", "channel_type": "public_channel"}
        unlisted = {"name": "hr", "permalink": "https://x.slack.com/archives/C2", "channel_type": "public_channel"}
        with mock.patch.object(search, "api", Calls(results(channels=[listed, unlisted]))):
            out = search.slack_search_channels(keywords=["a"])
        self.assertEqual([c["name"] for c in out["channels"]], ["launch"])
        self.assertEqual(out["hidden"], 1)


class ChannelAndUserSearchTest(unittest.TestCase):
    def test_channel_search_builds_the_request_and_reads_the_id_from_the_link(self):
        channel = {"name": "launch", "topic": "go live", "purpose": "", "is_archived": False, "channel_type": "public_channel",
                   "permalink": "https://x.slack.com/archives/C0ATE6FMHS7", "creator_name": "Ada Ng", "date_created": 1795000000}
        fake = Calls(results(channels=[channel]))
        with mock.patch.object(search, "api", fake):
            out = search.slack_search_channels(keywords=["launch"], natural_language_query="where is the launch?", include_archived=True, detailed=True)
        self.assertEqual(fake.calls[0][1], {"query": "where is the launch?", "term_clauses": ["launch"], "limit": 20, "content_types": "channels",
                                            "channel_types": "public_channel", "include_archived_channels": True})
        self.assertEqual(out["channels"][0], {"id": "C0ATE6FMHS7", "name": "launch", "topic": "go live", "type": "public_channel",
                                              "created": "2026-11-18 11:06:40 UTC", "creator": "Ada Ng", "permalink": channel["permalink"]})

    def test_channel_types_only_allow_public_and_private(self):
        with self.assertRaisesRegex(ValueError, "channel_types"):
            search.slack_search_channels(keywords=["a"], channel_types="im")

    def test_user_search_shapes_people(self):
        person = {"user_id": "U2", "full_name": "Ada Ng", "title": "Analyst", "timezone": "Asia/Bangkok", "email": "ada@example.com",
                  "permalink": "https://x.slack.com/team/U2", "profile_pic_permalink": "https://x/y.jpg"}
        fake = Calls(results(users=[person]))
        with mock.patch.object(search, "api", fake):
            out = search.slack_search_users(keywords=["ada", "-intern"], detailed=True)
            concise = search.slack_search_users(keywords=["ada"], response_format="concise")
        self.assertEqual(fake.calls[0][1]["content_types"], "users")
        self.assertEqual(fake.calls[0][1]["term_clauses"], ["ada", "-intern"])
        self.assertEqual(out["users"], [{"id": "U2", "name": "Ada Ng", "title": "Analyst", "email": "ada@example.com", "timezone": "Asia/Bangkok",
                                         "permalink": "https://x.slack.com/team/U2"}])
        self.assertEqual(set(concise["users"][0]), {"id", "name", "title", "email"})


class EmojiSearchTest(unittest.TestCase):
    EMOJI = {"partyblob": "https://e/1.png", "shipit": "alias:squirrel", "squirrel": "https://e/2.png", "tada_custom": "https://e/3.png"}

    def test_matches_any_comma_separated_term_case_insensitively(self):
        fake = Calls({"emoji": self.EMOJI})
        with mock.patch.object(search, "api", fake):
            out = search.slack_search_emojis("PARTY, ship")
        self.assertEqual(fake.calls, [("emoji.list", {}, True)])
        self.assertEqual(out, {"matched": 2, "emoji": [{"name": "partyblob", "url": "https://e/1.png"}, {"name": "shipit", "alias_for": "squirrel"}]})

    def test_caps_results_and_reports_the_full_count(self):
        many = {f"blob{i}": f"https://e/{i}.png" for i in range(250)}
        with mock.patch.object(search, "api", Calls({"emoji": many})):
            out = search.slack_search_emojis("blob")
        self.assertEqual((out["matched"], len(out["emoji"])), (250, search.MAX_EMOJI))

    def test_query_is_required(self):
        with self.assertRaisesRegex(ValueError, "needs: query"):
            search.slack_search_emojis(" , ")


class ClassicSearchTest(unittest.TestCase):
    def test_messages_compact(self):
        resp = {"messages": {"paging": {"total": 1, "page": 1, "pages": 1}, "matches": [
            {"channel": {"id": "C1", "name": "launch"}, "user": "U1", "ts": "1.2", "text": "chart", "permalink": "http://p", "extra": 1}]}}
        fake = Calls(resp)
        with mock.patch.object(search, "api", fake):
            out = search.slack_search_messages("in:#launch chart", sort="timestamp", count=5)
        self.assertEqual(fake.calls, [("search.messages", {"query": "in:#launch chart", "sort": "timestamp", "count": 5, "highlight": False}, True)])
        self.assertEqual(out["messages"]["matches"][0],
                         {"channel": "launch", "channel_id": "C1", "user": "U1", "ts": "1.2", "text": "chart", "permalink": "http://p"})

    def test_scope_all_returns_both(self):
        resp = {"messages": {"matches": []}, "files": {"paging": {"total": 1}, "matches": [{"id": "F1", "name": "n", "junk": 1}]}}
        with mock.patch.object(search, "api", Calls(resp)):
            out = search.slack_search_messages("x", scope="all")
        self.assertEqual(out["files"]["matches"], [{"id": "F1", "name": "n"}])
        self.assertIn("messages", out)


class RegistryTest(unittest.TestCase):
    HOSTED = {"slack_search_public", "slack_search_public_and_private", "slack_search_channels", "slack_search_users", "slack_search_emojis"}

    def test_contract(self):
        self.assertEqual(set(search.TOOLS), self.HOSTED | {"slack_search_messages"})
        self.assertEqual(search.TOOLSET, "search")
        self.assertEqual(search.READ_ONLY, set(search.TOOLS))
        self.assertFalse(search.DESTRUCTIVE)
        for _name, (fn, desc, sch) in search.TOOLS.items():
            self.assertTrue(callable(fn) and desc)
            self.assertEqual(sch["type"], "object")

    def test_argument_names_match_the_hosted_tools(self):
        public = search.TOOLS["slack_search_public"][2]["properties"]
        for name in ("content_types", "context_channel_id", "cursor", "limit", "after", "before", "include_bots", "sort", "sort_dir", "response_format",
                     "include_context", "max_context_length", "only_my_channels", "keywords", "filters", "natural_language_query"):
            self.assertIn(name, public)
        self.assertIn("channel_types", search.TOOLS["slack_search_public_and_private"][2]["properties"])
        self.assertNotIn("channel_types", public)
        self.assertEqual(search.TOOLS["slack_search_emojis"][2]["required"], ["query"])


if __name__ == "__main__":
    unittest.main()
