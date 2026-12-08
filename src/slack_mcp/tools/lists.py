"""list tools: Slack Lists records and sharing, a todo board, and list tools that take column names instead of column IDs."""
import csv
import io
import math
import re
from datetime import date, datetime, timezone

from .. import compact
from ..webapi import DETAILED, B, I, S, action_enum, api, paginate, schema
from .content import file_permalink, need_text
from .people import IDS, call

TOOLSET = "lists"

OBJ_LIST = {"type": "array", "items": {"type": "object"}}
ACCESS = {"type": "string", "enum": ["read", "write", "owner"]}
LIST_ID = {"type": "string", "description": "List file ID (F...)"}
RECORD_ID = {"type": "string", "description": "Record ID (Rec...)"}
COLORS = ("blue", "green", "yellow", "red", "purple", "orange", "cyan", "pink", "indigo", "brown", "gray")
MAX_LIST_COLUMNS = 30
MAX_CHOICES = 100
COMMENT_LIMIT = 4000
READ_LIMIT = 100

# --- slack_list_items ---------------------------------------------------------

LISTS = {
    "list": ("slackLists.items.list", ("list_id",), ("limit", "cursor", "archived"), False),
    "info": ("slackLists.items.info", ("list_id", "id"), (), False),
    "create": ("slackLists.items.create", ("list_id",), ("initial_fields", "parent_item_id", "duplicated_item_id"), False),
    "update": ("slackLists.items.update", ("list_id", "cells"), (), False),
    "delete": ("slackLists.items.delete", ("list_id", "id"), (), False),
    "delete_multiple": ("slackLists.items.deleteMultiple", ("list_id", "ids"), (), False),
    "download_start": ("slackLists.download.start", ("list_id",),
                       ("format", "include_archived", "include_threads", "include_attachments"), False),
    "download_get": ("slackLists.download.get", ("list_id", "job_id"),
                     ("format", "include_archived", "include_threads", "include_attachments"), False),
    "access_set": ("slackLists.access.set", ("list_id", "access_level"), ("channel_ids", "user_ids"), False),
    "access_delete": ("slackLists.access.delete", ("list_id",), ("channel_ids", "user_ids"), False),
}


def slack_list_items(action, detailed=False, **args):
    out = call("slack_list_items", action, LISTS, args)
    if detailed:
        return out
    if isinstance(out.get("items"), list):
        out["items"] = compact.list_items(out["items"])
    if isinstance(out.get("record"), dict):
        out["record"] = compact.list_item(out["record"])
    return out


# --- rich text and list lookup shared by the board and the name-based tools ----------

INLINE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)|<@([UW][A-Z0-9]+)(?:\|[^>]*)?>|<#(C[A-Z0-9]+)(?:\|[^>]*)?>")


def _rich_text(text):
    """rich_text blocks for a text cell; [text](url), <@U...> and <#C...> become link, user and channel elements."""
    if not text:
        return []
    elements, pos = [], 0
    for m in INLINE.finditer(text):
        if m.start() > pos:
            elements.append({"type": "text", "text": text[pos:m.start()]})
        if m.group(1):
            elements.append({"type": "link", "url": m.group(2), "text": m.group(1)})
        elif m.group(3):
            elements.append({"type": "user", "user_id": m.group(3)})
        else:
            elements.append({"type": "channel", "channel_id": m.group(4)})
        pos = m.end()
    if pos < len(text):
        elements.append({"type": "text", "text": text[pos:]})
    return [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}]


def _rich_md(node):
    """Inverse of _rich_text for what Slack sends back: rich_text blocks as markdown-ish text."""
    if isinstance(node, list):
        return "\n".join(_rich_md(n) for n in node)
    kind = node.get("type")
    if kind == "link":
        return f"[{node['text']}]({node['url']})" if node.get("text") and node["text"] != node["url"] else node["url"]
    if kind == "user":
        return f"<@{node['user_id']}>"
    if kind == "channel":
        return f"<#{node['channel_id']}>"
    if kind == "emoji":
        return f":{node['name']}:"
    if "elements" in node:
        parts = [_rich_md(e) for e in node["elements"]]
        if kind == "rich_text_list":
            return "\n".join(f"- {p}" for p in parts)
        return ("\n" if kind == "rich_text" else "").join(parts)
    return node.get("text", "")


def _day(value, what):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a YYYY-MM-DD date, got {value!r}") from None


