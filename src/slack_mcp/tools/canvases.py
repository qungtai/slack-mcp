"""canvas tools: read, create and edit canvases, canvas admin, and long-form reports built from structured sections."""
import os
import re

from ..guard import preflight_write
from ..webapi import B, S, action_enum, api, schema
from .content import file_permalink, need_text
from .files import upload_unshared
from .messages import IMAGE_TYPES
from .people import IDS, call

TOOLSET = "canvases"

ACCESS = {"type": "string", "enum": ["read", "write", "owner"]}
CANVAS_ID = {"type": "string", "description": "Canvas file ID (F...)"}
CHANNEL_ID = {"type": "string", "description": "Channel ID (C...)"}
CANVAS_MARKDOWN_LIMIT = 1_048_576
CANVAS_TABLE_CELLS = 300
CANVAS_TITLE_LIMIT = 255
MAX_COLUMNS = 3
MAX_EDITS = 100

# --- slack_canvas_admin -------------------------------------------------------

CANVAS = {
    "access_set": ("canvases.access.set", ("canvas_id", "access_level"), ("channel_ids", "user_ids"), False),
    "access_delete": ("canvases.access.delete", ("canvas_id",), ("channel_ids", "user_ids"), False),
    "sections_lookup": ("canvases.sections.lookup", ("canvas_id", "criteria"), (), False),
    "delete": ("canvases.delete", ("canvas_id",), (), False),
    "channel_canvas_create": ("conversations.canvases.create", ("channel_id",), ("document_content", "title"), False),
}


def slack_canvas_admin(action, section_types=None, contains_text=None, markdown=None, **args):
    if action == "sections_lookup":
        criteria = {k: v for k, v in (("section_types", section_types), ("contains_text", contains_text)) if v}
        args["criteria"] = criteria
    elif section_types or contains_text:
        raise ValueError(f"slack_canvas_admin {action} does not take: section_types, contains_text")
    if markdown:
        if action != "channel_canvas_create":
            raise ValueError(f"slack_canvas_admin {action} does not take: markdown")
        args["document_content"] = {"type": "markdown", "markdown": markdown}
    return call("slack_canvas_admin", action, CANVAS, args)


# --- slack_read_canvas, slack_create_canvas, slack_update_canvas ----------------

HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
# canvases.edit takes one change per call; append and prepend map to a section-relative or a whole-canvas operation
EDIT_TYPES = {"append": ("insert_after", "insert_at_end"), "prepend": ("insert_before", "insert_at_start"),
              "replace": ("replace", None), "delete": ("delete", None)}


def _title(title):
    need_text(title, "title")
    if len(title) > CANVAS_TITLE_LIMIT:
        raise ValueError(f"title is {len(title)} characters; the limit is {CANVAS_TITLE_LIMIT}")
    return title


def _document(markdown, what):
    need_text(markdown, what)
    if len(markdown) > CANVAS_MARKDOWN_LIMIT:
        raise ValueError(f"{what} is {len(markdown)} characters; the limit is {CANVAS_MARKDOWN_LIMIT}")
    return {"type": "markdown", "markdown": markdown}


def _headings(markdown):
    """Heading lines (#, ## and ###) outside code fences, in document order."""
    found, fenced = [], False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (m := HEADING.match(line)):
            found.append({"level": len(m.group(1)), "heading": m.group(2)})
    return found


def slack_read_canvas(canvas_id):
    content = api("canvases.getContent", {"canvas_id": canvas_id})["content"]
    info = api("files.info", {"file": canvas_id}, get=True)["file"]
    ids = [s["id"] for s in api("canvases.sections.lookup", {"canvas_id": canvas_id, "criteria": {"section_types": ["any_header"]}})["sections"]]
    title = info.get("title") or ""
    if title and content.startswith(f"# {title}"):
        content = content[len(f"# {title}"):].lstrip("\n")
    headings = _headings(content)
    if len(headings) != len(ids):  # headings inside unusual blocks: keep the ids, drop the labels rather than guess
        headings = [{} for _ in ids]
    return {"canvas_id": canvas_id, "title": title, "url": info.get("permalink"), "content": content,
            "sections": [{"section_id": i, **h} for i, h in zip(ids, headings)]}


