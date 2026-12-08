"""search tools: messages, files, channels, users and custom emoji. Contract: TOOLS = {name: (fn, description, input_schema)}, READ_ONLY and DESTRUCTIVE name sets.

Content, channel and user search use assistant.search.context (the real-time search API, keyword plus semantic) with the user token.
The classic search.messages tool stays as slack_search_messages.
"""
import re
from datetime import datetime, timezone

from ..config import settings
from ..webapi import DETAILED, B, I, S, action_enum, api, paginate, schema

TOOLSET = "search"
MAX_RESULTS = 20  # assistant.search.context caps a page at 20
MAX_CLAUSES = 5
PUBLIC = "public_channel"
CHANNEL_TYPES = (PUBLIC, "private_channel", "mpim", "im")
CONTEXT_CHARS = 500
MAX_EMOJI = 200
CHANNEL_IN_LINK = re.compile(r"/archives/([A-Z0-9]+)")


def _compact(d):
    return {k: v for k, v in d.items() if v not in (None, "")}


def _when(ts):
    return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _cut(text, limit):
    return text if not limit or len(text or "") <= limit else text[:limit] + "..."


def _choices(value, allowed, what, default=None):
    items = [v.strip() for v in (value or default or "").split(",") if v.strip()]
    bad = [v for v in items if v not in allowed]
    if bad or not items:
        raise ValueError(f"{what} must be a comma-separated list of: {', '.join(allowed)}")
    return items


def _timestamp(value, what):
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a unix timestamp in seconds, got {value!r}") from None


def _channel_id(link):
    found = CHANNEL_IN_LINK.search(link or "")
    return found.group(1) if found else None


def _readable(channel_id):
    """Whether SLACK_MCP_READ_CHANNELS lets a search hit from this channel through."""
    allowed = settings.read_channels
    return allowed is None or channel_id in allowed or (settings.allow_dms and channel_id.startswith(("D", "U", "W")))


def _no_files_when_scoped():
    if settings.read_channels is not None:
        raise PermissionError("searching files refused: file hits carry no channel, so they cannot be checked against SLACK_MCP_READ_CHANNELS. "
                              "Unset SLACK_MCP_READ_CHANNELS to allow it.")


def _section(items, convert, keep=lambda i: True):
    kept = [convert(i) for i in items if keep(i)]
    return kept, len(items) - len(kept)


# --- result shapes ------------------------------------------------------------

def _message(m, concise, context_chars):
    out = {"channel": m.get("channel_name"), "channel_id": m.get("channel_id"), "user": m.get("author_name"), "ts": m.get("message_ts"),
           "time": _when(m["message_ts"]), "text": m.get("content"), "permalink": m.get("permalink")}
    if not concise:
        out.update({"user_id": m.get("author_user_id"), "replies": m.get("reply_count"), "bot": m.get("is_author_bot") or None})
        ctx = m.get("context_messages") or {}
        context = {side: [_compact({"user": c.get("author_name"), "ts": c.get("ts"), "text": _cut(c.get("text"), context_chars)}) for c in ctx[side]]
                   for side in ("before", "after") if ctx.get(side)}
        out["context"] = context or None
    return _compact(out)


def _file(f, concise):
    out = {"file_id": f.get("file_id"), "title": f.get("title"), "type": f.get("file_type"), "user": f.get("author_name"),
           "created": _when(f["date_created"]) if f.get("date_created") else None, "permalink": f.get("permalink")}
    if not concise:
        out.update({"user_id": f.get("uploader_user_id") or f.get("author_user_id"), "size": f.get("size"), "snippet": _cut(f.get("content"), CONTEXT_CHARS)})
    return _compact(out)


def _channel(c, concise):
    link = c.get("permalink") or ""
    out = {"id": _channel_id(link), "name": c.get("name"), "topic": c.get("topic"), "purpose": c.get("purpose"),
           "archived": c.get("is_archived") or None, "type": c.get("channel_type")}
    if not concise:
        out.update({"created": _when(c["date_created"]) if c.get("date_created") else None, "creator": c.get("creator_name"), "permalink": link})
    return _compact(out)