def _one_of(value, allowed, what):
    if value not in allowed:
        raise ValueError(f"{what} must be one of {', '.join(allowed)}, got {value!r}")
    return value


def _resolve_list(list_id, name, arg="list_name"):
    """A list ID as given, or the ID of the one list whose title equals name (case-insensitive)."""
    if list_id:
        return list_id
    if not name:
        raise ValueError(f"pass list_id or {arg}")
    found = [f for f in paginate("files.list", "files", {"types": "lists", "count": 100})
             if (f.get("title") or f.get("name") or "").strip().lower() == name.strip().lower()]
    if len(found) != 1:
        raise ValueError(f"{len(found)} lists named {name!r}; pass list_id (files.list can lag a few seconds behind a new list)")
    return found[0]["id"]


def _read_list(list_id, **extra):
    """items.list with the parent list object, which carries the title, permalink and column schema."""
    return api("slackLists.items.list", {"list_id": list_id, "include_list": True, **extra})


def _schema(list_obj):
    return (list_obj.get("list_metadata") or {}).get("schema") or []


# --- slack_task_board ---------------------------------------------------------

BOARD_STATUSES = ("todo", "doing", "done", "snoozed")
DEFAULT_AREAS = ("work", "personal", "other")
STATUS_COLORS = {"todo": "gray", "doing": "blue", "done": "green", "snoozed": "orange"}
AREA_COLORS = ("indigo", "red", "purple", "cyan", "pink", "brown", "yellow")
BOARD_KEYS = ("task", "status", "due", "area", "link", "notes")
BOARD_ACTIONS = ("create_board", "add", "update", "complete", "list", "delete")


def _board_schema(areas):
    def choices(values, color):
        return {"choices": [{"value": v, "label": v[:1].upper() + v[1:], "color": color(i, v)} for i, v in enumerate(values)], "format": "single_select"}

    return [
        {"key": "task", "name": "Task", "type": "text", "is_primary_column": True},
        {"key": "status", "name": "Status", "type": "select", "options": choices(BOARD_STATUSES, lambda i, v: STATUS_COLORS[v])},
        {"key": "due", "name": "Due", "type": "date"},
        {"key": "area", "name": "Area", "type": "select", "options": choices(areas, lambda i, v: AREA_COLORS[i % len(AREA_COLORS)])},
        {"key": "link", "name": "Link", "type": "link"},
        {"key": "notes", "name": "Notes", "type": "text"},
    ]


def _board_areas(areas):
    areas = list(DEFAULT_AREAS if areas is None else areas)
    if not areas or len(areas) > MAX_CHOICES:
        raise ValueError(f"areas needs 1 to {MAX_CHOICES} names")
    areas = [need_text(a, "area").strip() for a in areas]
    if len(set(areas)) != len(areas):
        raise ValueError("areas must be unique")
    return areas


def _board(list_id):
    """Column IDs by key and the area names of a task board; refuses lists that lack a board column."""
    schema_ = _schema(_read_list(list_id, limit=1).get("list") or {})
    cols = {c["key"]: c["id"] for c in schema_}
    missing = [k for k in BOARD_KEYS if k not in cols]
    if missing:
        raise ValueError(f"{list_id} is not a task board (missing columns: {', '.join(missing)})")
    area = next(c for c in schema_ if c["key"] == "area")
    return cols, [c["value"] for c in (area.get("options") or {}).get("choices", [])]


def _field_cells(cols, areas, title=None, status=None, area=None, due=None, link=None, link_title=None, notes=None):
    """Column payloads (without row_id) for the fields that were given."""
    cells = []
    if title is not None:
        cells.append({"column_id": cols["task"], "rich_text": _rich_text(need_text(title, "title"))})
    if status is not None:
        cells.append({"column_id": cols["status"], "select": [_one_of(status, BOARD_STATUSES, "status")]})
    if area is not None:
        cells.append({"column_id": cols["area"], "select": [_one_of(area, areas, "area")]})
    if due is not None:
        cells.append({"column_id": cols["due"], "date": [_day(due, "due")] if due else []})
    if link is not None:
        if not re.match(r"^https?://", link):
            raise ValueError("link must start with http:// or https://")
        cells.append({"column_id": cols["link"], "link": [{"original_url": link, "display_name": link_title or link}]})
    if notes is not None:
        cells.append({"column_id": cols["notes"], "rich_text": _rich_text(notes)})
    return cells


