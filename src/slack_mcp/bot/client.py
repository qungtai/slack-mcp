"""Bot streaming and Slack Connect operations."""
import time

from ..config import settings
from ..webapi import api

_STREAMS = {}
_STREAM_TTL = 600


def _required(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def stream(action, channel, thread_ts=None, ts=None, markdown_text=None, chunks=None, recipient_user_id=None, recipient_team_id=None):
    """Manage streams created in this process; failed stops remain retryable."""
    _required(channel, "channel")
    if action not in ("start", "append", "stop"):
        raise ValueError("action must be start, append or stop")
    if markdown_text is not None and not isinstance(markdown_text, str):
        raise ValueError("markdown_text must be a string")
    if chunks is not None and (not isinstance(chunks, list) or not all(isinstance(x, dict) for x in chunks)):
        raise ValueError("chunks must be an array of objects")
    now = time.monotonic()
    for key, expiry in list(_STREAMS.items()):
        if expiry <= now:
            del _STREAMS[key]
    payload = {"channel": channel, "markdown_text": markdown_text, "chunks": chunks}
    if action == "start":
        if thread_ts is not None:
            _required(thread_ts, "thread_ts")
        if bool(recipient_user_id) != bool(recipient_team_id):
            raise ValueError("recipient_user_id and recipient_team_id must be provided together")
        if recipient_user_id is not None:
            _required(recipient_user_id, "recipient_user_id")
            _required(recipient_team_id, "recipient_team_id")
        payload.update({"recipient_user_id": recipient_user_id, "recipient_team_id": recipient_team_id})
        if ts is not None:
            raise ValueError("start does not take ts")
        payload["thread_ts"] = thread_ts
        result = api("chat.startStream", payload, identity="bot")
        stream_ts = result.get("ts")
        if not stream_ts:
            raise RuntimeError("Slack started a stream without returning its timestamp")
        _STREAMS[(channel, stream_ts)] = now + _STREAM_TTL
    else:
        _required(ts, "ts")
        if thread_ts is not None or recipient_user_id is not None or recipient_team_id is not None:
            raise ValueError("thread and recipient fields are only valid when starting")
        if (channel, ts) not in _STREAMS:
            raise ValueError("stream is not owned by this process or has expired")
        payload["ts"] = ts
        result = api("chat.appendStream" if action == "append" else "chat.stopStream", payload, identity="bot")
        if action == "stop":
            del _STREAMS[(channel, ts)]
    return {k: v for k, v in result.items() if k != "ok"}


def session(action, channel_id, value, thread_ts=None):
    _required(channel_id, "channel_id")
    if thread_ts is not None:
        _required(thread_ts, "thread_ts")
    _required(value, "value")
    if action == "rename":
        method, key = "agents.sessions.rename", "title"
    elif action == "status":
        if value not in ("active", "processing", "suspended", "closed"):
            raise ValueError("invalid session status")
        method, key = "agents.sessions.setStatus", "status"
    else:
        raise ValueError("action must be rename or status")
    result = api(method, {"channel_id": channel_id, "thread_ts": thread_ts, key: value}, identity="bot")
    return {k: v for k, v in result.items() if k != "ok"}


_CONNECT = {
    "accept": ("conversations.acceptSharedInvite", {"channel_name"}, {"invite_id", "channel_id", "channel_name", "is_private", "free_trial_accepted", "team_id"}),
    "approve": ("conversations.approveSharedInvite", {"invite_id"}, {"invite_id", "target_team"}),
    "decline": ("conversations.declineSharedInvite", {"invite_id"}, {"invite_id", "target_team"}),
    "permissions": ("conversations.externalInvitePermissions.set", {"channel", "target_team", "action"}, {"channel", "target_team", "action"}),
    "invite": ("conversations.inviteShared", {"channel"}, {"channel", "emails", "user_ids", "external_limited"}),
    "list_invites": ("conversations.listConnectInvites", set(), {"team_id", "count", "cursor"}),
    "approve_request": ("conversations.requestSharedInvite.approve", {"invite_id"}, {"invite_id", "is_external_limited", "channel_id", "message"}),
    "deny_request": ("conversations.requestSharedInvite.deny", {"invite_id"}, {"invite_id", "message"}),
    "list_requests": ("conversations.requestSharedInvite.list", set(), {"user_id", "include_expired", "include_approved", "include_denied", "invite_ids", "limit", "cursor"}),
}


def connect(operation, parameters):
    if operation not in _CONNECT:
        raise ValueError("unknown Slack Connect operation")
    if not isinstance(parameters, dict):
        raise ValueError("parameters must be an object")
    method, required, allowed = _CONNECT[operation]
    unknown = set(parameters) - allowed
    if unknown:
        raise ValueError(f"unsupported parameters: {', '.join(sorted(unknown))}")
    for key in required:
        _required(parameters.get(key), key)
    if operation == "accept" and bool(parameters.get("invite_id")) == bool(parameters.get("channel_id")):
        raise ValueError("accept needs exactly one invite_id or channel_id")
    if operation == "invite":
        recipients = [parameters.get("emails"), parameters.get("user_ids")]
        if sum(bool(v) for v in recipients) != 1:
            raise ValueError("invite needs exactly one emails or user_ids array")
        values = next(v for v in recipients if v)
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str) or not values[0].strip():
            raise ValueError("invite takes exactly one email or user ID")
    for key in ("is_private", "free_trial_accepted", "external_limited", "is_external_limited", "include_expired", "include_approved", "include_denied"):
        if key in parameters and not isinstance(parameters[key], bool):
            raise ValueError(f"{key} must be boolean")
    for key in ("limit", "count"):
        if key in parameters and (isinstance(parameters[key], bool) or not isinstance(parameters[key], int) or not 1 <= parameters[key] <= 1000):
            raise ValueError(f"{key} must be 1-1000")
    if "invite_ids" in parameters:
        ids = parameters["invite_ids"]
        if not isinstance(ids, list) or not 1 <= len(ids) <= 1000 or any(not isinstance(v, str) or not v for v in ids):
            raise ValueError("invite_ids must contain 1-1000 IDs")
    if operation == "approve_request" and "message" in parameters:
        message = parameters["message"]
        if (not isinstance(message, dict) or set(message) != {"text", "is_override"}
                or not isinstance(message["text"], str) or len(message["text"]) > 560 or not isinstance(message["is_override"], bool)):
            raise ValueError("message requires text (max 560 characters) and boolean is_override")
    if operation == "deny_request" and "message" in parameters and not isinstance(parameters["message"], str):
        raise ValueError("message must be a string")
    if operation in ("list_invites", "list_requests") and settings.read_channels is not None:
        raise PermissionError("Slack Connect inventory cannot be filtered by channel allowlist")
    if operation == "permissions" and parameters["action"] not in ("upgrade", "downgrade"):
        raise ValueError("permissions action must be upgrade or downgrade")
    if operation not in ("list_invites", "list_requests") and settings.write_channels is not None and not (parameters.get("channel") or parameters.get("channel_id")):
        raise PermissionError("Slack Connect operation has no verifiable channel under SLACK_MCP_WRITE_CHANNELS")
    result = api(method, parameters, get=operation == "decline", encoding="form" if operation == "permissions" else "json", identity="bot")
    return {k: v for k, v in result.items() if k != "ok"}