def _person(u, concise):
    out = {"id": u.get("user_id"), "name": u.get("full_name"), "title": u.get("title"), "email": u.get("email")}
    if not concise:
        out.update({"timezone": u.get("timezone"), "permalink": u.get("permalink")})
    return _compact(out)


# --- assistant.search.context --------------------------------------------------

def _context_search(content_types, channel_types, keywords, filters, natural_language_query, **opts):
    """One assistant.search.context call. keywords become AND-ed term clauses, filters the modifiers string, the natural language query the semantic query."""
    clauses = [k.strip() for k in keywords or [] if isinstance(k, str) and k.strip()]
    if len(clauses) > MAX_CLAUSES:
        raise ValueError(f"keywords has {len(clauses)} items, max {MAX_CLAUSES}; fold related terms into one quoted phrase")
    query = (natural_language_query or "").strip() or " ".join(clauses)
    if not (query or (filters or "").strip()):
        raise ValueError("give keywords, filters or natural_language_query")
    limit = opts.pop("limit", None) or MAX_RESULTS
    if not 1 <= limit <= MAX_RESULTS:
        raise ValueError(f"limit must be 1-{MAX_RESULTS}")
    payload = {"query": query, "term_clauses": clauses or None, "modifiers": (filters or "").strip() or None, "limit": limit,
               "content_types": ",".join(content_types), "channel_types": ",".join(channel_types), **opts}
    resp = api("assistant.search.context", payload)
    out = {"results": resp.get("results", {}), "next_cursor": (resp.get("response_metadata") or {}).get("next_cursor") or None}
    if resp.get("page_limit_reached"):
        out["page_limit_reached"] = True
    return out


def _content_search(channel_types, content_types=None, keywords=None, filters=None, natural_language_query=None, context_channel_id=None, cursor=None,
                    limit=None, after=None, before=None, include_bots=False, sort=None, sort_dir=None, response_format=None, include_context=True,
                    max_context_length=None, only_my_channels=False, detailed=False):
    kinds = _choices(content_types, ("messages", "files"), "content_types", "messages")
    concise = (response_format or ("detailed" if detailed else "concise")) == "concise"
    if "files" in kinds:
        _no_files_when_scoped()
    raw = _context_search(kinds, channel_types, keywords, filters, natural_language_query, context_channel_id=context_channel_id, cursor=cursor,
                          limit=limit, after=_timestamp(after, "after"), before=_timestamp(before, "before"), include_bots=include_bots or None,
                          sort=sort, sort_dir=sort_dir, include_context_messages=bool(include_context and not concise) or None)
    results, out = raw["results"], {}
    if "messages" in kinds:
        mine = {c["id"] for c in paginate("users.conversations", "channels", {"types": ",".join(channel_types), "limit": 1000})} if only_my_channels else None
        out["messages"], hidden = _section(results.get("messages", []), lambda m: _message(m, concise, max_context_length or CONTEXT_CHARS),
                                           lambda m: _readable(m["channel_id"]) and (mine is None or m["channel_id"] in mine))
        if hidden:
            out["hidden"] = hidden
    if "files" in kinds:
        out["files"] = _section(results.get("files", []), lambda f: _file(f, concise))[0]
    if raw["next_cursor"]:
        out["next_cursor"] = raw["next_cursor"]
    if raw.get("page_limit_reached"):
        out["page_limit_reached"] = True
    return out


def slack_search_public(**args):
    return _content_search([PUBLIC], **args)


def slack_search_public_and_private(channel_types=None, **args):
    return _content_search(_choices(channel_types, CHANNEL_TYPES, "channel_types", ",".join(CHANNEL_TYPES)), **args)


def slack_search_channels(keywords=None, natural_language_query=None, channel_types=None, include_archived=False, cursor=None, limit=None,
                          response_format=None, detailed=False):
    types = _choices(channel_types, CHANNEL_TYPES[:2], "channel_types", PUBLIC)
    raw = _context_search(["channels"], types, keywords, None, natural_language_query, cursor=cursor, limit=limit,
                          include_archived_channels=include_archived or None)
    concise = (response_format or ("detailed" if detailed else "concise")) == "concise"
    channels, hidden = _section(raw["results"].get("channels", []), lambda c: _channel(c, concise),
                                lambda c: _readable(_channel_id(c.get("permalink")) or ""))
    out = {"channels": channels}
    if hidden:
        out["hidden"] = hidden
    if raw["next_cursor"]:
        out["next_cursor"] = raw["next_cursor"]
    return out