def _task(item):
    f = {x["key"]: x for x in item.get("fields", [])}
    link = (f.get("link", {}).get("link") or [{}])[0]
    out = {"id": item["id"], "title": f.get("task", {}).get("text"), "status": (f.get("status", {}).get("select") or [None])[0],
           "area": (f.get("area", {}).get("select") or [None])[0], "due": (f.get("due", {}).get("date") or [None])[0],
           "link": link.get("originalUrl") or link.get("original_url"), "notes": f.get("notes", {}).get("text")}
    return {k: v for k, v in out.items() if v not in (None, "")}


def _all_items(list_id):
    return paginate("slackLists.items.list", "items", {"list_id": list_id, "limit": 100}, get=False)


def _filter_tasks(tasks, areas, status, area, due_before, due_after, overdue):
    statuses = [status] if isinstance(status, str) else list(status or [])
    for st in statuses:
        _one_of(st, BOARD_STATUSES, "status")
    wanted = [area] if isinstance(area, str) else list(area or [])
    for ar in wanted:
        _one_of(ar, areas, "area")
    before = _day(due_before, "due_before") if due_before else None
    after = _day(due_after, "due_after") if due_after else None
    today = date.today().isoformat()
    keep = []
    for t in tasks:
        due = t.get("due")
        if statuses and t.get("status") not in statuses:
            continue
        if wanted and t.get("area") not in wanted:
            continue
        if before and not (due and due <= before):
            continue
        if after and not (due and due >= after):
            continue
        if overdue and not (due and due < today and t.get("status") != "done"):
            continue
        keep.append(t)
    return sorted(keep, key=lambda t: (t.get("due") is None, t.get("due") or "", t["id"]))


def slack_task_board(action, list_id=None, list_name=None, name=None, areas=None, item_id=None, title=None, status=None, area=None, due=None,
                     link=None, link_title=None, notes=None, due_before=None, due_after=None, overdue=False):
    if action == "create_board":
        resp = api("slackLists.create", {"name": need_text(name, "name"), "schema": _board_schema(_board_areas(areas))})
        return {"list_id": resp["list_id"], "name": name, "columns": {c["key"]: c["id"] for c in resp["list_metadata"]["schema"]}}
    if areas is not None:
        raise ValueError("areas only applies to create_board; an existing board keeps the areas it was created with")
    if action not in BOARD_ACTIONS:
        raise ValueError(f"unknown action {action}")
    lid = _resolve_list(list_id, list_name)
    if action == "delete":
        api("slackLists.items.delete", {"list_id": lid, "id": need_text(item_id, "item_id")})
        return {"list_id": lid, "id": item_id, "deleted": True}
    cols, board_areas = _board(lid)
    if action == "list":
        tasks = _filter_tasks([_task(i) for i in _all_items(lid)], board_areas, status, area, due_before, due_after, overdue)
        return {"list_id": lid, "count": len(tasks), "tasks": tasks}
    if action == "add":
        need_text(title, "add needs title")
        fields = _field_cells(cols, board_areas, title, status or "todo", area, due, link, link_title, notes)
        return {"list_id": lid, "task": _task(api("slackLists.items.create", {"list_id": lid, "initial_fields": fields})["item"])}
    need_text(item_id, "item_id")
    if action == "complete":
        status = "done"
    cells = [dict(c, row_id=item_id) for c in _field_cells(cols, board_areas, title, status, area, due, link, link_title, notes)]
    if not cells:
        raise ValueError("update needs at least one of title, status, area, due, link, notes")
    api("slackLists.items.update", {"list_id": lid, "cells": cells})
    return {"list_id": lid, "task": _task(api("slackLists.items.info", {"list_id": lid, "id": item_id})["record"])}


# --- slack_create_list, slack_update_list -------------------------------------

COLUMN_TYPES = ("text", "rich_text", "number", "currency", "rating", "select", "multi_select", "date", "user", "checkbox", "email", "phone",
                "channel", "attachment")


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _unique_key(name, taken, fallback):
    base = _slug(name) or fallback
    key, n = base, 1
    while key in taken:
        n += 1
        key = f"{base}_{n}"
    taken.add(key)
    return key


