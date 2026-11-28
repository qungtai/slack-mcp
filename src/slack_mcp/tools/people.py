"""people tools: users, user groups and workspace info. Contract: TOOLS = {name: (fn, description, input_schema)}, READ_ONLY and DESTRUCTIVE name sets."""
from datetime import datetime, timezone

from ..webapi import B, I, S, action_enum, api, schema

TOOLSET = "people"

IDS = {"type": "array", "items": S}


def call(tool, action, spec, args):
    """Run spec[action] = (method, required, optional, get): reject unknown or missing args, return the response minus envelope."""
    method, required, optional, get = spec[action]
    unknown = sorted(k for k, v in args.items() if v is not None and k not in required + optional)
    if unknown:
        raise ValueError(f"{tool} {action} does not take: {', '.join(unknown)}")
    missing = [k for k in required if args.get(k) in (None, "", [], {})]
    if missing:
        raise ValueError(f"{tool} {action} needs: {', '.join(missing)}")
    resp = api(method, {k: args.get(k) for k in required + optional}, get=get)
    out = {k: v for k, v in resp.items() if k not in ("ok", "response_metadata")}
    if resp.get("response_metadata", {}).get("next_cursor"):
        out["next_cursor"] = resp["response_metadata"]["next_cursor"]
    return out


def _compact(d):
    return {k: v for k, v in d.items() if v not in (None, "")}


def _user(u):
    p = u.get("profile", {})
    return _compact({
        "id": u.get("id"), "name": u.get("name"), "real_name": u.get("real_name") or p.get("real_name"),
        "display_name": p.get("display_name"), "title": p.get("title"), "email": p.get("email"),
        "tz": u.get("tz"), "is_bot": u.get("is_bot"), "deleted": u.get("deleted"),
        "is_admin": u.get("is_admin"), "is_owner": u.get("is_owner"),
        "status_text": p.get("status_text"), "status_emoji": p.get("status_emoji"),
    })


# --- slack_users --------------------------------------------------------------

