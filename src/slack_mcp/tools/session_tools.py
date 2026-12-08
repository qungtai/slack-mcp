"""session tools: undocumented endpoints that need the browser-session identity (xoxc token + xoxd cookie).

Loads only when both SLACK_MCP_SESSION_TOKEN and SLACK_MCP_SESSION_COOKIE are set.
Contract: TOOLS = {name: (fn, description, input_schema)}.
"""
import uuid

from ..session import call
from ..webapi import B, I, S, action_enum, schema

TOOLSET = "session"

UNDOCUMENTED = "Uses Slack's undocumented browser-session API, which can change or stop working without notice."

# Every activity type the Slack web client requests, so the feed defaults to the full inbox.
ACTIVITY_TYPES = ",".join((
    "at_user", "at_user_group", "at_channel", "at_everyone", "keyword",
    "list_record_assigned", "list_user_mentioned", "list_todo_notification",
    "list_approval_request", "list_approval_reviewed", "unjoined_channel_mention",
    "thread_v2", "message_reaction", "bot_dm_bundle", "dm", "internal_channel_invite",
    "external_channel_invite", "external_dm_invite", "channel", "saved_reminder",
    "list_record_edited",
))
SEARCH_MODULES = ("messages", "files", "channels", "people")
DRAFT_ACTIONS = ("list", "create", "update", "delete")
SAVED_ACTIONS = ("list", "add", "delete")
THREAD_ACTIONS = ("view", "mark")


def _need(action, **fields):
    missing = [name for name, value in fields.items() if not value]
    if missing:
        raise ValueError(f"action={action} needs {', '.join(missing)}")


def _draft_ts(ts):
    """Draft timestamps carry exactly 7 decimal places; Slack rejects anything else."""
    ts = str(ts)
    if "." not in ts:
        return ts
    whole, frac = ts.split(".", 1)
    return f"{whole}.{frac:<07}"


def _draft_body(channel_id, text, thread_ts, broadcast, file_ids):
    """The wire payload drafts.create/update share; call() JSON-encodes the list and bool values."""
    destination = {"channel_id": channel_id}
    if thread_ts:
        destination["thread_ts"] = thread_ts
        destination["broadcast"] = bool(broadcast)
    blocks = [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [{"type": "text", "text": text}]}]}]
    return {"blocks": blocks, "destinations": [destination], "client_msg_id": str(uuid.uuid4()), "file_ids": file_ids or []}


def _last_updated_ts(draft_id):
    """drafts.delete conflicts without the draft's current timestamp, so fetch it when the caller has none."""
    for draft in call("drafts.list").get("drafts", []):
        if draft.get("id") == draft_id and draft.get("last_updated_ts"):
            return draft["last_updated_ts"]
    raise ValueError(f"draft {draft_id} not found; call action=list to see the current drafts")


def unreads():
    return call("client.counts")


def activity(limit=None, cursor=None):
    return call("activity.feed", {"mode": "chrono_v1", "types": ACTIVITY_TYPES, "limit": limit, "cursor": cursor})


def drafts(action, draft_id=None, channel_id=None, text=None, thread_ts=None, broadcast=False,
           file_ids=None, date_scheduled=None, client_last_updated_ts=None, is_active=None, limit=None):
    if action == "list":
        return call("drafts.list", {"is_active": is_active, "limit": limit})
    if action == "create":
        _need(action, channel_id=channel_id, text=text)
        return call("drafts.create", {**_draft_body(channel_id, text, thread_ts, broadcast, file_ids),
                                      "is_from_composer": True, "date_scheduled": date_scheduled})
    if action == "update":
        _need(action, draft_id=draft_id, channel_id=channel_id, text=text, client_last_updated_ts=client_last_updated_ts)
        return call("drafts.update", {**_draft_body(channel_id, text, thread_ts, broadcast, file_ids),
                                      "draft_id": draft_id, "client_last_updated_ts": _draft_ts(client_last_updated_ts)})
    if action == "delete":
        _need(action, draft_id=draft_id)
        return call("drafts.delete", {"draft_id": draft_id,
                                      "client_last_updated_ts": _draft_ts(client_last_updated_ts or _last_updated_ts(draft_id))})
    raise ValueError(f"action must be one of {', '.join(DRAFT_ACTIONS)}, got {action!r}")