_CODE = {
    "create": ("create", set(), {"name", "team_id", "session_id", "is_private", "origin_channel_id", "origin_message_ts"}),
    "archive": ("archive", {"channel_id"}, {"channel_id", "summary_message_ts"}),
    "get_canvas": ("getCanvas", {"channel", "canvas_id"}, {"channel", "canvas_id", "content_format", "include_resolved"}),
    "list_views": ("listViews", {"channel_id"}, {"channel_id"}),
    "remove_view": ("removeView", {"channel_id"}, {"channel_id", "view_key", "view_id"}),
    "set_canvas": ("setCanvasContent", {"channel", "canvas_id", "content"}, {"channel", "canvas_id", "content"}),
    "set_commands": ("setCommands", {"channel_id", "commands"}, {"channel_id", "commands"}),
    "set_properties": ("setProperties", {"channel_id"}, {"channel_id", "title", "status", "code_channel", "agent_resource"}),
    "set_view": ("setView", {"channel_id"}, {"channel_id", "type", "view_key", "content", "blocks", "canvas_id", "access_level", "agent_content_hash", "base_branch", "head_branch", "name", "label", "csp"}),
}


def code_channel(operation, parameters):
    if operation not in _CODE or not isinstance(parameters, dict):
        raise ValueError("invalid code channel operation or parameters")
    suffix, required, allowed = _CODE[operation]
    if set(parameters) - allowed:
        raise ValueError("unsupported code channel parameters")
    for key in required:
        value = parameters.get(key)
        if key == "commands":
            if not isinstance(value, list):
                raise ValueError("commands must be an array")
        elif key == "content" and operation == "set_canvas":
            if not isinstance(value, str):
                raise ValueError("content must be a string")
        else:
            _required(value, key)
    if operation == "create":
        origin = parameters.get("origin_channel_id"), parameters.get("origin_message_ts")
        if bool(origin[0]) != bool(origin[1]) or not (parameters.get("name") or all(origin)):
            raise ValueError("create requires name or both origin channel and message timestamp")
        if "is_private" in parameters and not isinstance(parameters["is_private"], bool):
            raise ValueError("is_private must be boolean")
    if operation == "get_canvas":
        if parameters.get("content_format", "markdown") != "markdown":
            raise ValueError("content_format must be markdown")
        if "include_resolved" in parameters and not isinstance(parameters["include_resolved"], bool):
            raise ValueError("include_resolved must be boolean")
    if operation == "set_view":
        view_type = parameters.get("type", "html")
        if view_type not in ("html", "diff", "block_kit", "canvas"):
            raise ValueError("invalid view type")
        if view_type != "diff":
            _required(parameters.get("view_key"), "view_key")
        field = {"html": "content", "diff": "content", "block_kit": "blocks", "canvas": "canvas_id"}[view_type]
        if field not in parameters:
            raise ValueError(f"{view_type} requires {field}")
        if view_type in ("html", "diff") and not isinstance(parameters[field], str):
            raise ValueError("content must be a string")
        if view_type == "block_kit" and not isinstance(parameters[field], list):
            raise ValueError("blocks must be an array")
        if view_type == "canvas":
            _required(parameters[field], field)
        if "access_level" in parameters and parameters["access_level"] not in ("read", "write", "comment"):
            raise ValueError("invalid access_level")
    if operation == "remove_view" and not (parameters.get("view_key") or parameters.get("view_id")):
        raise ValueError("remove_view requires view_key or view_id")
    if operation == "create" and settings.write_channels is not None:
        raise PermissionError("code channel creation cannot be checked against SLACK_MCP_WRITE_CHANNELS")
    result = api("agents.conversations." + suffix, parameters, identity="bot")
    return {k: v for k, v in result.items() if k != "ok"}
