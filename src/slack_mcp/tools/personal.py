"""personal tools: the authenticated user's reminders, status, presence, saved items and profile. Contract: TOOLS = {name: (fn, description, input_schema)}."""
import time

from ..webapi import CH, TS, B, I, N, S, action_enum, api, schema
from .messages import to_unix

TOOLSET = "personal"

PROFILE_FIELDS = ("title", "phone", "display_name", "real_name", "pronouns", "skype", "start_date")


def _need(args, action, *names):
    missing = [n for n in names if args.get(n) in (None, "")]
    if missing:
        raise ValueError(f"{action} requires: {', '.join(missing)}")


def _clean(resp):
    return {k: v for k, v in resp.items() if k not in ("ok", "response_metadata")}


def dnd_team_info(users, team_id=None):
    if not isinstance(users, list) or not users or any(not isinstance(u, str) or not u.strip() or "," in u for u in users):
        raise ValueError("users must be a non-empty array of user IDs")
    return _clean(api("dnd.teamInfo", {"users": ",".join(users), "team_id": team_id}, get=True))


def third_party_call(action, id=None, external_unique_id=None, join_url=None, external_display_id=None,
                     desktop_app_join_url=None, date_start=None, title=None, created_by=None, users=None, duration=None):
    methods = {"add": "calls.add", "info": "calls.info", "update": "calls.update", "end": "calls.end",
               "participants_add": "calls.participants.add", "participants_remove": "calls.participants.remove"}
    if action not in methods:
        raise ValueError("unknown call action")
    if action == "add" and (not external_unique_id or not join_url):
        raise ValueError("add requires external_unique_id and join_url")
    if action != "add" and not id:
        raise ValueError(f"{action} requires id")
    if action.startswith("participants_") and (not isinstance(users, list) or not users):
        raise ValueError(f"{action} requires users")
    allowed = {"add": ("external_unique_id", "join_url", "external_display_id", "desktop_app_join_url", "date_start", "title", "created_by", "users"),
               "info": ("id",), "update": ("id", "title", "join_url", "desktop_app_join_url"), "end": ("id", "duration"),
               "participants_add": ("id", "users"), "participants_remove": ("id", "users")}
    values = locals()
    return _clean(api(methods[action], {key: values[key] for key in allowed[action]}))


# --- reminders --------------------------------------------------------------

def reminders(action, text=None, time=None, recurrence=None, reminder=None):
    args = {"text": text, "time": time, "reminder": reminder}
    if action == "add":
        _need(args, action, "text", "time")
        if recurrence and not str(time).isdigit():
            raise ValueError("a recurring reminder needs `time` as a unix timestamp")
        resp = api("reminders.add", {"text": text, "time": time, "recurrence": recurrence})
        return resp["reminder"]
    if action == "list":
        return api("reminders.list", get=True)["reminders"]
    _need(args, action, "reminder")
    if action == "info":
        return api("reminders.info", {"reminder": reminder}, get=True)["reminder"]
    method = {"complete": "reminders.complete", "delete": "reminders.delete"}[action]
    api(method, {"reminder": reminder}, get=True)
    return {"reminder": reminder, action + "d": True}


REMINDERS_DESC = (
    "The authenticated user's own Slack reminders. add: `time` is a unix timestamp, seconds from now (within 24h) or natural language "
    "('in 15 minutes', 'every Thursday'); `recurrence` {frequency: daily|weekly|monthly|yearly, weekdays: [...]} needs a unix `time`. "
    "Slack retired this API: one-time reminders can be created but then cannot be listed, read, completed or deleted. "
    "Only recurring reminders can be managed afterwards. Prefer slack_schedule_message for anything that must be undoable."
)

# --- status / presence / dnd ------------------------------------------------

def status(action, user=None, text=None, emoji=None, expiration=None, expires_in_minutes=None, presence=None, minutes=None):
    if action == "get":
        return _status_get(user)
    if action == "set_status":
        return _set_status(text, emoji, expiration, expires_in_minutes)
    if action == "clear_status":
        api("users.profile.set", {"profile": {"status_text": "", "status_emoji": "", "status_expiration": 0}})
        return {"status_text": "", "status_emoji": "", "status_expiration": 0}
    if action == "set_presence":
        if presence not in ("auto", "away"):
            raise ValueError("set_presence requires presence: auto or away")
        api("users.setPresence", {"presence": presence})
        return {"presence_set": presence}
    if action == "dnd_snooze":
        if not minutes or int(minutes) < 1:
            raise ValueError("dnd_snooze requires minutes >= 1")
        return _clean(api("dnd.setSnooze", {"num_minutes": int(minutes)}, get=True))
    if action == "dnd_end_snooze":
        api("dnd.endSnooze", get=True)
        return {"snooze_ended": True}
    if action == "dnd_end":
        api("dnd.endDnd", get=True)
        return {"dnd_ended": True}
    raise ValueError(f"unknown action {action}")