def slack_create_canvas(title, content):
    made = api("canvases.create", {"title": _title(title), "document_content": _document(content, "content")})
    return {"canvas_id": made["canvas_id"], "url": file_permalink(made["canvas_id"])}


def _edit_change(i, op):
    unknown = sorted(set(op) - {"edit_type", "section_id", "content"})
    if unknown:
        raise ValueError(f"edit {i}: unknown keys {', '.join(unknown)}")
    edit_type, section_id = op.get("edit_type"), op.get("section_id")
    if edit_type not in EDIT_TYPES:
        raise ValueError(f"edit {i}: edit_type must be one of {', '.join(EDIT_TYPES)}, got {edit_type!r}")
    if edit_type in ("replace", "delete"):
        need_text(section_id, f"edit {i} {edit_type} section_id")
    if edit_type == "delete":
        return {"operation": "delete", "section_id": section_id}
    relative, at_edge = EDIT_TYPES[edit_type]
    change = {"operation": relative if section_id else at_edge, "document_content": _document(op.get("content"), f"edit {i} content")}
    if section_id:
        change["section_id"] = section_id
    return change


def slack_update_canvas(canvas_id, sections=None, title=None, action=None, content=None, section_id=None):
    if action or content or section_id:
        if sections:
            raise ValueError("pass sections or the single-edit action, content and section_id, not both")
        sections = [{"edit_type": action, "content": content, "section_id": section_id}]
    sections = sections or []
    if len(sections) > MAX_EDITS:
        raise ValueError(f"at most {MAX_EDITS} edits per call, got {len(sections)}")
    changes = [_edit_change(i, op) for i, op in enumerate(sections, 1)]
    if title is not None:
        changes.append({"operation": "rename", "title_content": {"type": "markdown", "markdown": _title(title)}})
    if not changes:
        raise ValueError("pass sections or title")
    for done, change in enumerate(changes):
        try:
            api("canvases.edit", {"canvas_id": canvas_id, "changes": [change]})
        except RuntimeError as e:
            raise RuntimeError(f"{e} (edit {done + 1} of {len(changes)}; the {done} before it were applied)") from e
    return {"canvas_id": canvas_id, "url": file_permalink(canvas_id), "applied": len(changes)}


# --- slack_canvas_report ------------------------------------------------------

SECTION_KEYS = {"heading", "level", "divider", "callout", "markdown", "columns", "checklist", "table", "images"}
TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$", re.M)
DEEP_HEADING = re.compile(r"^#{4,}\s", re.M)
LEADING_MARKUP = re.compile(r"^((#{1,6}|-|\+|\*|\d+\.)(?=\s|$)|>|:::)")


def _check_markdown(md, what, nested=False):
    if DEEP_HEADING.search(md):
        raise ValueError(f"{what}: canvases only support headings #, ## and ###")
    if nested and (TABLE_LINE.search(md) or "{.callout}" in md or "{.layout}" in md):
        raise ValueError(f"{what}: tables, callouts and layouts cannot sit inside a callout or column")
    return md.strip("\n")


def _number_text(v):
    if isinstance(v, int):
        return f"{v:,}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def _md_cell(cell):
    """Table cell as canvas markdown: pipes escaped, newlines as <br>, leading markup neutralised."""
    if cell is None:
        return ""
    url = None
    if isinstance(cell, dict):
        url, cell = cell.get("url"), cell.get("text", cell.get("value"))
    if isinstance(cell, bool) or cell is None:
        text = "" if cell is None else str(cell).lower()
    elif isinstance(cell, (int, float)):
        text = _number_text(cell)
    else:
        text = str(cell)
    text = text.replace("|", "\\|").replace("\r", "").replace("\n", "<br>")
    text = LEADING_MARKUP.sub(lambda m: "\\" + m.group(0), text, count=1)
    return f"[{text}]({url})" if url and text else text


def _is_number(cell):
    if isinstance(cell, dict):
        cell = cell.get("value", cell.get("text"))
    return isinstance(cell, (int, float)) and not isinstance(cell, bool)


