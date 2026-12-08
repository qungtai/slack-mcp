"""Safety guard: decides whether a Web API call may run. webapi.api() calls check() before every request."""
from .config import settings

CHANNEL_KEYS = ("channel", "channel_id", "channels", "channel_ids")
READ_PREFIXES = ("list", "info", "history", "replies", "get", "lookup", "members", "read", "search", "test", "teaminfo")
READ_METHODS = {"users.conversations", "users.identity", "slacklists.download.start", "blocks.validate", "apps.connections.open",
                # Undocumented browser-session reads whose last segment matches no read prefix.
                "client.counts", "activity.feed", "ai.alpha.summarize.unreadssnapshot"}
# Look like reads by name but start an upload, so read-only mode must refuse them.
WRITE_METHODS = {"files.getuploadurlexternal"}
TRACE_METHODS = {"conversations.mark", "conversations.join"}
CREATE_METHODS = {"conversations.create", "usergroups.create"}
# Writes whose `users` list names other people rather than a channel.
SHARES_WITH_USERS = {"conversations.invite", "usergroups.users.update"}
DESTINATION_KEYS = ("channel_id", "channel", "user_id")
DM_PREFIXES = ("D", "U", "W")
OBJECT_CONTENT_READS = {
    "files.info", "files.remote.info", "canvases.getcontent", "canvases.sections.lookup",
    "slacklists.items.list", "slacklists.items.info", "slacklists.items.comments.list",
    "slacklists.download.start", "slacklists.download.get",
}


def is_read(method):
    name = method.lower()
    if name.startswith(("admin.", "oversight.")):
        from .enterprise.catalog import ADMIN
        from .enterprise.client import _GUIDE
        for candidate, spec in _GUIDE.items():
            if candidate.lower() == name:
                return spec[2]
        for candidate, spec in ADMIN.items():
            if candidate.lower() == name:
                return spec["read"]
        return False
    parts = name.split(".")
    return name not in WRITE_METHODS and (name in READ_METHODS or parts[0] == "search" or name.startswith("assistant.search.")
            or parts[-1].startswith(READ_PREFIXES))


def _ids(value):
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return []


def targets(payload):
    """Channel and user ids a call names: the channel keys plus nested destinations[*] (drafts)."""
    payload = payload or {}
    out = [i for key in CHANNEL_KEYS for i in _ids(payload.get(key))]
    for dest in payload.get("destinations") or []:
        if isinstance(dest, dict):
            out += [str(dest[k]) for k in DESTINATION_KEYS if dest.get(k)]
    return out


def _is_dm(target):
    return target.startswith(DM_PREFIXES)


def _refuse(method, target, var, hint):
    raise PermissionError(f"{method} on {target} refused: {hint}. Change {var} to allow it.")


def _allowed(target, listed, allow_dms):
    return target in listed or (allow_dms and _is_dm(target))


def _owner_id():
    from .webapi import request
    return request("auth.test", get=True)[0].get("user_id")


def _other_people(method, payload):
    """Ids of people (not the token owner) a write is about, or an empty list."""
    people = _ids(payload.get("user_ids"))
    if method in SHARES_WITH_USERS:
        people += _ids(payload.get("users"))
    if method == "reminders.add" and payload.get("user") and payload["user"] != _owner_id():
        people.append(str(payload["user"]))
    return people


def check(method, payload=None):
    name = method.lower()
    write = not is_read(method)
    if settings.read_channels is not None and (name in OBJECT_CONTENT_READS or
                                               (name.startswith("files.comments.") and not write)):
        raise PermissionError(f"{method} refused: cannot verify the channel for this object under SLACK_MCP_READ_CHANNELS")
    if write and settings.read_only:
        raise PermissionError(f"{method} refused: the server is read-only. Unset SLACK_MCP_READ_ONLY to allow writes.")
    if write and name in TRACE_METHODS and settings.no_trace:
        listed = settings.write_channels or frozenset()
        for target in targets(payload) or [""]:
            if target not in listed:
                _refuse(method, target or "a channel", "SLACK_MCP_NO_TRACE",
                        "it leaves a visible trace (read marker or join event) and the channel is not in SLACK_MCP_WRITE_CHANNELS")
    allowed = settings.write_channels if write else settings.read_channels
    if allowed is None:
        return
    if write and name == "conversations.open" and not settings.allow_dms:
        _refuse(method, "a direct message", "SLACK_MCP_ALLOW_DMS", "opening a DM needs SLACK_MCP_ALLOW_DMS=true")
    if write and name in CREATE_METHODS and not settings.allow_create:
        _refuse(method, "a new object", "SLACK_MCP_ALLOW_CREATE", "creating channels and user groups is off while a write list is set")
    if write and not settings.allow_dms:
        for person in _other_people(name, payload or {}):
            _refuse(method, person, "SLACK_MCP_ALLOW_DMS", "this write is about other people, which needs SLACK_MCP_ALLOW_DMS=true")
    if write and name.startswith("drafts.") and not targets(payload):
        _refuse(method, "a draft", "SLACK_MCP_WRITE_CHANNELS", "a draft call must name its destination so the guard can check it")
    for target in targets(payload):
        if _allowed(target, allowed, settings.allow_dms):
            continue
        if _is_dm(target):
            _refuse(method, target, "SLACK_MCP_ALLOW_DMS", "direct messages and user ids need SLACK_MCP_ALLOW_DMS=true")
        _refuse(method, target, "SLACK_MCP_WRITE_CHANNELS" if write else "SLACK_MCP_READ_CHANNELS", "the channel id is not listed")


def preflight_write(channel_id, method="chat.postMessage"):
    """Check a destination before any preceding side effects."""
    if is_read(method):
        raise ValueError("preflight_write requires a write method")
    check(method, {"channel": channel_id})