def _status_get(user):
    who = {"user": user} if user else {}
    profile = api("users.profile.get", who, get=True)["profile"]
    return {
        "status_text": profile.get("status_text", ""),
        "status_emoji": profile.get("status_emoji", ""),
        "status_expiration": profile.get("status_expiration", 0),
        "presence": _clean(api("users.getPresence", who, get=True)),
        "dnd": _clean(api("dnd.info", who, get=True)),
    }


def _set_status(text, emoji, expiration, expires_in_minutes):
    if text is None and emoji is None:
        raise ValueError("set_status requires text and/or emoji")
    if expiration is not None and expires_in_minutes is not None:
        raise ValueError("pass expiration or expires_in_minutes, not both")
    if expires_in_minutes is not None:
        expiration = int(time.time()) + int(float(expires_in_minutes) * 60)
    elif expiration is not None:
        expiration = to_unix(expiration)
    if expiration is not None and expiration <= time.time():
        raise ValueError("status expiration must be in the future")
    current = api("users.profile.get", {}, get=True)["profile"]
    profile = {"status_text": current.get("status_text", "") if text is None else text,
               "status_emoji": current.get("status_emoji", "") if emoji is None else (f":{emoji.strip(chr(58))}:" if emoji else ""),
               "status_expiration": current.get("status_expiration", 0) if expiration is None else expiration}
    api("users.profile.set", {"profile": profile})
    return profile


STATUS_DESC = (
    "The authenticated user's status, presence and Do Not Disturb. get: status text/emoji/expiration + presence + dnd (optional `user`). "
    "set_status: `text` and/or `emoji`, optional `expiration` (unix or ISO time) or `expires_in_minutes`. clear_status. "
    "set_presence: auto|away. dnd_snooze: `minutes`. dnd_end_snooze ends a snooze; dnd_end ends today's scheduled DND."
)

# --- saved for later (stars.*) ----------------------------------------------