def canvas_table(header, rows, caption=None, align=None):
    """Markdown tables for a canvas, split into chunks of at most 300 cells with the header repeated."""
    if not header or not isinstance(header, list):
        raise ValueError("table header must be a non-empty list")
    cols = len(header)
    if cols > CANVAS_TABLE_CELLS - 1:
        raise ValueError(f"table has {cols} columns; a canvas table holds at most {CANVAS_TABLE_CELLS} cells")
    for i, row in enumerate(rows):
        if len(row) != cols:
            raise ValueError(f"table row {i + 1} has {len(row)} cells, header has {cols}")
    if align is not None and (len(align) != cols or any(a not in ("left", "center", "right") for a in align)):
        raise ValueError("table align must list left|center|right for every column")
    marks = {"left": ":---", "center": ":---:", "right": "---:"}
    if align is None:
        align = ["right" if rows and all(_is_number(r[c]) for r in rows if r[c] is not None) and any(r[c] is not None for r in rows)
                 else "left" for c in range(cols)]
    head = "| " + " | ".join(_md_cell(h) for h in header) + " |\n|" + "|".join(marks[a] for a in align) + "|"
    per_chunk = CANVAS_TABLE_CELLS // cols - 1
    if rows and per_chunk < 1:
        raise ValueError("table is too wide to fit a header and row within the cell limit")
    chunks = [rows[i:i + per_chunk] for i in range(0, len(rows), per_chunk)] or [[]]
    out = []
    for n, chunk in enumerate(chunks):
        lines = [head] + ["| " + " | ".join(_md_cell(c) for c in row) + " |" for row in chunk]
        label = caption if n == 0 else f"{caption or 'Table'} (continued)"
        out.append((f"_{label}_\n\n" if label else "") + "\n".join(lines))
    return out


def _image_ref(img):
    path = img.get("path") if isinstance(img, dict) else img
    alt = (img.get("alt") if isinstance(img, dict) else None) or os.path.splitext(os.path.basename(path or ""))[0]
    path = os.path.expanduser(need_text(path, "image path"))
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if os.path.splitext(path)[1].lower() not in IMAGE_TYPES:
        raise ValueError(f"canvas images must be {', '.join(IMAGE_TYPES)}, got {os.path.basename(path)}")
    return path, alt


def _checklist(items):
    lines = []
    for item in items:
        text, done = (item.get("text"), item.get("done")) if isinstance(item, dict) else (item, False)
        lines.append(f"- [{'x' if done else ' '}] {need_text(text, 'checklist item').strip()}")
    return "\n".join(lines)


def _report_section(i, sec, image_url):
    unknown = sorted(set(sec) - SECTION_KEYS)
    if unknown:
        raise ValueError(f"section {i}: unknown keys {', '.join(unknown)}")
    where, parts = f"section {i}", []
    if sec.get("divider"):
        parts.append("---")
    if sec.get("heading"):
        level = sec.get("level", 2)
        if level not in (1, 2, 3):
            raise ValueError(f"{where}: level must be 1, 2 or 3")
        parts.append(f"{'#' * level} {need_text(sec['heading'], 'heading').strip()}")
    if sec.get("callout"):
        parts.append("::: {.callout}\n" + _check_markdown(need_text(sec["callout"], "callout"), f"{where} callout", nested=True) + "\n:::")
    if sec.get("markdown"):
        parts.append(_check_markdown(sec["markdown"], f"{where} markdown"))
    if sec.get("columns"):
        cols = sec["columns"]
        if not 2 <= len(cols) <= MAX_COLUMNS:
            raise ValueError(f"{where}: columns takes 2 to {MAX_COLUMNS} markdown strings")
        body = "\n".join("::: {.column}\n" + _check_markdown(need_text(c, "column"), f"{where} column", nested=True) + "\n:::" for c in cols)
        parts.append("::: {.layout}\n" + body + "\n:::")
    if sec.get("checklist"):
        parts.append(_checklist(sec["checklist"]))
    if sec.get("table"):
        t = sec["table"]
        parts += canvas_table(t.get("header"), t.get("rows", []), t.get("caption"), t.get("align"))
    for img in sec.get("images") or []:
        path, alt = _image_ref(img)
        parts.append(f"![{alt}]({image_url(path)})")
    if not parts:
        raise ValueError(f"{where} is empty")
    return "\n\n".join(parts)