def saved_items(action, item_type=None, item_id=None, ts=None, date_due=None, cursor=None, limit=None):
    if action == "list":
        return call("saved.list", {"cursor": cursor, "limit": limit})
    if action == "add":
        _need(action, item_type=item_type, item_id=item_id, ts=ts)
        return call("saved.add", {"item_type": item_type, "item_id": item_id, "ts": ts, "date_due": date_due})
    if action == "delete":
        _need(action, item_type=item_type, item_id=item_id, ts=ts)
        return call("saved.delete", {"item_type": item_type, "item_id": item_id, "ts": ts})
    raise ValueError(f"action must be one of {', '.join(SAVED_ACTIONS)}, got {action!r}")


def ai_summary():
    return call("ai.alpha.summarize.unreadsSnapshot")


def thread_inbox(action, limit=None, channel=None, thread_ts=None, ts=None, read=True):
    if action == "view":
        return call("subscriptions.thread.getView", {"limit": limit})
    if action == "mark":
        _need(action, channel=channel, thread_ts=thread_ts, ts=ts)
        return call("subscriptions.thread.mark", {"channel": channel, "thread_ts": thread_ts, "ts": ts, "read": read})
    raise ValueError(f"action must be one of {', '.join(THREAD_ACTIONS)}, got {action!r}")


def search_workspace(module, query, cursor=None, count=None):
    if module not in SEARCH_MODULES:
        raise ValueError(f"module must be one of {', '.join(SEARCH_MODULES)}, got {module!r}")
    return call(f"search.modules.{module}", {"query": query, "cursor": cursor, "count": count})


TOOLS = {
    "slack_unreads": (unreads, f"Unread counts for the authenticated user: channels, DMs and threads with unread markers. {UNDOCUMENTED}",
                      schema({})),
    "slack_activity": (activity, f"The authenticated user's Activity inbox (mentions, reactions, thread replies, reminders, invites), newest first. "
                                 f"Page with the cursor from response_metadata. {UNDOCUMENTED}",
                       schema({"limit": {**I, "description": "Maximum number of activity items"}, "cursor": S})),
    "slack_drafts": (drafts, f"List, create, update or delete the authenticated user's message drafts. create and update need channel_id and text and wrap the text in a "
                             "rich_text block; thread_ts drafts a reply and broadcast also sends it to the channel. update also needs draft_id and "
                             f"client_last_updated_ts from a previous list; delete fetches the timestamp itself when omitted. {UNDOCUMENTED}",
                     schema({"action": action_enum(*DRAFT_ACTIONS), "draft_id": S, "channel_id": S, "text": S, "thread_ts": S, "broadcast": B,
                             "file_ids": {"type": "array", "items": S}, "date_scheduled": {**S, "description": "Unix epoch seconds to schedule the draft"},
                             "client_last_updated_ts": {**S, "description": "The draft's last_updated_ts from action=list"},
                             "is_active": {**B, "description": "list only: restrict to active drafts"}, "limit": I}, ["action"])),
    "slack_saved_items": (saved_items, f"List, add or remove the authenticated user's saved-for-later items. add and delete need item_type (e.g. message), "
                                       f"item_id (the channel ID for a message) and ts; date_due sets an optional reminder. {UNDOCUMENTED}",
                          schema({"action": action_enum(*SAVED_ACTIONS), "item_type": S, "item_id": S, "ts": S,
                                  "date_due": {**S, "description": "Unix epoch seconds for an optional reminder"}, "cursor": S, "limit": I}, ["action"])),
    "slack_ai_summary": (ai_summary, f"Slack AI summary of the authenticated user's unread messages. Fails where Slack AI is not enabled. {UNDOCUMENTED}",
                         schema({})),
    "slack_thread_inbox": (thread_inbox, f"The authenticated user's followed threads. action=view lists them with unread reply counts; action=mark moves the read "
                                         f"marker of one thread (channel, thread_ts, ts, read) and is a write. {UNDOCUMENTED}",
                           schema({"action": action_enum(*THREAD_ACTIONS), "limit": I, "channel": S, "thread_ts": S, "ts": S,
                                   "read": {**B, "description": "mark only: true marks read (default), false marks unread"}}, ["action"])),
    "slack_search_workspace": (search_workspace, f"Search one module of the workspace: messages, files, channels or people. Page with the cursor from "
                                                 f"response_metadata; count sets the page size. {UNDOCUMENTED}",
                               schema({"module": action_enum(*SEARCH_MODULES), "query": S, "cursor": S, "count": I}, ["module", "query"])),
}
READ_ONLY = {"slack_unreads", "slack_activity", "slack_ai_summary", "slack_search_workspace"}
DESTRUCTIVE = {"slack_drafts", "slack_saved_items"}