def slack_users(action, user=None, email=None, limit=None, include_deleted=False, include_bots=False, cursor=None, team_id=None):
    if action == "info" and not user:
        raise ValueError("slack_users info needs: user")
    if action == "lookup_by_email" and not email:
        raise ValueError("slack_users lookup_by_email needs: email")
    if action == "info":
        return _user(api("users.info", {"user": user}, get=True)["user"])
    if action == "lookup_by_email":
        return _user(api("users.lookupByEmail", {"email": email}, get=True)["user"])
    if action == "presence":
        resp = api("users.getPresence", {"user": user}, get=True)
        return {k: v for k, v in resp.items() if k != "ok"}
    size = 100 if limit is None else limit
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= 1000:
        raise ValueError("limit must be an integer 1-1000")
    resp = api("users.list", {"limit": size, "cursor": cursor, "team_id": team_id}, get=True)
    users = [_user(u) for u in resp.get("members", [])
             if (include_deleted or not u.get("deleted")) and (include_bots or not (u.get("is_bot") or u.get("id") == "USLACKBOT"))]
    return {"count": len(users), "users": users, "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}



def _utc(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if ts else None


def slack_read_user_profile(user_id=None, include_locale=False, response_format="detailed"):
    user_id = user_id or api("auth.test", get=True)["user_id"]
    u = api("users.info", {"user": user_id, "include_locale": include_locale or None}, get=True)["user"]
    out = _user(u)
    if response_format != "concise":
        p = u.get("profile", {})
        out.update(_compact({
            "phone": p.get("phone"), "pronouns": p.get("pronouns"), "start_date": p.get("start_date"), "tz_label": u.get("tz_label"),
            "status_expires": _utc(p.get("status_expiration")), "is_restricted": u.get("is_restricted") or None,
            "is_app_user": u.get("is_app_user") or None, "team_id": u.get("team_id"), "updated": _utc(u.get("updated")), "locale": u.get("locale"),
        }))
    return out


# --- slack_usergroups ---------------------------------------------------------

USERGROUPS = {
    "list": ("usergroups.list", (), ("include_disabled", "include_users", "include_count", "team_id"), True),
    "users_list": ("usergroups.users.list", ("usergroup",), ("include_disabled",), True),
    "create": ("usergroups.create", ("name",), ("handle", "description", "channels", "additional_channels", "enable_section", "team_id", "include_count"), False),
    "update": ("usergroups.update", ("usergroup",), ("name", "handle", "description", "channels", "additional_channels", "enable_section", "include_count"), False),
    "enable": ("usergroups.enable", ("usergroup",), ("include_count",), False),
    "disable": ("usergroups.disable", ("usergroup",), ("include_count",), False),
    "users_update": ("usergroups.users.update", ("usergroup", "users"), ("include_count",), False),
}


def _group(g):
    return _compact({
        "id": g.get("id"), "name": g.get("name"), "handle": g.get("handle"), "description": g.get("description"),
        "user_count": g.get("user_count"), "users": g.get("users"), "channels": (g.get("prefs") or {}).get("channels") or None,
        "disabled": bool(g.get("date_delete")) or None,
    })


def slack_usergroups(action, **args):
    for key in ("channels", "additional_channels", "users"):  # Slack takes these as comma-separated strings
        if isinstance(args.get(key), list):
            args[key] = ",".join(args[key])
    out = call("slack_usergroups", action, USERGROUPS, args)
    if "usergroups" in out:
        out["usergroups"] = [_group(g) for g in out["usergroups"]]
    if "usergroup" in out:
        out["usergroup"] = _group(out["usergroup"])
    return out


# --- slack_team ---------------------------------------------------------------

def slack_team(action, team=None, domain=None, visibility=None, query=None, limit=None, include_slackbot_availability=False):
    if action == "info":
        t = api("team.info", {"team": team, "domain": domain, "include_slackbot_availability": include_slackbot_availability or None}, get=True)["team"]
        return _compact({k: t.get(k) for k in ("id", "name", "domain", "email_domain", "enterprise_id", "enterprise_name", "slackbot_availability")})
    if action == "profile":
        fields = api("team.profile.get", {"visibility": visibility}, get=True)["profile"]["fields"]
        return {"fields": [_compact({k: f.get(k) for k in ("id", "label", "type", "hint", "ordering", "is_hidden", "possible_values")})
                           for f in fields]}
    if action == "emoji":
        emoji = api("emoji.list", get=True)["emoji"]
        names = sorted(n for n in emoji if not query or query.lower() in n.lower())
        return {"total": len(emoji), "matched": len(names),
                "emoji": [{"name": n, "value": emoji[n]} for n in names[:limit or 100]]}
    resp = api("team.preferences.list", encoding="form")
    return {k: v for k, v in resp.items() if k != "ok"}


def bot_info(bot, team_id=None):
    if not isinstance(bot, str) or not bot.strip():
        raise ValueError("bot is required")
    return api("bots.info", {"bot": bot, "team_id": team_id}, get=True)["bot"]


# --- registry -----------------------------------------------------------------

_USER = {"type": "string", "description": "User ID (U... or W...)"}
_GROUP = {"type": "string", "description": "User group ID (S...)"}

TOOLS = {
    "slack_bot_info": (bot_info, "Look up a bot by bot ID, optionally in a workspace.", schema({"bot": S, "team_id": S}, ["bot"])),
    "slack_users": (slack_users,
                    "Workspace users. info: one user by ID; lookup_by_email; list: one page of members (deleted users and bots hidden unless asked, default 100); use next_cursor; "
                    "presence: active/away (omit user for the authenticated user).",
                    schema({"action": action_enum("info", "lookup_by_email", "list", "presence"), "user": _USER, "email": S,
                            "limit": {"type": "integer", "description": "list: max users returned (default 100)"},
                            "include_deleted": B, "include_bots": B, "cursor": S, "team_id": S}, ["action"])),
    "slack_read_user_profile": (slack_read_user_profile,
                                "Profile of one user: name, title, contact, status, timezone and admin flags. Defaults to the authenticated user. "
                                "Find a user ID with slack_search_users.",
                                schema({"user_id": {**S, "description": "User ID, e.g. U0ABC12345; default the authenticated user"},
                                        "include_locale": {**B, "description": "Add the user's locale (default false)"},
                                        "response_format": {"type": "string", "enum": ["detailed", "concise"],
                                                            "description": "concise: essentials only (default detailed)"}})),
    "slack_usergroups": (slack_usergroups,
                         "User groups (@handles). list, users_list: read. create, update, enable, disable change what everyone sees; "
                         "users_update REPLACES the whole member list. channels/users are ID arrays.",
                         schema({"action": action_enum(*USERGROUPS), "usergroup": _GROUP, "name": S, "handle": S, "description": S,
                                 "channels": IDS, "users": IDS, "include_users": B, "include_disabled": B, "include_count": B, "additional_channels": IDS, "enable_section": B, "team_id": S},
                                ["action"])),
    "slack_team": (slack_team,
                   "Workspace info. info: name/domain; profile: custom profile field definitions; emoji: custom emoji (filter by query, default 100); "
                   "preferences: team preferences (needs team.preferences:read).",
                   schema({"action": action_enum("info", "profile", "emoji", "preferences"), "team": S, "domain": S,
                           "visibility": {"type": "string", "description": "profile: all or visible"}, "query": S, "limit": I, "include_slackbot_availability": B},
                          ["action"])),
}
READ_ONLY = {"slack_bot_info", "slack_users", "slack_team", "slack_read_user_profile"}
DESTRUCTIVE = {"slack_usergroups"}