def report_markdown(sections, image_url):
    if not isinstance(sections, list) or not sections:
        raise ValueError("sections must be a non-empty list")
    md = "\n\n".join(_report_section(i, sec, image_url) for i, sec in enumerate(sections, 1))
    if len(md) > CANVAS_MARKDOWN_LIMIT:
        raise ValueError(f"canvas markdown is {len(md)} characters; the limit is {CANVAS_MARKDOWN_LIMIT}")
    return md


def slack_canvas_report(title, sections, channel_id=None, channel_as="link"):
    _title(title)
    if channel_as not in ("link", "channel_canvas"):
        raise ValueError("channel_as must be link or channel_canvas")
    if channel_as == "channel_canvas" and not channel_id:
        raise ValueError("channel_as=channel_canvas needs channel_id")
    report_markdown(sections, lambda path: "https://files.invalid/" + os.path.basename(path))  # validate everything before any upload
    if channel_id:
        preflight_write(channel_id, "conversations.canvases.create" if channel_as == "channel_canvas" else "chat.postMessage")
    uploads = {}
    canvas_id = None

    def image_url(path):
        if path not in uploads:
            uploads[path] = upload_unshared(path)
        return uploads[path]["permalink"]

    try:
        doc = {"type": "markdown", "markdown": report_markdown(sections, image_url)}
        if channel_id and channel_as == "channel_canvas":
            canvas_id = api("conversations.canvases.create", {"channel_id": channel_id, "title": title, "document_content": doc})["canvas_id"]
        else:
            canvas_id = api("canvases.create", {"title": title, "document_content": doc})["canvas_id"]
    except Exception as error:
        cleanup_errors = []
        for upload in uploads.values():
            try:
                api("files.delete", {"file": upload["file_id"]})
            except Exception as cleanup_error:
                cleanup_errors.append(str(cleanup_error))
        if cleanup_errors:
            error.cleanup_errors = cleanup_errors
        raise

    try:
        out = {"canvas_id": canvas_id, "url": file_permalink(canvas_id), "images": len(uploads)}
        if channel_id and channel_as == "link":
            msg = api("chat.postMessage", {"channel": channel_id, "text": f"{title}: {out['url']}",
                                           "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": f":page_facing_up: *<{out['url']}|{title}>*"}}]})
            out["message_ts"] = msg["ts"]
        return out
    except Exception as error:
        raise RuntimeError(f"canvas {canvas_id} was created, but getting or sharing its link failed: {error}") from error


# --- registry -----------------------------------------------------------------

CANVAS_MARKDOWN = ("Canvas-flavored markdown: headings #, ## and ### only, lists, checklists (- [ ]), tables, code, ![](@U...) user cards, "
                   "![](#C...) channel links, ::: {.callout} blocks and ::: {.layout} with up to 3 ::: {.column}. Tables and callouts cannot go "
                   "inside columns or callouts. Start a line or table cell with \\ to write #, >, -, + or 1. literally.")
REPORT_SECTION = {"type": "object", "properties": {
    "heading": S, "level": {"type": "integer", "enum": [1, 2, 3], "description": "Heading level (default 2)"},
    "divider": {"type": "boolean", "description": "Horizontal rule before the section"},
    "callout": S, "markdown": S,
    "columns": {"type": "array", "items": S, "description": "2-3 markdown strings rendered as columns"},
    "checklist": {"type": "array", "items": {"oneOf": [S, schema({"text": S, "done": B}, ["text"])]}},
    "table": schema({"header": {"type": "array", "items": S},
                     "rows": {"type": "array", "items": {"type": "array", "items": {"description": "string, number, null, or {text, url} for a link"}}},
                     "caption": S, "align": {"type": "array", "items": {"type": "string", "enum": ["left", "center", "right"]}}},
                    ["header", "rows"]),
    "images": {"type": "array", "items": {"oneOf": [S, schema({"path": S, "alt": S}, ["path"])]}, "description": "Local image paths"}},
    "additionalProperties": False}