def slack_search_users(keywords=None, natural_language_query=None, cursor=None, limit=None, response_format=None, detailed=False):
    raw = _context_search(["users"], [PUBLIC], keywords, None, natural_language_query, cursor=cursor, limit=limit)
    concise = (response_format or ("detailed" if detailed else "concise")) == "concise"
    out = {"users": [_person(u, concise) for u in raw["results"].get("users", [])]}
    if raw["next_cursor"]:
        out["next_cursor"] = raw["next_cursor"]
    return out


# --- slack_search_emojis ------------------------------------------------------

def slack_search_emojis(query, detailed=False):
    terms = [t.strip().lower() for t in (query or "").split(",") if t.strip()]
    if not terms:
        raise ValueError("slack_search_emojis needs: query")
    emoji = api("emoji.list", get=True)["emoji"]
    names = sorted(n for n in emoji if any(t in n.lower() for t in terms))
    if detailed:
        return {"matched": len(names), "emoji": {n: emoji[n] for n in names[:MAX_EMOJI]}}
    found = [{"name": n, "alias_for": emoji[n][len("alias:"):]} if emoji[n].startswith("alias:") else {"name": n, "url": emoji[n]} for n in names[:MAX_EMOJI]]
    return {"matched": len(names), "emoji": found}


# --- slack_search_messages (classic search API) --------------------------------

def _match(m):
    ch = m.get("channel") or {}
    return _compact({"channel": ch.get("name"), "channel_id": ch.get("id"), "user": m.get("user"), "username": m.get("username"),
                     "ts": m.get("ts"), "text": m.get("text"), "permalink": m.get("permalink")})


def _file_match(f):
    return _compact({k: f.get(k) for k in ("id", "name", "title", "filetype", "user", "created", "permalink")})


def _classic_section(block, convert, keep=lambda m: True):
    paging = block.get("paging", {})
    return {"total": paging.get("total", block.get("total")), "page": paging.get("page"), "pages": paging.get("pages"),
            "matches": [convert(m) for m in block.get("matches", []) if keep(m)]}


def slack_search_messages(query, scope="messages", sort=None, sort_dir=None, count=None, page=None, highlight=False, detailed=False):
    method = {"messages": "search.messages", "files": "search.files", "all": "search.all"}[scope]
    if scope != "messages":
        _no_files_when_scoped()
    resp = api(method, {"query": query, "sort": sort, "sort_dir": sort_dir, "count": count, "page": page, "highlight": highlight}, get=True)
    out = {}
    if "messages" in resp:
        convert = (lambda m: m) if detailed else _match
        out["messages"] = _classic_section(resp["messages"], convert, lambda m: _readable((m.get("channel") or {}).get("id", "")))
    if "files" in resp:
        convert = (lambda f: f) if detailed else _file_match
        out["files"] = _classic_section(resp["files"], convert)
    return out


# --- registry -----------------------------------------------------------------

KEYWORDS = {"type": "array", "items": S, "description": "Lexical terms, AND-ed. Each item is one word or a \"quoted phrase\" (max 5). Put people, channels and dates in filters."}
FILTERS = {**S, "description": "Slack search modifiers: in:<#C123> from:<@U123> with:<@U123> has:pin|link|file|reaction is:thread is:saved before:YYYY-MM-DD after: on: during:month"}
NLQ = {**S, "description": "The question in plain words, used for semantic ranking; leave out people, channels and dates (they belong in filters)"}
CURSOR = {**S, "description": "next_cursor from the previous page; omit for the first page"}
LIMIT = {"type": "integer", "description": f"Results per page, 1-{MAX_RESULTS} (default {MAX_RESULTS})"}
FORMAT = {"type": "string", "enum": ["detailed", "concise"], "description": "concise drops ids, counts and surrounding messages; wins over detailed when both are set"}

