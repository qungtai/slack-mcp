"""channels tools: conversation admin, pins, bookmarks, history, reactions and new conversations. Contract: TOOLS = {name: (fn, description, input_schema)}."""
import re

from .. import compact
from ..webapi import CH, DETAILED, TS, B, I, S, action_enum, api, paginate, schema

TOOLSET = "channels"


def _need(args, action, *names):
    missing = [n for n in names if args.get(n) in (None, "", [])]
    if missing:
        raise ValueError(f"{action} requires: {', '.join(missing)}")


def _csv(users):
    return ",".join(users) if isinstance(users, (list, tuple)) else users


def _clean(resp):
    return {k: v for k, v in resp.items() if k not in ("ok", "response_metadata")}


def dm_channel(user_id):
    """The open DM channel with a user, found by listing DMs so nothing is opened or created."""
    payload = {"types": "im", "limit": 200}
    while True:
        resp = api("users.conversations", payload, get=True)
        for im in resp["channels"]:
            if im.get("user") == user_id:
                return im["id"]
        payload["cursor"] = resp.get("response_metadata", {}).get("next_cursor")
        if not payload["cursor"]:
            raise ValueError(f"no open DM with {user_id}; open one with slack_create_conversation")


def list_conversations(types=None, exclude_archived=False, limit=100, cursor=None, team_id=None, detailed=False):
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer 1-1000")
    allowed = {"public_channel", "private_channel", "im", "mpim"}
    if types is not None:
        if not isinstance(types, list) or not types or any(t not in allowed for t in types):
            raise ValueError("types must be a non-empty array of conversation types")
    resp = api("conversations.list", {"types": ",".join(types) if types else None, "exclude_archived": exclude_archived,
                                      "limit": limit, "cursor": cursor, "team_id": team_id}, get=True)
    channels = resp.get("channels", [])
    return {"channels": channels if detailed else compact.channels(channels),
            "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}


# --- pins -------------------------------------------------------------------

def pins(action, channel, timestamp=None):
    if action == "list":
        return api("pins.list", {"channel": channel}, get=True)["items"]
    _need({"timestamp": timestamp}, action, "timestamp")
    api({"add": "pins.add", "remove": "pins.remove"}[action], {"channel": channel, "timestamp": timestamp})
    return {"channel": channel, "timestamp": timestamp, "pinned" if action == "add" else "unpinned": True}


# --- bookmarks --------------------------------------------------------------

def bookmarks(action, channel_id, bookmark_id=None, title=None, link=None, emoji=None):
    if action == "list":
        return api("bookmarks.list", {"channel_id": channel_id})["bookmarks"]
    if action == "add":
        _need({"title": title, "link": link}, action, "title", "link")
        resp = api("bookmarks.add", {"channel_id": channel_id, "title": title, "type": "link", "link": link, "emoji": emoji})
        return resp["bookmark"]
    _need({"bookmark_id": bookmark_id}, action, "bookmark_id")
    if action == "edit":
        resp = api("bookmarks.edit", {"channel_id": channel_id, "bookmark_id": bookmark_id,
                                      "title": title, "link": link, "emoji": emoji})
        return resp["bookmark"]
    api("bookmarks.remove", {"channel_id": channel_id, "bookmark_id": bookmark_id})
    return {"channel_id": channel_id, "bookmark_id": bookmark_id, "removed": True}


# --- conversations ----------------------------------------------------------

def conversation(action, channel=None, name=None, is_private=False, users=None, user=None, topic=None, purpose=None,
                 include_locale=False, return_im=False, prevent_creation=False, force=False, limit=200):
    if action == "create":
        _need({"name": name}, action, "name")
        return api("conversations.create", {"name": name, "is_private": bool(is_private)})["channel"]
    if action == "open":
        if not (users or channel):
            raise ValueError("open requires users or channel")
        resp = api("conversations.open", {"users": _csv(users), "channel": channel,
                                          "return_im": bool(return_im), "prevent_creation": bool(prevent_creation)})
        return _clean(resp)
    _need({"channel": channel}, action, "channel")
    if action == "info":
        resp = api("conversations.info", {"channel": channel, "include_locale": include_locale,
                                          "include_num_members": True}, get=True)
        return resp["channel"]
    if action == "members":
        return {"channel": channel, "members": paginate("conversations.members", "members", {"channel": channel, "limit": min(limit, 1000)}, limit=limit)}
    if action == "rename":
        _need({"name": name}, action, "name")
        return api("conversations.rename", {"channel": channel, "name": name})["channel"]
    if action == "invite":
        _need({"users": users}, action, "users")
        return api("conversations.invite", {"channel": channel, "users": _csv(users), "force": bool(force) or None})["channel"]
    if action == "kick":
        _need({"user": user}, action, "user")
        api("conversations.kick", {"channel": channel, "user": user})
        return {"channel": channel, "kicked": user}
    if action == "set_topic":
        if topic is None:
            raise ValueError("set_topic requires topic")
        return api("conversations.setTopic", {"channel": channel, "topic": topic})["channel"]
    if action == "set_purpose":
        if purpose is None:
            raise ValueError("set_purpose requires purpose")
        return api("conversations.setPurpose", {"channel": channel, "purpose": purpose})["channel"]
    method = {"archive": "conversations.archive", "unarchive": "conversations.unarchive", "join": "conversations.join",
              "leave": "conversations.leave", "close": "conversations.close"}[action]
    resp = api(method, {"channel": channel})
    return {"channel": channel, "done": action, **_clean(resp)}


CONVERSATION_ACTIONS = ("info", "members", "create", "rename", "archive", "unarchive", "invite", "kick", "join", "leave",
                        "set_topic", "set_purpose", "open", "close")
CONVERSATION_DESC = (
    "Manage a channel, DM or group DM. info (with member count), members (IDs), create (name, is_private), rename, archive, "
    "unarchive, invite (users), kick (user), join, leave, set_topic, set_purpose, open (users: 1 for a DM, 2+ for a group DM; "
    "or an existing `channel`; prevent_creation only looks up), close. Most actions change what other people see."
)

# --- history ----------------------------------------------------------------

def history(action, channel, ts=None, oldest=None, latest=None, inclusive=False, limit=100, cursor=None, include_all_metadata=False, detailed=False):
    payload = {"channel": channel, "oldest": oldest, "latest": latest, "inclusive": bool(inclusive) or None,
               "limit": limit, "cursor": cursor, "include_all_metadata": bool(include_all_metadata) or None}
    if action == "replies":
        _need({"ts": ts}, action, "ts")
        payload["ts"] = ts
    resp = api("conversations.history" if action == "history" else "conversations.replies", payload, get=True)
    return {"messages": resp["messages"] if detailed else compact.messages(resp["messages"]), "has_more": resp.get("has_more", False),
            "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}


HISTORY_DESC = (
    "Messages without marking anything read, compacted to the useful fields (text, author, reactions, files); "
    "detailed=true returns the raw full-fidelity payloads (blocks, bot profiles, metadata). "
    "action history: a channel's messages, newest first; replies: a thread (`ts` = parent or any reply). "
    "oldest/latest are unix timestamps (e.g. 1793160863.754639); page with next_cursor."
)

# --- reactions --------------------------------------------------------------

def add_reaction(channel_id, message_ts, emoji):
    name = emoji.strip(":")
    try:
        api("reactions.add", {"channel": channel_id, "timestamp": message_ts, "name": name})
    except RuntimeError as e:
        if "already_reacted" not in str(e):
            raise
    return {"channel": channel_id, "ts": message_ts, "added": name}


def remove_reaction(channel_id, message_ts, emoji):
    name = emoji.strip(":")
    api("reactions.remove", {"channel": channel_id, "timestamp": message_ts, "name": name})
    return {"channel": channel_id, "ts": message_ts, "removed": name}


def reactions_list(user=None, limit=100, cursor=None, full=False):
    resp = api("reactions.list", {"user": user, "limit": limit, "cursor": cursor, "full": bool(full) or None}, get=True)
    return {"items": resp["items"], "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}


# --- create ------------------------------------------------------------------

def create_conversation(channel_name=None, is_private=False, user_ids=None):
    user_ids = list(user_ids or [])
    if not channel_name:
        if not 1 <= len(user_ids) <= 8:
            raise ValueError("without channel_name, user_ids must hold 1 user (DM) to 8 users (group DM)")
        channel = api("conversations.open", {"users": ",".join(user_ids), "return_im": True})["channel"]
        return {"channel_id": channel["id"], "kind": "dm" if len(user_ids) == 1 else "group_dm"}
    name = re.sub(r"[^\w-]+", "-", channel_name.lower()).strip("-")[:80]
    if not name:
        raise ValueError(f"channel_name {channel_name!r} has no usable characters")
    channel = api("conversations.create", {"name": name, "is_private": bool(is_private)})["channel"]
    for i in range(0, len(user_ids), 100):
        try:
            api("conversations.invite", {"channel": channel["id"], "users": ",".join(user_ids[i:i + 100])})
        except (RuntimeError, PermissionError) as e:
            raise RuntimeError(f"channel {channel['id']} ({name}) was created but inviting users failed: {e} (completed {i} invites)") from e
    return {"channel_id": channel["id"], "name": name, "kind": "private_channel" if is_private else "public_channel", "invited": len(user_ids)}


TOOLS = {
    "slack_list_conversations": (list_conversations, "List conversations visible to the authenticated user. Page using next_cursor; types select public_channel, private_channel, im or mpim. "
                                  "Channels are compacted to the useful fields; detailed=true returns the raw conversation objects.",
                                 schema({"types": {"type": "array", "items": S}, "exclude_archived": B, "limit": I, "cursor": S, "team_id": S, "detailed": DETAILED})),
    "slack_pins": (pins, "Pinned items in a channel. list; add/remove take a message `timestamp`.", schema({
        "action": action_enum("add", "list", "remove"), "channel": CH, "timestamp": TS}, ["action", "channel"])),
    "slack_bookmarks": (bookmarks, "Channel bookmarks (link bar). list; add (title, link, emoji); edit (bookmark_id + changes); remove (bookmark_id).", schema({
        "action": action_enum("add", "edit", "list", "remove"),
        "channel_id": CH,
        "bookmark_id": {**S, "description": "Bookmark ID Bk... (edit, remove)"},
        "title": S,
        "link": {**S, "description": "URL"},
        "emoji": {**S, "description": "Emoji tag, e.g. :link:"}}, ["action", "channel_id"])),
    "slack_conversation": (conversation, CONVERSATION_DESC, schema({
        "action": action_enum(*CONVERSATION_ACTIONS),
        "channel": CH,
        "name": {**S, "description": "create/rename: lowercase, no spaces, up to 80 chars"},
        "is_private": B,
        "users": {"type": ["array", "string"], "items": S, "description": "User IDs (list or comma separated): invite, open"},
        "user": {**S, "description": "kick: user ID"},
        "topic": S,
        "purpose": S,
        "include_locale": B,
        "return_im": {**B, "description": "open: return the full conversation object"},
        "prevent_creation": {**B, "description": "open: only look up an existing DM/group DM"},
        "force": {**B, "description": "invite: skip invalid user IDs and invite the valid ones"},
        "limit": {**I, "description": "members: max IDs to return, default 200"}}, ["action"])),
    "slack_history": (history, HISTORY_DESC, schema({
        "action": action_enum("history", "replies"),
        "channel": CH,
        "ts": {**TS, "description": "replies: parent or reply message timestamp"},
        "oldest": S, "latest": S,
        "inclusive": B,
        "limit": {**I, "description": "Page size, default 100 (history max 999)"},
        "cursor": S,
        "include_all_metadata": B,
        "detailed": DETAILED}, ["action", "channel"])),
    "slack_add_reaction": (add_reaction, "Add a reaction to a message (emoji name without colons, e.g. thumbsup). Adding a duplicate reaction succeeds silently.",
                           schema({"channel_id": CH, "message_ts": TS, "emoji": S}, ["channel_id", "message_ts", "emoji"])),
    "slack_remove_reaction": (remove_reaction, "Remove the authenticated user's reaction (emoji name, e.g. thumbsup) from a message.",
                              schema({"channel_id": CH, "message_ts": TS, "emoji": S}, ["channel_id", "message_ts", "emoji"])),
    "slack_create_conversation": (create_conversation, "Create a channel, DM or group DM and return its channel_id. Channel: pass channel_name (lowercased and cleaned to Slack's rules, max 80 chars), "
                                  "optionally is_private and user_ids to invite. DM or group DM: pass only user_ids (1 user = DM, 2-8 = group DM, you are included).",
                                  schema({"channel_name": S, "is_private": B, "user_ids": {"type": "array", "items": S, "description": "User IDs: DM members, or channel invitees"}})),
    "slack_reactions_list": (reactions_list, "Items the authenticated user (or `user`) reacted to, newest first, with the reaction details.", schema({
        "user": {**S, "description": "User ID, default the authenticated user"},
        "limit": {**I, "description": "Page size, default 100"},
        "cursor": S,
        "full": {**B, "description": "Always return the complete reaction list per item"}})),
}
READ_ONLY = {"slack_list_conversations", "slack_history", "slack_reactions_list"}
DESTRUCTIVE = {"slack_pins", "slack_bookmarks", "slack_conversation", "slack_remove_reaction"}
