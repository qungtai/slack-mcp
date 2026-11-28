import time
import unittest
from unittest import mock

from slack_mcp.tools import personal


def fake_api(responses=None):
    calls = []

    def api(method, payload=None, get=False):
        calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return (responses or {}).get(method, {"ok": True, "profile": {}})

    return api, calls


class RemindersTest(unittest.TestCase):
    def run_tool(self, responses=None, **kw):
        api, calls = fake_api(responses)
        with mock.patch.object(personal, "api", api):
            return personal.reminders(**kw), calls

    def test_add_sends_payload(self):
        out, calls = self.run_tool({"reminders.add": {"ok": True, "reminder": {"id": "Rm1"}}},
                                   action="add", text="x", time="in 5 minutes")
        self.assertEqual(out, {"id": "Rm1"})
        self.assertEqual(calls, [("reminders.add", {"text": "x", "time": "in 5 minutes"}, False)])

    def test_add_requires_text_and_time(self):
        with self.assertRaises(ValueError):
            self.run_tool(action="add", text="x")

    def test_recurrence_needs_unix_time(self):
        with self.assertRaises(ValueError):
            self.run_tool(action="add", text="x", time="tomorrow", recurrence={"frequency": "daily"})

    def test_delete_uses_get(self):
        out, calls = self.run_tool(action="delete", reminder="Rm1")
        self.assertEqual(out, {"reminder": "Rm1", "deleted": True})
        self.assertEqual(calls, [("reminders.delete", {"reminder": "Rm1"}, True)])

    def test_complete_requires_id(self):
        with self.assertRaises(ValueError):
            self.run_tool(action="complete")


class StatusTest(unittest.TestCase):
    def run_tool(self, responses=None, **kw):
        api, calls = fake_api(responses)
        with mock.patch.object(personal, "api", api):
            return personal.status(**kw), calls

    def test_set_status_normalises_emoji_and_minutes(self):
        now = time.time()
        out, calls = self.run_tool(action="set_status", text="Lunch", emoji="taco", expires_in_minutes=30)
        self.assertEqual(out["status_emoji"], ":taco:")
        self.assertAlmostEqual(out["status_expiration"], now + 1800, delta=5)
        self.assertEqual(calls[-1][0], "users.profile.set")

    def test_set_status_iso_expiration(self):
        future = int(time.time()) + 7200
        iso = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(future))
        out, _ = self.run_tool(action="set_status", text="x", expiration=iso)
        self.assertEqual(out["status_expiration"], future)

    def test_set_status_rejects_past_and_double_expiry(self):
        with self.assertRaises(ValueError):
            self.run_tool(action="set_status", text="x", expiration=1000)
        with self.assertRaises(ValueError):
            self.run_tool(action="set_status", text="x", expiration=time.time() + 100, expires_in_minutes=5)
        with self.assertRaises(ValueError):
            self.run_tool(action="set_status")

    def test_clear_status(self):
        _, calls = self.run_tool(action="clear_status")
        self.assertEqual(calls[0][1], {"profile": {"status_text": "", "status_emoji": "", "status_expiration": 0}})

    def test_presence_validation(self):
        with self.assertRaises(ValueError):
            self.run_tool(action="set_presence", presence="busy")
        _, calls = self.run_tool(action="set_presence", presence="away")
        self.assertEqual(calls, [("users.setPresence", {"presence": "away"}, False)])

    def test_snooze_needs_minutes(self):
        with self.assertRaises(ValueError):
            self.run_tool(action="dnd_snooze")
        _, calls = self.run_tool(action="dnd_snooze", minutes=1)
        self.assertEqual(calls, [("dnd.setSnooze", {"num_minutes": 1}, True)])

    def test_get_combines_three_calls(self):
        out, calls = self.run_tool({"users.profile.get": {"ok": True, "profile": {"status_text": "a", "status_emoji": ":b:", "status_expiration": 5}},
                                    "users.getPresence": {"ok": True, "presence": "active"},
                                    "dnd.info": {"ok": True, "dnd_enabled": False}}, action="get")
        self.assertEqual(out["status_text"], "a")
        self.assertEqual(out["presence"], {"presence": "active"})
        self.assertEqual(out["dnd"], {"dnd_enabled": False})
        self.assertEqual(len(calls), 3)


class SavedProfileTest(unittest.TestCase):
    def test_saved_requires_target(self):
        api, _ = fake_api()
        with mock.patch.object(personal, "api", api):
            with self.assertRaises(ValueError):
                personal.saved(action="add")
            with self.assertRaises(ValueError):
                personal.saved(action="add", timestamp="1.2")

    def test_saved_add_payload(self):
        api, calls = fake_api()
        with mock.patch.object(personal, "api", api):
            personal.saved(action="add", channel="C1", timestamp="1.2")
        self.assertEqual(calls, [("stars.add", {"channel": "C1", "timestamp": "1.2"}, False)])

    def test_profile_set_rejects_unknown_and_empty(self):
        api, calls = fake_api({"users.profile.set": {"ok": True, "profile": {}}})
        with mock.patch.object(personal, "api", api):
            with self.assertRaises(ValueError):
                personal.profile(action="set", status_text="x")
            with self.assertRaises(ValueError):
                personal.profile(action="set")
            personal.profile(action="set", title="CTO", custom_fields={"Xf1": {"value": "v"}})
        self.assertEqual(calls[0][1], {"profile": {"title": "CTO", "fields": {"Xf1": {"value": "v"}}}})


class SavedListTest(unittest.TestCase):
    def test_list_sends_limit_and_cursor_and_returns_next_cursor(self):
        api, calls = fake_api({"stars.list": {"ok": True, "items": [1], "response_metadata": {"next_cursor": "n"}}})
        with mock.patch.object(personal, "api", api):
            out = personal.saved("list", limit=1, cursor="c")
        self.assertEqual(out, {"items": [1], "next_cursor": "n"})
        self.assertEqual(calls, [("stars.list", {"limit": 1, "cursor": "c"}, True)])


class PresenceAndReadTest(unittest.TestCase):
    def test_get_presence(self):
        api, calls = fake_api({"users.getPresence": {"ok": True, "presence": "away"}})
        with mock.patch.object(personal, "api", api):
            self.assertEqual(personal.get_presence("U1"), {"user": "U1", "presence": "away"})
        self.assertEqual(calls, [("users.getPresence", {"user": "U1"}, True)])

    def test_mark_read(self):
        api, calls = fake_api()
        with mock.patch.object(personal, "api", api):
            self.assertEqual(personal.mark_read("D1", "1.2"), {"channel": "D1", "read_up_to": "1.2"})
        self.assertEqual(calls, [("conversations.mark", {"channel": "D1", "ts": "1.2"}, False)])


class ContractTest(unittest.TestCase):
    def test_tools_and_flags(self):
        self.assertEqual(set(personal.TOOLS), {"slack_reminders", "slack_status", "slack_saved", "slack_profile", "slack_get_presence", "slack_mark_read", "slack_dnd_team_info", "slack_third_party_call"})
        self.assertEqual(personal.READ_ONLY, {"slack_get_presence", "slack_dnd_team_info"})
        self.assertLessEqual(personal.DESTRUCTIVE | personal.READ_ONLY, set(personal.TOOLS))
        self.assertFalse(personal.DESTRUCTIVE & personal.READ_ONLY)
        for fn, desc, sch in personal.TOOLS.values():
            self.assertTrue(callable(fn) and desc)
            self.assertEqual(sch["type"], "object")


if __name__ == "__main__":
    unittest.main()