def saved(action, channel=None, timestamp=None, file=None, file_comment=None, limit=100, cursor=None):
    if action == "list":
        resp = api("stars.list", {"limit": limit, "cursor": cursor}, get=True)
        return {"items": resp["items"], "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}
    target = {"channel": channel, "timestamp": timestamp, "file": file, "file_comment": file_comment}
    if not (file or file_comment or channel):
        raise ValueError(f"{action} requires file, file_comment, channel, or channel + timestamp")
    if timestamp and not channel:
        raise ValueError("timestamp requires channel")
    api({"add": "stars.add", "remove": "stars.remove"}[action], target)
    return {"action": action, **{k: v for k, v in target.items() if v}}


SAVED_DESC = (
    "Stars via stars.* (the legacy 'Save for later'). add/remove take a message (channel + timestamp), a channel, a file or a file_comment. "
    "list returns starred items incl. sidebar-starred channels. Slack retired the UI: items added here are API-visible only and do NOT "
    "appear in the Later view; the Later view's own items are not exposed by any API."
)

# --- profile ----------------------------------------------------------------

def profile(action, user=None, include_labels=False, custom_fields=None, **fields):
    if action == "get":
        return api("users.profile.get", {"user": user, "include_labels": include_labels or None}, get=True)["profile"]
    values = {k: v for k, v in fields.items() if k in PROFILE_FIELDS and v is not None}
    unknown = set(fields) - set(PROFILE_FIELDS)
    if unknown:
        raise ValueError(f"unsupported profile fields: {', '.join(sorted(unknown))}")
    if custom_fields:
        values["fields"] = custom_fields
    if not values:
        raise ValueError("set requires at least one field to change")
    return api("users.profile.set", {"profile": values})["profile"]


PROFILE_DESC = (
    "Slack profile. get: full profile of the authenticated user or `user` (include_labels names custom fields but is heavily rate limited). "
    "set: change fields on the authenticated user only (title, phone, display_name, real_name, pronouns, skype, start_date, "
    "custom_fields {field_id: {value, alt}}); visible to everyone. Use slack_status for status."
)

# --- presence lookup and read marker ---------------------------------------

def get_presence(user_id):
    resp = api("users.getPresence", {"user": user_id}, get=True)
    return {"user": user_id, "presence": resp.get("presence")}


def mark_read(channel_id, ts):
    api("conversations.mark", {"channel": channel_id, "ts": ts})
    return {"channel": channel_id, "read_up_to": ts}


_profile_props = {f: S for f in PROFILE_FIELDS}

TOOLS = {
    "slack_third_party_call": (third_party_call, "Register and manage a third-party call and its participants. Requires optional calls:read/write scopes; this does not control native Huddles.",
                               schema({"action": action_enum("add", "info", "update", "end", "participants_add", "participants_remove"),
                                       "id": S, "external_unique_id": S, "join_url": S, "external_display_id": S, "desktop_app_join_url": S,
                                       "date_start": I, "title": S, "created_by": S, "users": {"type": "array", "items": {"type": "object"}}, "duration": I}, ["action"])),
    "slack_dnd_team_info": (dnd_team_info, "Look up Do Not Disturb status for users; this is not calendar availability.",
                            schema({"users": {"type": "array", "items": S}, "team_id": S}, ["users"])),
    "slack_reminders": (reminders, REMINDERS_DESC, schema({
        "action": action_enum("add", "list", "info", "complete", "delete"),
        "text": {**S, "description": "Reminder text (add)"},
        "time": {**N, "description": "When (add): unix timestamp, seconds from now, or natural language"},
        "recurrence": {"type": "object", "description": "add: {frequency, weekdays?}", "properties": {
            "frequency": {"type": "string", "enum": ["daily", "weekly", "monthly", "yearly"]},
            "weekdays": {"type": "array", "items": {"type": "string"}}}, "required": ["frequency"]},
        "reminder": {**S, "description": "Reminder ID Rm... (info, complete, delete)"},
    }, ["action"])),
    "slack_status": (status, STATUS_DESC, schema({
        "action": action_enum("get", "set_status", "clear_status", "set_presence", "dnd_snooze", "dnd_end_snooze", "dnd_end"),
        "user": {**S, "description": "get: user ID, default the authenticated user"},
        "text": S,
        "emoji": {**S, "description": "Emoji name, e.g. palm_tree or :palm_tree:"},
        "expiration": {**N, "description": "set_status: unix timestamp or ISO 8601 time when the status clears"},
        "expires_in_minutes": {"type": "number", "description": "set_status: clear after this many minutes"},
        "presence": {"type": "string", "enum": ["auto", "away"]},
        "minutes": {**I, "description": "dnd_snooze: snooze length"},
    }, ["action"])),
    "slack_saved": (saved, SAVED_DESC, schema({
        "action": action_enum("add", "list", "remove"),
        "channel": CH,
        "timestamp": TS,
        "file": {**S, "description": "File ID F..."},
        "file_comment": {**S, "description": "File comment ID Fc..."},
        "limit": {**I, "description": "list: items per page, default 100"},
        "cursor": {**S, "description": "list: next_cursor from the previous page"},
    }, ["action"])),
    "slack_get_presence": (get_presence, "Check whether a user is active or away.", schema({"user_id": S}, ["user_id"])),
    "slack_mark_read": (mark_read, "Mark a DM as read up to a message timestamp (channels need extra scopes). With SLACK_MCP_NO_TRACE on (the default) it only works for channels in SLACK_MCP_WRITE_CHANNELS.",
                        schema({"channel_id": CH, "ts": TS}, ["channel_id", "ts"])),
    "slack_profile": (profile, PROFILE_DESC, schema({
        "action": action_enum("get", "set"),
        "user": {**S, "description": "get: user ID, default the authenticated user"},
        "include_labels": B,
        **_profile_props,
        "custom_fields": {"type": "object", "description": "set: custom profile fields keyed by field ID"},
    }, ["action"])),
}
READ_ONLY = {"slack_dnd_team_info", "slack_get_presence"}
DESTRUCTIVE = {"slack_third_party_call", "slack_reminders", "slack_status", "slack_saved", "slack_profile"}