def _choices(options, name):
    raw = options.get("choices") if isinstance(options, dict) else options
    if not isinstance(raw, list) or not raw or len(raw) > MAX_CHOICES:
        raise ValueError(f"column {name!r}: select columns need 1 to {MAX_CHOICES} options")
    out = []
    for i, c in enumerate(raw):
        label, value, color = (c, None, None) if isinstance(c, str) else (c.get("label"), c.get("value"), c.get("color"))
        need_text(label, f"column {name!r} option label")
        if color is not None:
            _one_of(color, COLORS, "option color")
        out.append({"value": value or _slug(label) or f"option_{i + 1}", "label": label, "color": color or COLORS[i % len(COLORS)]})
    if len({c["value"] for c in out}) != len(out):
        raise ValueError(f"column {name!r}: option values must be unique")
    return out


def _column_schema(columns):
    if len(columns) > MAX_LIST_COLUMNS:
        raise ValueError(f"a list holds at most {MAX_LIST_COLUMNS} columns, got {len(columns)}")
    taken, out = set(), []
    for i, col in enumerate(columns, 1):
        name = need_text(col.get("name"), f"column {i} name")
        type_ = _one_of(col.get("type"), COLUMN_TYPES, f"column {name!r} type")
        entry = {"key": _unique_key(name, taken, f"column_{i}"), "name": name, "type": "select" if type_ == "multi_select" else type_}
        if type_ in ("select", "multi_select"):
            entry["options"] = {"choices": _choices(col.get("options"), name), "format": "multi_select" if type_ == "multi_select" else "single_select"}
        out.append(entry)
    first_text = next((c for c in out if c["type"] == "text"), None)
    if first_text:
        first_text["is_primary_column"] = True
    else:
        if len(out) >= MAX_LIST_COLUMNS:
            raise ValueError(f"a list holds at most {MAX_LIST_COLUMNS} columns including its primary column")
        out.insert(0, {"key": _unique_key("task", taken, "task"), "name": "Task", "type": "text", "is_primary_column": True})
    return out


def slack_create_list(name, description=None, columns=None, todo_mode=False):
    payload = {"name": need_text(name, "name"), "todo_mode": True if todo_mode else None,
               "description_blocks": _rich_text(description) if description else None,
               "schema": _column_schema(columns) if columns else None}
    made = api("slackLists.create", payload)
    return {"list_id": made["list_id"], "name": name, "url": file_permalink(made["list_id"]),
            "columns": [{"key": c["key"], "name": c["name"], "type": c["type"]} for c in made["list_metadata"]["schema"]]}


def slack_update_list(list_id, name=None, description=None, todo_mode=None):
    changes = {"name": name if name is None else need_text(name, "name"), "description_blocks": _rich_text(description) if description else ([] if description == "" else None),
               "todo_mode": todo_mode}
    updated = [k for k, v in changes.items() if v is not None]
    if not updated:
        raise ValueError("pass at least one of name, description, todo_mode")
    api("slackLists.update", {"id": list_id, **changes})
    return {"list_id": list_id, "url": file_permalink(list_id), "updated": [k.replace("_blocks", "") for k in updated]}


# --- slack_read_list ----------------------------------------------------------

# the item field key that holds each column type's value; None marks columns Slack fills in itself
FIELD_KEYS = {"text": "rich_text", "rich_text": "rich_text", "number": "number", "currency": "number", "select": "select", "date": "date",
              "user": "user", "channel": "channel", "checkbox": "checkbox", "email": "email", "phone": "phone", "rating": "rating",
              "attachment": "attachment", "link": "link", "message": "message", "todo_completed": "checkbox", "todo_assignee": "user",
              "todo_due_date": "date", "created_by": None, "last_edited_by": None, "created_time": None, "last_edited_time": None}
STAMPED_TYPES = {"created_by", "last_edited_by", "created_time", "last_edited_time"}


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _cell_text(field, col):
    """One cell as text: markdown for rich text, option labels for selects, <@U...> and <#C...> for people and channels."""
    if not field:
        return ""
    kind = FIELD_KEYS.get(col["type"])
    if kind == "rich_text":
        return _rich_md(field.get("rich_text") or []) or field.get("text") or ""
    if col["type"] in ("created_time", "last_edited_time"):
        stamp = _first(field.get("timestamp"))
        return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d %H:%M") if stamp else ""
    if col["type"] in ("created_by", "last_edited_by"):
        return ", ".join(f"<@{u}>" for u in field.get("user") or [])
    values = field.get(kind) if kind else None
    if kind == "checkbox":
        return "true" if _first(values) else "false"
    if values is None:
        return "" if field.get("value") is None else str(field["value"])
    if kind == "select":
        labels = {c["value"]: c["label"] for c in (col.get("options") or {}).get("choices", [])}
        return ", ".join(labels.get(v, v) for v in values)
    if kind in ("user", "channel"):
        return ", ".join(f"<{'@' if kind == 'user' else '#'}{v}>" for v in values)
    if kind == "link":
        return ", ".join(f"[{v['displayName']}]({v['originalUrl']})" if v.get("displayName") and v["displayName"] != v.get("originalUrl")
                         else v.get("originalUrl", "") for v in values)
    return ", ".join(str(v.get("value") if isinstance(v, dict) else v) for v in values)


