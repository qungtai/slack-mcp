import unittest
from unittest import mock

from slack_mcp.tools import channels


def fake_api(responses=None):
    calls = []

    def api(method, payload=None, get=False):
        calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return (responses or {}).get(method, {"ok": True})

    return api, calls


class ChannelsTest(unittest.TestCase):
    def call(self, fn, responses=None, **kw):
        api, calls = fake_api(responses)
        with mock.patch.object(channels, "api", api):
            return getattr(channels, fn)(**kw), calls

    def test_pins_list_uses_get(self):
        out, calls = self.call("pins", {"pins.list": {"ok": True, "items": [1]}}, action="list", channel="C1")
        self.assertEqual(out, [1])
        self.assertEqual(calls, [("pins.list", {"channel": "C1"}, True)])

    def test_pins_add_requires_timestamp(self):
        with self.assertRaises(ValueError):
            self.call("pins", action="add", channel="C1")
        out, calls = self.call("pins", action="remove", channel="C1", timestamp="1.2")
        self.assertEqual(out["unpinned"], True)
        self.assertEqual(calls[0][0], "pins.remove")

    def test_bookmark_add_forces_link_type(self):
        _, calls = self.call("bookmarks", {"bookmarks.add": {"ok": True, "bookmark": {}}},
                             action="add", channel_id="C1", title="t", link="https://x", emoji=":a:")
        self.assertEqual(calls[0][1], {"channel_id": "C1", "title": "t", "type": "link", "link": "https://x", "emoji": ":a:"})
        with self.assertRaises(ValueError):
            self.call("bookmarks", action="add", channel_id="C1", title="t")
        with self.assertRaises(ValueError):
            self.call("bookmarks", action="edit", channel_id="C1", title="t")

    def test_conversation_invite_joins_list(self):
        _, calls = self.call("conversation", {"conversations.invite": {"ok": True, "channel": {}}},
                             action="invite", channel="C1", users=["U1", "U2"])
        self.assertEqual(calls[0][1], {"channel": "C1", "users": "U1,U2"})

    def test_conversation_validation(self):
        for kw in ({"action": "create"}, {"action": "rename", "channel": "C1"}, {"action": "kick", "channel": "C1"},
                   {"action": "set_topic", "channel": "C1"}, {"action": "open"}, {"action": "info"}):
            with self.assertRaises(ValueError, msg=kw):
                self.call("conversation", **kw)

    def test_set_topic_allows_empty_string(self):
        _, calls = self.call("conversation", {"conversations.setTopic": {"ok": True, "channel": {}}},
                             action="set_topic", channel="C1", topic="")
        self.assertEqual(calls[0][1], {"channel": "C1", "topic": ""})

    def test_open_dm(self):
        _, calls = self.call("conversation", action="open", users=["U1"], return_im=True)
        self.assertEqual(calls[0][1], {"users": "U1", "return_im": True, "prevent_creation": False})

    def test_members_paginates(self):
        pages = [{"members": ["U1"], "response_metadata": {"next_cursor": "n"}}, {"members": ["U2"], "response_metadata": {"next_cursor": ""}}]
        it = iter(pages)
        with mock.patch("slack_mcp.webapi.api", lambda *a, **k: next(it)):
            out = channels.conversation(action="members", channel="C1")
        self.assertEqual(out["members"], ["U1", "U2"])

    def test_archive_calls_method(self):
        out, calls = self.call("conversation", action="archive", channel="C1")
        self.assertEqual(calls, [("conversations.archive", {"channel": "C1"}, False)])
        self.assertEqual(out["done"], "archive")

    def test_history_never_marks_read_and_uses_get(self):
        out, calls = self.call("history", {"conversations.history": {"ok": True, "messages": [{"blocks": [], "text": "hi"}], "has_more": True,
                                                                     "response_metadata": {"next_cursor": "c"}}},
                               action="history", channel="C1", oldest="1.0", limit=5)
        self.assertEqual(out, {"messages": [{"text": "hi"}], "has_more": True, "next_cursor": "c"})
        self.assertEqual(calls, [("conversations.history", {"channel": "C1", "oldest": "1.0", "limit": 5}, True)])

    def test_history_detailed_returns_the_raw_messages(self):
        out, _ = self.call("history", {"conversations.history": {"ok": True, "messages": [{"blocks": [], "text": "hi"}]}},
                           action="history", channel="C1", detailed=True)
        self.assertEqual(out["messages"], [{"blocks": [], "text": "hi"}])

    def test_replies_requires_ts(self):
        with self.assertRaises(ValueError):
            self.call("history", action="replies", channel="C1")
        _, calls = self.call("history", {"conversations.replies": {"ok": True, "messages": []}},
                             action="replies", channel="C1", ts="1.2")
        self.assertEqual(calls[0][0], "conversations.replies")
        self.assertEqual(calls[0][1]["ts"], "1.2")

    def test_reactions_list(self):
        out, calls = self.call("reactions_list", {"reactions.list": {"ok": True, "items": [1]}}, limit=2)
        self.assertEqual(out, {"items": [1], "next_cursor": ""})
        self.assertEqual(calls, [("reactions.list", {"limit": 2}, True)])

    def test_reactions_list_passes_limit_cursor_and_full(self):
        _, calls = self.call("reactions_list", {"reactions.list": {"ok": True, "items": []}}, user="U1", limit=1, cursor="c", full=True)
        self.assertEqual(calls, [("reactions.list", {"user": "U1", "limit": 1, "cursor": "c", "full": True}, True)])

    def test_add_reaction_strips_colons_and_ignores_duplicates(self):
        out, calls = self.call("add_reaction", channel_id="C1", message_ts="1.2", emoji=":eyes:")
        self.assertEqual(out, {"channel": "C1", "ts": "1.2", "added": "eyes"})
        self.assertEqual(calls, [("reactions.add", {"channel": "C1", "timestamp": "1.2", "name": "eyes"}, False)])
        with mock.patch.object(channels, "api", side_effect=RuntimeError("slack reactions.add failed: already_reacted")):
            self.assertEqual(channels.add_reaction("C1", "1.2", "eyes")["added"], "eyes")

    def test_add_reaction_surfaces_other_errors(self):
        with mock.patch.object(channels, "api", side_effect=RuntimeError("slack reactions.add failed: invalid_name")):
            with self.assertRaisesRegex(RuntimeError, "invalid_name"):
                channels.add_reaction("C1", "1.2", "nope")

    def test_remove_reaction(self):
        out, calls = self.call("remove_reaction", channel_id="C1", message_ts="1.2", emoji="eyes")
        self.assertEqual(out["removed"], "eyes")
        self.assertEqual(calls[0][:2], ("reactions.remove", {"channel": "C1", "timestamp": "1.2", "name": "eyes"}))

    def test_dm_channel_pages_until_found(self):
        pages = iter([{"channels": [{"id": "D1", "user": "U1"}], "response_metadata": {"next_cursor": "n"}},
                      {"channels": [{"id": "D2", "user": "U2"}], "response_metadata": {"next_cursor": ""}}])
        with mock.patch.object(channels, "api", side_effect=lambda *a, **k: next(pages)) as api:
            self.assertEqual(channels.dm_channel("U2"), "D2")
        self.assertEqual(api.call_args_list[1].args[1]["cursor"], "n")

    def test_dm_channel_missing(self):
        resp = {"channels": [{"id": "D1", "user": "U1"}], "response_metadata": {"next_cursor": ""}}
        with mock.patch.object(channels, "api", return_value=resp):
            with self.assertRaisesRegex(ValueError, "no open DM with U9"):
                channels.dm_channel("U9")

    def test_create_dm_and_group_dm(self):
        out, calls = self.call("create_conversation", {"conversations.open": {"ok": True, "channel": {"id": "D1"}}}, user_ids=["U1"])
        self.assertEqual(out, {"channel_id": "D1", "kind": "dm"})
        self.assertEqual(calls[0][:2], ("conversations.open", {"users": "U1", "return_im": True}))
        out, _ = self.call("create_conversation", {"conversations.open": {"ok": True, "channel": {"id": "G1"}}}, user_ids=["U1", "U2"])
        self.assertEqual(out["kind"], "group_dm")

    def test_create_dm_user_count(self):
        for ids in ([], ["U%d" % i for i in range(9)]):
            with self.assertRaisesRegex(ValueError, "1 user"):
                self.call("create_conversation", user_ids=ids)

    def test_create_channel_cleans_name_and_invites_in_batches(self):
        users = ["U%d" % i for i in range(150)]
        out, calls = self.call("create_conversation", {"conversations.create": {"ok": True, "channel": {"id": "C9"}}},
                               channel_name="  Project X: Q1 plan!  ", is_private=True, user_ids=users)
        self.assertEqual(calls[0][:2], ("conversations.create", {"name": "project-x-q1-plan", "is_private": True}))
        self.assertEqual([len(c[1]["users"].split(",")) for c in calls[1:]], [100, 50])
        self.assertEqual(out, {"channel_id": "C9", "name": "project-x-q1-plan", "kind": "private_channel", "invited": 150})

    def test_create_channel_name_limits(self):
        out, calls = self.call("create_conversation", {"conversations.create": {"ok": True, "channel": {"id": "C9"}}}, channel_name="a" * 90)
        self.assertEqual(len(calls[0][1]["name"]), 80)
        with self.assertRaisesRegex(ValueError, "no usable characters"):
            self.call("create_conversation", channel_name="!!!")

    def test_invite_failure_names_the_created_channel(self):
        def api(method, payload=None, get=False):
            if method == "conversations.invite":
                raise RuntimeError("slack conversations.invite failed: user_not_found")
            return {"channel": {"id": "C9"}}
        with mock.patch.object(channels, "api", api):
            with self.assertRaisesRegex(RuntimeError, "C9 .* was created but inviting users failed: .*user_not_found"):
                channels.create_conversation(channel_name="x", user_ids=["U1"])

    def test_contract(self):
        self.assertEqual(set(channels.TOOLS), {"slack_pins", "slack_bookmarks", "slack_conversation", "slack_history", "slack_reactions_list",
                                               "slack_add_reaction", "slack_remove_reaction", "slack_create_conversation", "slack_list_conversations"})
        self.assertEqual(channels.READ_ONLY, {"slack_history", "slack_reactions_list", "slack_list_conversations"})
        self.assertIn("slack_remove_reaction", channels.DESTRUCTIVE)
        self.assertFalse(channels.DESTRUCTIVE & channels.READ_ONLY)
        for fn, desc, sch in channels.TOOLS.values():
            self.assertTrue(callable(fn) and desc)
            self.assertEqual(sch["type"], "object")


if __name__ == "__main__":
    unittest.main()