_CONTENT = {
    "content_types": {**S, "description": "Comma-separated: messages, files (default messages)"},
    "keywords": KEYWORDS, "filters": FILTERS, "natural_language_query": NLQ,
    "context_channel_id": {**S, "description": "Channel to boost in the ranking"},
    "cursor": CURSOR, "limit": LIMIT,
    "after": {**S, "description": "Only results after this unix timestamp (seconds)"},
    "before": {**S, "description": "Only results before this unix timestamp (seconds)"},
    "include_bots": {**B, "description": "Include bot messages (default false)"},
    "sort": {"type": "string", "enum": ["score", "timestamp"], "description": "score (relevance, semantic) or timestamp (keyword only)"},
    "sort_dir": {"type": "string", "enum": ["asc", "desc"]},
    "response_format": FORMAT,
    "detailed": DETAILED,
    "include_context": {**B, "description": "Add the messages around each hit (default true; ignored when concise)"},
    "max_context_length": {**I, "description": f"Truncate each surrounding message to this many characters (default {CONTEXT_CHARS})"},
    "only_my_channels": {**B, "description": "Only hits in channels the authenticated user belongs to"},
}
_HOW = ("Needs the search:read.* scopes. Filter-only searches are fine (leave keywords empty). Semantic ranking applies with sort=score. "
        "Returns messages (and files), next_cursor for the next page.")

TOOLS = {
    "slack_search_public": (slack_search_public,
                            "Search messages and files in PUBLIC channels only (private channels, DMs and group DMs are never searched). " + _HOW,
                            schema(_CONTENT)),
    "slack_search_public_and_private": (slack_search_public_and_private,
                                        "Search messages and files in every channel the authenticated user can see: public, private, group DMs and DMs. "
                                        "Ask the user before using it. " + _HOW,
                                        schema({"channel_types": {**S, "description": "Comma-separated: public_channel, private_channel, mpim, im (default all four)"},
                                                **_CONTENT})),
    "slack_search_channels": (slack_search_channels,
                              "Find channels by name, topic or purpose. Returns id, name, topic, purpose and archive state. Read one with slack_read_channel.",
                              schema({"keywords": KEYWORDS, "natural_language_query": NLQ,
                                      "channel_types": {**S, "description": "Comma-separated: public_channel, private_channel (default public_channel)"},
                                      "include_archived": {**B, "description": "Include archived channels"},
                                      "cursor": CURSOR, "limit": LIMIT, "response_format": FORMAT, "detailed": DETAILED})),
    "slack_search_users": (slack_search_users,
                           "Find users by name, email, title or other profile text. Returns id, name, title, email. Details for one user: slack_read_user_profile.",
                           schema({"keywords": {**KEYWORDS, "description": "Terms in the user's name or profile, AND-ed; prefix a term with - to exclude it"},
                                   "natural_language_query": NLQ, "cursor": CURSOR, "limit": LIMIT, "response_format": FORMAT, "detailed": DETAILED})),
    "slack_search_emojis": (slack_search_emojis,
                            "Search the workspace's custom emoji by name: case-insensitive substring, several terms separated by commas (\"party,wave\"). "
                            f"Up to {MAX_EMOJI} results; aliases say which emoji they point to. Standard Unicode emoji are not listed. detailed=true returns the raw name to url map.",
                            schema({"query": {**S, "description": "Name fragment or comma-separated fragments"}, "detailed": DETAILED}, ["query"])),
    "slack_search_messages": (slack_search_messages,
                              "Search with the classic search API. scope: messages (default), files or all. Supports Slack modifiers in query "
                              "(from:@user in:#channel before:2026-01-01 after: on: has:link is:thread). sort: score|timestamp. "
                              "Results are compacted by default; detailed=true returns the raw matches.",
                              schema({"query": S, "scope": action_enum("messages", "files", "all"),
                                      "sort": {"type": "string", "enum": ["score", "timestamp"]},
                                      "sort_dir": {"type": "string", "enum": ["asc", "desc"]},
                                      "count": {"type": "integer", "description": "Results per page, max 100 (default 20)"},
                                      "page": I, "highlight": B, "detailed": DETAILED}, ["query"])),
}
READ_ONLY = set(TOOLS)
DESTRUCTIVE = set()