def _row(item, schema_):
    """Column name to cell text for one record; empty cells are left out."""
    fields = {f.get("column_id") or f.get("key"): f for f in item.get("fields", [])}
    row = {c["name"]: _cell_text(fields.get(c["id"]), c) for c in schema_}
    return {k: v for k, v in row.items() if v}


def _table(items, schema_, fmt):
    subtasks = any(i.get("parent_record_id") for i in items)
    header = ["Record ID"] + (["Parent ID"] if subtasks else []) + [c["name"] for c in schema_]
    rows = []
    for item in items:
        fields = {f.get("column_id") or f.get("key"): f for f in item.get("fields", [])}
        rows.append([item["id"]] + ([item.get("parent_record_id") or ""] if subtasks else []) + [_cell_text(fields.get(c["id"]), c) for c in schema_])
    if fmt == "csv":
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows([header] + rows)
        return out.getvalue()
    esc = lambda text: text.replace("|", "\\|").replace("\n", "<br>")  # noqa: E731
    lines = ["| " + " | ".join(esc(c) for c in cells) + " |" for cells in [header] + rows]
    return "\n".join([lines[0], "|" + "---|" * len(header)] + lines[1:])


def slack_read_list(list_id=None, list_title=None, format="markdown", limit=READ_LIMIT, cursor=None, schema_only=False, detailed=False):
    _one_of(format, ("markdown", "csv"), "format")
    lid = _resolve_list(list_id, list_title, "list_title")
    resp = _read_list(lid, limit=1 if schema_only else min(max(limit or READ_LIMIT, 1), READ_LIMIT), cursor=cursor)
    list_obj, schema_ = resp.get("list") or {}, _schema(resp.get("list") or {})
    out = {"list_id": lid, "title": list_obj.get("title"), "url": list_obj.get("permalink"),
           "columns": [{"key": c["key"], "name": c["name"], "type": c["type"]} for c in schema_]}
    description = _rich_md((list_obj.get("list_metadata") or {}).get("description_blocks") or [])
    if description:
        out["description"] = description
    if not schema_only:
        items = resp.get("items", [])
        out.update({"format": format, "count": len(items), "content": _table(items, schema_, format)})
        if detailed:
            out["items"] = items
        if resp.get("response_metadata", {}).get("next_cursor"):
            out["next_cursor"] = resp["response_metadata"]["next_cursor"]
    return out


# --- slack_add_list_record, slack_update_list_record --------------------------

USER_REF = re.compile(r"^<@([UW][A-Z0-9]+)(?:\|[^>]*)?>$")
CHANNEL_REF = re.compile(r"^<#(C[A-Z0-9]+)(?:\|[^>]*)?>$")
CLEAR = (None, "", [])


def _many(value):
    return value if isinstance(value, list) else [value]


def _ref(pattern, value):
    m = pattern.match(need_text(value, "user or channel ID"))
    return m.group(1) if m else value


