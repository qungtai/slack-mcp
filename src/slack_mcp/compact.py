"""Response compaction: field allowlists for message, file, channel and user shaped Slack payloads.

Every function returns new dicts and leaves its input untouched, so a tool can keep the raw response
for detailed=true. The allowlists keep what an agent needs to read a conversation and drop the bulk
(blocks, bot profiles, avatar size variants, per-user reaction lists, link unfurl metadata).
"""

MESSAGE_FIELDS = frozenset({
    "ts", "user", "username", "text", "type", "subtype", "thread_ts", "reply_count",
    "reply_users_count", "reactions", "files", "attachments", "channel", "permalink", "bot_id",
})
ATTACHMENT_FIELDS = frozenset({
    "author_name", "author_subname", "text", "title", "title_link", "from_url", "ts", "files",
})
REACTION_FIELDS = frozenset({"name", "count"})
FILE_FIELDS = frozenset({
    "id", "name", "title", "filetype", "mimetype", "size", "user", "created", "permalink",
    "external_url", "url_private", "url_private_download", "mode", "is_external", "channels",
})
CHANNEL_FIELDS = frozenset({
    "id", "name", "is_channel", "is_group", "is_im", "is_mpim", "is_private", "is_archived",
    "is_member", "is_ext_shared", "num_members", "topic", "purpose", "created", "creator", "user",
})
TOPIC_FIELDS = frozenset({"value"})
EMPTY = (None, "", [])


def _pick(obj, allowed):
    """The allowed fields of a payload; a field set to None is noise and goes."""
    return {k: v for k, v in obj.items() if k in allowed and v is not None}


def file(f):
    return _pick(f, FILE_FIELDS)


def files(items):
    return [file(f) if isinstance(f, dict) else f for f in items or []]


def reaction(r):
    return _pick(r, REACTION_FIELDS)


def attachment(a):
    out = _pick(a, ATTACHMENT_FIELDS)
    if isinstance(a.get("files"), list):
        out["files"] = files(a["files"])
    return out


def message(m):
    out = _pick(m, MESSAGE_FIELDS)
    if isinstance(m.get("files"), list):
        out["files"] = files(m["files"])
    if isinstance(m.get("reactions"), list):
        out["reactions"] = [reaction(r) if isinstance(r, dict) else r for r in m["reactions"]]
    if isinstance(m.get("attachments"), list):
        out["attachments"] = [attachment(a) if isinstance(a, dict) else a for a in m["attachments"]]
    return out


def messages(items):
    return [message(m) if isinstance(m, dict) else m for m in items or []]


def channel(ch):
    out = _pick(ch, CHANNEL_FIELDS)
    for key in ("topic", "purpose"):
        if isinstance(ch.get(key), dict):
            out[key] = _pick(ch[key], TOPIC_FIELDS)
    return out


def channels(items):
    return [channel(c) if isinstance(c, dict) else c for c in items or []]


def user(u):
    """Flat profile: identity fields plus the useful profile fields; empty values are dropped."""
    p = u.get("profile") or {}
    out = {"id": u.get("id"), "name": u.get("name"), "real_name": u.get("real_name") or p.get("real_name"),
           "display_name": p.get("display_name"), "title": p.get("title"), "email": p.get("email"),
           "tz": u.get("tz"), "is_bot": u.get("is_bot"), "deleted": u.get("deleted"),
           "is_admin": u.get("is_admin"), "is_owner": u.get("is_owner"),
           "status_text": p.get("status_text"), "status_emoji": p.get("status_emoji")}
    return {k: v for k, v in out.items() if v not in EMPTY}


def users(items):
    return [user(u) if isinstance(u, dict) else u for u in items or []]


def list_item(item):
    """A slackLists record: rich_text (a markup copy of the cell text) and empty cell values go."""
    out = dict(item)
    if isinstance(item.get("fields"), list):
        out["fields"] = [{k: v for k, v in cell.items() if k != "rich_text" and v not in EMPTY}
                         if isinstance(cell, dict) else cell for cell in item["fields"]]
    return out


def list_items(items):
    return [list_item(i) if isinstance(i, dict) else i for i in items or []]