EDIT = schema({"edit_type": {"type": "string", "enum": list(EDIT_TYPES),
                             "description": "append/prepend add content after/before the section; replace swaps it; delete removes it"},
               "section_id": {"type": "string", "description": "Section ID from slack_read_canvas or slack_canvas_admin sections_lookup"},
               "content": {"type": "string", "description": "Canvas markdown; not needed for delete"}}, ["edit_type"])

TOOLS = {
    "slack_read_canvas": (slack_read_canvas,
                          "Read a canvas as markdown. Returns title, url, content and the section_id of every heading (with its level and text). "
                          "Heading sections hold only the heading line, not what follows it. For other sections use slack_canvas_admin "
                          "sections_lookup with section_types (list, table, callout...) or contains_text.",
                          schema({"canvas_id": CANVAS_ID}, ["canvas_id"])),
    "slack_create_canvas": (slack_create_canvas,
                            f"Create a standalone canvas owned by the authenticated user and return its url. content is {CANVAS_MARKDOWN} "
                            "Do not repeat the title in content. For tables, images or callouts built from data use slack_canvas_report.",
                            schema({"title": {"type": "string", "description": "Canvas title, max 255 characters"},
                                    "content": {"type": "string", "description": "Canvas markdown body"}}, ["title", "content"])),
    "slack_update_canvas": (slack_update_canvas,
                            "Edit a canvas. sections is a list of edits applied in order, each with edit_type, section_id and content. "
                            "append/prepend without section_id add to the end/start of the canvas. title renames the canvas. Section IDs come from "
                            "slack_read_canvas and stay valid across edits. Slack applies one edit per request, so a failure part way leaves the earlier "
                            "edits in place and says how many. action, content and section_id are the single-edit form.",
                            schema({"canvas_id": CANVAS_ID, "sections": {"type": "array", "items": EDIT, "description": f"Up to {MAX_EDITS} edits"},
                                    "title": {"type": "string", "description": "New canvas title"},
                                    "action": {"type": "string", "enum": ["append", "prepend", "replace"], "description": "Single edit: edit_type"},
                                    "content": {"type": "string", "description": "Single edit: canvas markdown"},
                                    "section_id": {"type": "string", "description": "Single edit: target section"}}, ["canvas_id"])),
    "slack_canvas_admin": (slack_canvas_admin,
                           "Canvas admin beyond create/read/update. access_set/access_delete: sharing (pass channel_ids OR user_ids, max 20, "
                           "access_level read|write|owner); sections_lookup: find section IDs by section_types (up to 3 of h1,h2,h3,any_header,list,table,"
                           "callout,flexbox,blockquote,code_block,horizontal_line...) and/or contains_text; delete: removes the canvas; "
                           "channel_canvas_create: the channel's tab canvas from markdown.",
                           schema({"action": action_enum(*CANVAS), "canvas_id": CANVAS_ID, "access_level": ACCESS,
                                   "channel_ids": IDS, "user_ids": IDS, "section_types": IDS, "contains_text": S,
                                   "channel_id": CHANNEL_ID, "title": S, "markdown": S}, ["action"])),
    "slack_canvas_report": (slack_canvas_report,
                            "Create a long-form report as a canvas in one call. Each section renders in this order: divider, heading (level 1-3), "
                            "callout, markdown (headings #-###, lists, quotes, code, ![](@U..) users, ![](#C...) channels), "
                            "columns (2-3 markdown strings side by side), checklist, table, images (local png/jpg/gif, uploaded and embedded). "
                            "Tables are split every 300 cells with the header repeated; tables and callouts cannot go inside columns or callouts. "
                            "Everything is validated before any upload. channel_id + channel_as=link posts the canvas link there; "
                            "channel_as=channel_canvas makes it the channel's canvas (fails if one exists). Returns canvas_id and url.",
                            schema({"title": S,
                                    "sections": {"type": "array", "items": REPORT_SECTION, "description": "Report body, top to bottom"},
                                    "channel_id": CHANNEL_ID, "channel_as": {"type": "string", "enum": ["link", "channel_canvas"]}},
                                   ["title", "sections"])),
}
READ_ONLY = {"slack_read_canvas"}
DESTRUCTIVE = {"slack_update_canvas", "slack_canvas_admin"}