def _number(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{what} needs a number, got {value!r}")
    try:
        number = value if not isinstance(value, str) else float(value)
        if not math.isfinite(number):
            raise ValueError(f"{what} needs a finite number, got {value!r}")
        return number
    except ValueError:
        raise ValueError(f"{what} needs a number, got {value!r}") from None


def _link(value, what):
    url, text = (value.get("url"), value.get("text")) if isinstance(value, dict) else (value, None)
    if not isinstance(url, str) or not re.match(r"^https?://", url):
        raise ValueError(f"{what} needs an http:// or https:// URL or {{url, text}}, got {value!r}")
    return {"original_url": url, "display_name": text or url}


def _option(col, value):
    choices = (col.get("options") or {}).get("choices", [])
    by_name = {}
    for c in choices:
        by_name[c["value"].lower()] = by_name[c["label"].lower()] = c["value"]
    if not isinstance(value, str) or value.lower() not in by_name:
        raise ValueError(f"column {col['name']!r}: {value!r} is not an option; options are {', '.join(c['label'] for c in choices)}")
    return by_name[value.lower()]


def _cell(col, value):
    """The typed cell payload (without column_id) that sets col to value; None, "" and [] clear it."""
    if col["type"] in STAMPED_TYPES:
        raise ValueError(f"column {col['name']!r} is filled in by Slack and cannot be set")
    kind = FIELD_KEYS.get(col["type"])
    if kind is None:
        raise ValueError(f"column {col['name']!r} has type {col['type']}, which this tool cannot write")
    what = f"column {col['name']!r}"
    if value in CLEAR:
        return {kind: False if kind == "checkbox" else []}
    if kind == "rich_text":
        return {kind: _rich_text(need_text(str(value), what))}
    if kind == "checkbox":
        if isinstance(value, str) and value.lower() in ("true", "false"):
            value = value.lower() == "true"
        if not isinstance(value, bool):
            raise ValueError(f"{what} needs true or false, got {value!r}")
        return {kind: value}
    values = _many(value)
    if kind == "number":
        return {kind: [_number(v, what) for v in values]}
    if kind == "select":
        if len(values) > 1 and (col.get("options") or {}).get("format") != "multi_select":
            raise ValueError(f"{what} takes a single option, got {len(values)}")
        return {kind: [_option(col, v) for v in values]}
    if kind == "date":
        return {kind: [_day(v, what) for v in values]}
    if kind == "user":
        return {kind: [_ref(USER_REF, v) for v in values]}
    if kind == "channel":
        return {kind: [_ref(CHANNEL_REF, v) for v in values]}
    if kind == "rating":
        if any(isinstance(v, bool) or not isinstance(v, int) for v in values):
            raise ValueError(f"{what} needs an integer, got {value!r}")
        return {kind: values}
    if kind == "link":
        return {kind: [_link(v, what) for v in values]}
    return {kind: [need_text(v, what) for v in values]}  # email, phone, attachment (file IDs), message (permalinks)


def _cells(schema_, values):
    """Typed cells for {column name or key: value}; each name must match one column, case-insensitively, and no column may repeat."""
    if not isinstance(values, dict) or not values:
        raise ValueError("pass a non-empty object of column name or key to value")
    by_key = {c["key"]: c for c in schema_}
    by_name = {}
    for c in schema_:
        by_name.setdefault(c["name"].lower(), []).append(c)
    picked, missing, ambiguous, repeated = {}, [], [], []
    for name, value in values.items():
        matches = [by_key[name]] if name in by_key else by_name.get(name.lower(), [])
        if len(matches) > 1:
            ambiguous.append(name)
        elif not matches:
            missing.append(name)
        elif matches[0]["id"] in picked:
            repeated.append(name)
        else:
            picked[matches[0]["id"]] = (matches[0], value)
    for names, why in ((missing, "column names not found"), (ambiguous, "ambiguous column names (use the column key)"),
                       (repeated, "columns named twice")):
        if names:
            raise ValueError(f"{why}: {', '.join(names)}; columns are {', '.join(c['name'] + ' (' + c['key'] + ')' for c in schema_)}")
    return [{"column_id": col["id"], **_cell(col, value)} for col, value in picked.values()]


def _list_columns(list_id):
    return _schema(_read_list(list_id, limit=1).get("list") or {})


def slack_add_list_record(list_id, columns, parent_record_id=None):
    schema_ = _list_columns(list_id)
    fields = _cells(schema_, columns)
    item = api("slackLists.items.create", {"list_id": list_id, "initial_fields": fields, "parent_item_id": parent_record_id})["item"]
    return {"list_id": list_id, "record_id": item["id"], "record": _row(item, schema_)}


def slack_update_list_record(list_id, record_id, updated_columns):
    need_text(record_id, "record_id")
    schema_ = _list_columns(list_id)
    cells = [dict(c, row_id=record_id) for c in _cells(schema_, updated_columns)]
    api("slackLists.items.update", {"list_id": list_id, "cells": cells})
    item = api("slackLists.items.info", {"list_id": list_id, "id": record_id})["record"]
    return {"list_id": list_id, "record_id": record_id, "record": _row(item, schema_)}


# --- list record comments (slackLists.items.comments.*, not in Slack's public method docs) ---

def _comment_text(text):
    need_text(text, "comment_text")
    if len(text) > COMMENT_LIMIT:
        raise ValueError(f"comment_text is {len(text)} characters; the limit is {COMMENT_LIMIT}")
    return text


def _comment(c):
    return {"comment_ts": c["ts"], "user_id": c.get("user_id"), "text": c.get("text")}


def slack_add_list_comment(list_id, record_id, comment_text):
    resp = api("slackLists.items.comments.add", {"list_id": list_id, "item_id": need_text(record_id, "record_id"), "text": _comment_text(comment_text)})
    return {"list_id": list_id, "record_id": record_id, "comment_ts": resp["comment"]["ts"]}


def slack_update_list_comment(list_id, record_id, comment_ts, comment_text):
    resp = api("slackLists.items.comments.update", {"list_id": list_id, "item_id": need_text(record_id, "record_id"),
                                                    "ts": need_text(comment_ts, "comment_ts"), "text": _comment_text(comment_text)})
    return {"list_id": list_id, "record_id": record_id, "comment_ts": resp["comment"]["ts"]}


def slack_read_list_comments(list_id, record_id, cursor=None):
    resp = api("slackLists.items.comments.list", {"list_id": list_id, "item_id": need_text(record_id, "record_id"), "cursor": cursor})
    out = {"list_id": list_id, "record_id": record_id, "comments": [_comment(c) for c in resp.get("comments", [])]}
    if resp.get("response_metadata", {}).get("next_cursor"):
        out["next_cursor"] = resp["response_metadata"]["next_cursor"]
    return out


# --- registry -----------------------------------------------------------------

VALUE_FORMATS = ("Values by column type: text as markdown ([text](url), <@U...>, <#C...>); number; select as an option label or value "
                 "(an array for multi_select); date as YYYY-MM-DD; user and channel as IDs (arrays allowed); checkbox as true or false; "
                 "rating as an integer; link as a URL or {url, text}; email, phone, attachment (file IDs) and message (permalinks) as strings.")
COLUMN = schema({"name": S, "type": {"type": "string", "enum": list(COLUMN_TYPES)},
                 "options": {"description": "select and multi_select only: array of labels, array of {label, value, color} or {choices: [...]}"}},
                ["name", "type"])

TOOLS = {
    "slack_list_items": (slack_list_items,
                         "Slack Lists records and sharing by column ID. list/info: read items; create: initial_fields [{column_id, rich_text|text|select|user|date|"
                         "number|checkbox...}]; update: cells [{row_id, column_id, <value>}]; delete/delete_multiple remove items; "
                         "download_start then download_get (job_id) export csv|json; access_set/access_delete share the list. "
                         "slack_read_list and slack_add_list_record take column names instead. Records are compacted (the rich_text copy of a cell is dropped); "
                         "detailed=true returns the raw records.",
                         schema({"action": action_enum(*LISTS), "list_id": LIST_ID, "id": {"type": "string", "description": "Item ID (Rec...)"},
                                 "ids": IDS, "limit": I, "cursor": S, "archived": B, "initial_fields": OBJ_LIST, "cells": OBJ_LIST,
                                 "parent_item_id": S, "duplicated_item_id": S,
                                 "format": {"type": "string", "enum": ["csv", "json"]}, "job_id": S, "include_archived": B,
                                 "include_threads": B, "include_attachments": B, "access_level": ACCESS,
                                 "channel_ids": IDS, "user_ids": IDS, "detailed": DETAILED}, ["action"])),
    "slack_task_board": (slack_task_board,
                         "A todo board on a Slack List (nothing stored locally: pass list_id or list_name). create_board makes the list "
                         "(Task, Status todo|doing|done|snoozed, Due, Area from the areas you give or work|personal|other, Link, Notes). add: title "
                         "(+status, area, due YYYY-MM-DD, link, link_title, notes). update/complete/delete take item_id (Rec...). list filters by "
                         "status and area (string or array), due_before/due_after (YYYY-MM-DD) and overdue, sorted by due date.",
                         schema({"action": action_enum(*BOARD_ACTIONS), "list_id": LIST_ID,
                                 "list_name": S, "name": {"type": "string", "description": "create_board: list name"},
                                 "areas": {"type": "array", "items": S, "description": "create_board: the Area choices (default work, personal, other)"},
                                 "item_id": {"type": "string", "description": "Task ID (Rec...)"}, "title": S,
                                 "status": {"oneOf": [{"type": "string", "enum": list(BOARD_STATUSES)},
                                                      {"type": "array", "items": {"type": "string", "enum": list(BOARD_STATUSES)}}]},
                                 "area": {"oneOf": [S, {"type": "array", "items": S}], "description": "One of the board's areas (an array filters list)"},
                                 "due": {"type": "string", "description": "YYYY-MM-DD; empty string clears the due date"}, "link": S, "link_title": S, "notes": S,
                                 "due_before": S, "due_after": S, "overdue": B}, ["action"])),
    "slack_create_list": (slack_create_list,
                          "Create a Slack List and return its id and url. columns are created in order with keys made from their names; the first text "
                          "column is the primary column, and a Task text column is added first when there is none. With no columns the list has one "
                          "Name column. todo_mode adds Completed, Assignee and Due Date columns. Use a list instead of a canvas for items that share "
                          "the same fields. Needs a paid Slack plan.",
                          schema({"name": S, "description": S, "columns": {"type": "array", "items": COLUMN, "description": f"Up to {MAX_LIST_COLUMNS}"},
                                  "todo_mode": B}, ["name"])),
    "slack_update_list": (slack_update_list,
                          "Rename a list, set its description, or switch todo_mode. Slack's Web API has no call to add, change or delete columns, "
                          "so those need a new list from slack_create_list.",
                          schema({"list_id": LIST_ID, "name": S, "description": S, "todo_mode": B}, ["list_id"])),
    "slack_read_list": (slack_read_list,
                        "Read a list as a markdown table or CSV with column names as headers and a Record ID column to pass to slack_update_list_record. "
                        "Pass list_id, or list_title for an exact (case-insensitive) title match. schema_only returns just the columns. "
                        f"Pages of up to {READ_LIMIT} records; pass next_cursor back as cursor for the next page. detailed=true adds the raw records.",
                        schema({"list_id": LIST_ID, "list_title": S, "format": {"type": "string", "enum": ["markdown", "csv"]},
                                "limit": {"type": "integer", "description": f"Records per page, max {READ_LIMIT}"}, "cursor": S,
                                "schema_only": B, "detailed": DETAILED})),
    "slack_add_list_record": (slack_add_list_record,
                              "Add a record to a list from {column name or key: value}. Names match case-insensitively; no record is created if any "
                              f"name or value is wrong. parent_record_id adds a subtask. {VALUE_FORMATS}",
                              schema({"list_id": LIST_ID, "columns": {"type": "object", "description": "Column name or key to value"},
                                      "parent_record_id": RECORD_ID}, ["list_id", "columns"])),
    "slack_update_list_record": (slack_update_list_record,
                                 "Update a list record from {column name or key: value}; other columns keep their values. null, \"\" or [] clears a "
                                 f"cell. {VALUE_FORMATS}",
                                 schema({"list_id": LIST_ID, "record_id": RECORD_ID,
                                         "updated_columns": {"type": "object", "description": "Column name or key to new value"}},
                                        ["list_id", "record_id", "updated_columns"])),
    "slack_add_list_comment": (slack_add_list_comment,
                               "Comment on a list record as the authenticated user (1 to 4000 characters). Comments cannot be deleted. "
                               "Uses a Slack method that is not in the public docs.",
                               schema({"list_id": LIST_ID, "record_id": RECORD_ID, "comment_text": S}, ["list_id", "record_id", "comment_text"])),
    "slack_update_list_comment": (slack_update_list_comment,
                                  "Replace the text of a comment the authenticated user wrote on a list record; comment_ts comes from "
                                  "slack_read_list_comments or slack_add_list_comment.",
                                  schema({"list_id": LIST_ID, "record_id": RECORD_ID,
                                          "comment_ts": {"type": "string", "description": "Comment timestamp, e.g. 1712345678.123456"},
                                          "comment_text": S}, ["list_id", "record_id", "comment_ts", "comment_text"])),
    "slack_read_list_comments": (slack_read_list_comments,
                                 "Read the comments on one list record: comment_ts, user_id and text. Pass next_cursor back as cursor for more.",
                                 schema({"list_id": LIST_ID, "record_id": RECORD_ID, "cursor": S}, ["list_id", "record_id"])),
}
READ_ONLY = {"slack_read_list", "slack_read_list_comments"}
DESTRUCTIVE = {"slack_list_items", "slack_task_board", "slack_update_list", "slack_update_list_record", "slack_update_list_comment"}
