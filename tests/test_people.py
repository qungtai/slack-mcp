import unittest
from unittest import mock

from slack_mcp.tools import people


class Calls:
    """Replacement for people.api that records calls and returns a canned response."""

    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def __call__(self, method, payload=None, get=False):
        self.calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
        return {"ok": True, **self.resp}


class UsersTest(unittest.TestCase):
    def test_info_is_compact_and_uses_get(self):
        fake = Calls({"user": {"id": "U1", "name": "ada", "real_name": "Ada", "profile": {"email": "ada@example.com", "title": ""}}})
        with mock.patch.object(people, "api", fake):
            out = people.slack_users("info", user="U1")
        self.assertEqual(out, {"id": "U1", "name": "ada", "real_name": "Ada", "email": "ada@example.com"})
        self.assertEqual(fake.calls, [("users.info", {"user": "U1"}, True)])

    def test_missing_args(self):
        with self.assertRaisesRegex(ValueError, "needs: user"):
            people.slack_users("info")
        with self.assertRaisesRegex(ValueError, "needs: email"):
            people.slack_users("lookup_by_email")

    def test_list_filters_deleted_and_bots(self):
        members = [{"id": "U1", "name": "a"}, {"id": "U2", "name": "b", "deleted": True},
                   {"id": "U3", "name": "c", "is_bot": True}, {"id": "USLACKBOT", "name": "slackbot"}]
        with mock.patch.object(people, "api", return_value={"members": members[:2], "response_metadata": {"next_cursor": "next"}}):
            self.assertEqual([u["id"] for u in people.slack_users("list")["users"]], ["U1"])
            out = people.slack_users("list", include_deleted=True, include_bots=True, limit=2)
        self.assertEqual((out["count"], len(out["users"]), out["next_cursor"]), (2, 2, "next"))

    def test_presence_omits_user_for_self(self):
        fake = Calls({"presence": "active", "online": True})
        with mock.patch.object(people, "api", fake):
            out = people.slack_users("presence")
        self.assertEqual(out, {"presence": "active", "online": True})
        self.assertEqual(fake.calls, [("users.getPresence", {}, True)])


class UsergroupsTest(unittest.TestCase):
    def test_create_joins_channels(self):
        fake = Calls({"usergroup": {"id": "S1", "name": "Ops", "handle": "ops", "date_delete": 0}})
        with mock.patch.object(people, "api", fake):
            out = people.slack_usergroups("create", name="Ops", handle="ops", channels=["C1", "C2"])
        self.assertEqual(fake.calls, [("usergroups.create", {"name": "Ops", "handle": "ops", "channels": "C1,C2"}, False)])
        self.assertEqual(out["usergroup"], {"id": "S1", "name": "Ops", "handle": "ops"})

    def test_users_update_requires_users(self):
        with self.assertRaisesRegex(ValueError, "needs: users"):
            people.slack_usergroups("users_update", usergroup="S1")

    def test_rejects_arg_for_wrong_action(self):
        with self.assertRaisesRegex(ValueError, "does not take: users"):
            people.slack_usergroups("enable", usergroup="S1", users=["U1"])

    def test_list_is_get(self):
        fake = Calls({"usergroups": [{"id": "S1", "name": "Ops", "user_count": 3, "date_delete": 5}]})
        with mock.patch.object(people, "api", fake):
            out = people.slack_usergroups("list", include_disabled=True)
        self.assertEqual(fake.calls[0], ("usergroups.list", {"include_disabled": True}, True))
        self.assertTrue(out["usergroups"][0]["disabled"])


class TeamTest(unittest.TestCase):
    def test_emoji_filter_and_total(self):
        fake = Calls({"emoji": {"party": "u1", "partyhard": "u2", "cat": "alias:party"}})
        with mock.patch.object(people, "api", fake):
            out = people.slack_team("emoji", query="PARTY", limit=1)
        self.assertEqual((out["total"], out["matched"], len(out["emoji"])), (3, 2, 1))

    def test_info_compact(self):
        fake = Calls({"team": {"id": "T1", "name": "Northwind", "domain": "northwind", "icon": {"x": 1}}})
        with mock.patch.object(people, "api", fake):
            self.assertEqual(people.slack_team("info"), {"id": "T1", "name": "Northwind", "domain": "northwind"})


class ReadUserProfileTest(unittest.TestCase):
    USER = {"id": "U2", "name": "ada", "real_name": "Ada Ng", "tz": "Asia/Bangkok", "tz_label": "Indochina Time", "is_admin": True, "locale": "vi-VN",
            "updated": 1795000000, "team_id": "T1",
            "profile": {"title": "Analyst", "email": "ada@example.com", "phone": "555", "pronouns": "she/her", "status_text": "away", "status_expiration": 1795003600}}

    def test_defaults_to_the_authenticated_user(self):
        calls = []

        def fake(method, payload=None, get=False):
            calls.append((method, {k: v for k, v in (payload or {}).items() if v is not None}, get))
            return {"ok": True, "user_id": "U2"} if method == "auth.test" else {"ok": True, "user": self.USER}

        with mock.patch.object(people, "api", fake):
            out = people.slack_read_user_profile(detailed=True)
        self.assertEqual(calls, [("auth.test", {}, True), ("users.info", {"user": "U2"}, True)])
        self.assertEqual((out["id"], out["title"], out["phone"], out["pronouns"], out["tz_label"]), ("U2", "Analyst", "555", "she/her", "Indochina Time"))
        self.assertEqual(out["status_expires"], "2026-11-18 12:06:40 UTC")
        self.assertNotIn("is_restricted", out)

    def test_concise_keeps_the_essentials_and_locale_is_opt_in(self):
        fake = Calls({"user": self.USER})
        with mock.patch.object(people, "api", fake):
            out = people.slack_read_user_profile(user_id="U2", response_format="concise", include_locale=True)
        self.assertEqual(fake.calls, [("users.info", {"user": "U2", "include_locale": True}, True)])
        self.assertNotIn("phone", out)
        self.assertEqual(out["email"], "ada@example.com")

    def test_the_profile_is_compact_by_default(self):
        fake = Calls({"user": self.USER})
        with mock.patch.object(people, "api", fake):
            out = people.slack_read_user_profile(user_id="U2")
        self.assertNotIn("phone", out)
        self.assertEqual(out["email"], "ada@example.com")


class RegistryTest(unittest.TestCase):
    def test_flags(self):
        self.assertTrue(people.READ_ONLY <= set(people.TOOLS))
        self.assertTrue(people.DESTRUCTIVE <= set(people.TOOLS))
        self.assertFalse(people.READ_ONLY & people.DESTRUCTIVE)
        for _, (_fn, desc, sch) in people.TOOLS.items():
            self.assertTrue(desc)
            self.assertEqual(sch["type"], "object")


if __name__ == "__main__":
    unittest.main()
