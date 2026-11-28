"""Live checks for tools/people.py against the connected workspace. Read-only; --admin adds a usergroup create/update/disable round trip.
The identity under test is whoever the token belongs to (auth.test), so nothing here is tied to one workspace.
Usage: python tests/e2e_people.py [--admin] [--transient]   (--transient is accepted for the E2E runner; this module leaves nothing behind)"""
import sys

from slack_mcp.tools import people
from slack_mcp.webapi import api


class Skip(Exception):
    pass


class Runner:
    def __init__(self):
        self.failed = 0

    def check(self, name, fn):
        try:
            fn()
        except Skip as e:
            print(f"SKIP {name}: {e}")
        except RuntimeError as e:
            if "missing_scope" in str(e):
                print(f"SKIP {name}: {e}")
            else:
                self.failed += 1
                print(f"FAIL {name}: {e}")
        except Exception as e:  # noqa: BLE001 - report any failure as a FAIL line
            self.failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
        else:
            print(f"PASS {name}")


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main(admin=False):
    r = Runner()
    me = api("auth.test", get=True)["user_id"]
    state = {"email": people.slack_users("info", user=me).get("email"), "group": None}

    def users_info():
        u = people.slack_users("info", user=me)
        expect(u["id"] == me, u)

    def users_lookup():
        if not state["email"]:
            raise Skip("the user has no email visible to this token")
        expect(people.slack_users("lookup_by_email", email=state["email"])["id"] == me, "wrong user")

    def users_list():
        out = people.slack_users("list", limit=5)
        expect(out["count"] >= 1 and len(out["users"]) <= 5, out["count"])
        expect(not any(u.get("deleted") or u.get("is_bot") for u in out["users"]), "deleted or bot leaked")
        print(f"     users: {out['count']}")

    def users_presence():
        expect(people.slack_users("presence", user=me)["presence"] in ("active", "away"), "no presence")
        expect(people.slack_users("presence")["presence"] in ("active", "away"), "no presence without user")

    def groups_list():
        groups = people.slack_usergroups("list", include_disabled=True, include_count=True)["usergroups"]
        state["group"] = groups[0]["id"] if groups else None
        print(f"     usergroups: {len(groups)}")

    def groups_users():
        if not state["group"]:
            raise Skip("workspace has no usergroups")
        out = people.slack_usergroups("users_list", usergroup=state["group"], include_disabled=True)
        expect("users" in out, out)

    def groups_validation():
        try:
            people.slack_usergroups("users_update", usergroup="S0")
        except ValueError:
            return
        raise AssertionError("missing users not rejected")

    def team_info():
        t = people.slack_team("info")
        expect(t.get("id") and t.get("name"), t)
        print(f"     team: {t['name']}")

    def team_profile():
        expect("fields" in people.slack_team("profile"), "no fields key")

    def team_emoji():
        out = people.slack_team("emoji", limit=3)
        expect(out["total"] >= 1 and len(out["emoji"]) <= 3, out["total"])
        print(f"     custom emoji: {out['total']}")

    def team_prefs():
        people.slack_team("preferences")

    def profile_default_is_me():
        p = people.slack_read_user_profile()
        expect(p["id"] == me and p.get("tz"), p)
        expect("locale" not in p, "locale should be opt-in")

    def profile_other_formats():
        concise = people.slack_read_user_profile(user_id=me, response_format="concise", include_locale=True)
        detailed = people.slack_read_user_profile(user_id=me, include_locale=True)
        expect(concise["id"] == detailed["id"] == me, (concise, detailed))
        expect(set(concise) <= set(detailed) and detailed.get("locale"), detailed)

    def profile_unknown_user():
        try:
            people.slack_read_user_profile(user_id="U0000000000")
        except RuntimeError as e:
            expect("user_not_found" in str(e), e)
            return
        raise AssertionError("unknown user accepted")

    for name, fn in [("users.info", users_info), ("users.lookup_by_email", users_lookup), ("users.list", users_list),
                     ("users.presence", users_presence), ("usergroups.list", groups_list), ("usergroups.users_list", groups_users),
                     ("usergroups.validation", groups_validation), ("team.info", team_info), ("team.profile", team_profile),
                     ("team.emoji", team_emoji), ("team.preferences", team_prefs), ("read_user_profile.default", profile_default_is_me),
                     ("read_user_profile.formats", profile_other_formats), ("read_user_profile.unknown", profile_unknown_user)]:
        r.check(name, fn)

    if admin:
        def usergroup_roundtrip():
            g = people.slack_usergroups("create", name="slack-mcp e2e", handle="slack-mcp-e2e")["usergroup"]["id"]
            try:
                people.slack_usergroups("update", usergroup=g, description="e2e")
                people.slack_usergroups("users_update", usergroup=g, users=[me])
                expect(people.slack_usergroups("users_list", usergroup=g)["users"] == [me], "membership not set")
            finally:
                people.slack_usergroups("disable", usergroup=g)
        r.check("usergroups.roundtrip", usergroup_roundtrip)
    else:
        print("SKIP usergroups.roundtrip: needs --admin (creates a workspace-visible group)")

    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main(admin="--admin" in sys.argv))
