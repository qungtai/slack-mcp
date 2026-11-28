"""messages tools: send, schedule and update messages, rich Block Kit posts (native charts, tables, dashboards, reports), images, ephemeral and /me posts.

Contract: TOOLS = {name: (fn, description, input_schema)}.
"""
import ast
import json
import math
import os
import re
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

from ..guard import preflight_write
from ..webapi import BLOCKS, CH, TS, B, N, S, action_enum, api, schema
from .channels import dm_channel
from .files import upload_unshared

TOOLSET = "messages"

CHART_TYPES = ("pie", "bar", "line", "area")
TASK_STATUSES = ("in_progress", "complete", "error")
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".gif")
# Block types Slack accepts as container children (data_visualization, data_table, carousel, card and plan are rejected there).
CONTAINER_CHILDREN = {"actions", "context", "divider", "file", "header", "image", "input", "layout", "rich_text", "section", "table", "video"}
ACCENT_COLOR = re.compile(r"^(#[0-9a-fA-F]{6}|good|warning|danger)$")
FILE_READY_ATTEMPTS = 10
EVENT_TYPE = re.compile(r"^[A-Za-z0-9_-]+$")
# {{date:UNIX}} or {{date:UNIX:style}} in any mrkdwn text becomes a Slack date token shown in the reader's timezone.
DATE_PATTERN = re.compile(r"\{\{date:(\d{9,11})(?::(\w+))?\}\}")
DATE_FORMATS = {"short": "{date_short_pretty} {time}", "date": "{date_short_pretty}", "long": "{date_long_pretty} at {time}",
                "time": "{time}", "ago": "{ago}", "iso": "{date_num} {time}"}
MAX_REPORT_SECTIONS = 20
PLACEHOLDER_IMAGE = "https://a.slack-edge.com/80588/img/plugins/app/bot_48.png"  # stands in for uploads while validating


# --- helpers ------------------------------------------------------------------

def _text(value, limit, what):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} must be a non-empty string")
    if len(value) > limit:
        raise ValueError(f"{what} is {len(value)} chars, max {limit}: {value!r}")
    return value


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _number(value, what):
    if not _is_number(value):
        raise ValueError(f"{what} must be a number, got {value!r}")
    return value


def to_unix(when):
    s = str(when).strip()
    if s.replace(".", "", 1).isdigit():
        return int(float(s))
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def _date_format(style):
    if style not in DATE_FORMATS:
        raise ValueError(f"date style must be one of {', '.join(DATE_FORMATS)}, got {style!r}")
    return DATE_FORMATS[style]


def _date_fallback(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def date_token(when, style="short"):
    """mrkdwn date token <!date^unix^format|fallback>; Slack shows it in the reader's timezone."""
    ts = to_unix(when)
    return f"<!date^{ts}^{_date_format(style)}|{_date_fallback(ts)}>"


def rich_date(when, style="short"):
    """rich_text `date` element, the rich_text twin of date_token."""
    ts = to_unix(when)
    return {"type": "date", "timestamp": ts, "format": _date_format(style), "fallback": _date_fallback(ts)}


def expand_dates(text):
    """Replace {{date:UNIX[:style]}} markers with date tokens (styles: short, date, long, time, ago, iso)."""
    return DATE_PATTERN.sub(lambda m: date_token(m[1], m[2] or "short"), text)


def _metadata(metadata):
    if metadata is None:
        return None
    if not isinstance(metadata, dict) or not isinstance(metadata.get("event_payload"), dict):
        raise ValueError("metadata must be {event_type, event_payload: {...}}")
    if not EVENT_TYPE.match(str(metadata.get("event_type"))):
        raise ValueError(f"metadata event_type may hold letters, digits, _ and - only, got {metadata.get('event_type')!r}")
    return {"event_type": metadata["event_type"], "event_payload": metadata["event_payload"]}


def _mrkdwn(text):
    return {"type": "mrkdwn", "text": expand_dates(text)}


def _plain(text):
    return {"type": "plain_text", "text": text}


def _section(text):
    return {"type": "section", "text": _mrkdwn(text)}


def _rich_text(*elements):
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": list(elements)}]}


def _intro(text):
    return [_section(text)] if text else []


def _post_payload(channel_id, blocks, text, thread_ts=None, attachments=None, metadata=None):
    payload = {"channel": channel_id, "text": text, "blocks": blocks, "attachments": attachments, "unfurl_links": False,
               "metadata": _metadata(metadata)}
    if thread_ts:
        payload["thread_ts"] = thread_ts
    return payload


def _post(channel_id, blocks, text, thread_ts=None, attachments=None, metadata=None):
    resp = api("chat.postMessage", _post_payload(channel_id, blocks, text, thread_ts, attachments, metadata))
    return {"channel": resp["channel"], "ts": resp["ts"], "blocks": len(blocks) + sum(len(a["blocks"]) for a in attachments or [])}


# --- send / schedule / update ---------------------------------------------------

def send_message(channel_id, message=None, thread_ts=None, reply_broadcast=False, blocks=None, metadata=None,
                 markdown_text=None, parse=None, mrkdwn=None, unfurl_links=None, unfurl_media=None, attachments=None):
    if markdown_text is not None and (message is not None or blocks is not None):
        raise ValueError("markdown_text cannot be combined with message or blocks")
    if markdown_text is not None:
        _text(markdown_text, 12000, "markdown_text")
    elif not message:
        raise ValueError("message is required as notification and accessibility text")
    if parse is not None and parse not in ("none", "full"):
        raise ValueError("parse must be none or full")
    payload = {"channel": channel_id, "text": message, "blocks": blocks, "metadata": _metadata(metadata)}
    payload.update({key: value for key, value in {"markdown_text": markdown_text, "parse": parse, "mrkdwn": mrkdwn,
                   "unfurl_links": unfurl_links, "unfurl_media": unfurl_media, "attachments": attachments}.items() if value is not None})
    if thread_ts:
        payload["thread_ts"] = thread_ts
        payload["reply_broadcast"] = bool(reply_broadcast)
    resp = api("chat.postMessage", payload)
    return {"channel": resp["channel"], "ts": resp["ts"]}


def update_message(channel_id, ts, message, blocks=None, attachments=None, parse=None):
    if parse is not None and parse not in ("none", "full"):
        raise ValueError("parse must be none or full")
    payload = {"channel": channel_id, "ts": ts, "text": message, "blocks": blocks}
    if attachments is not None:
        payload["attachments"] = attachments
    if parse is not None:
        payload["parse"] = parse
    resp = api("chat.update", payload)
    return {"channel": resp["channel"], "ts": resp["ts"]}


def schedule_message(channel_id, message, post_at, thread_ts=None, blocks=None):
    payload = {"channel": channel_id, "text": message, "post_at": to_unix(post_at), "blocks": blocks}
    if thread_ts:
        payload["thread_ts"] = thread_ts
    resp = api("chat.scheduleMessage", payload)
    return {"channel": resp["channel"], "scheduled_message_id": resp["scheduled_message_id"], "post_at": resp["post_at"]}


def delete_message(channel_id, ts):
    api("chat.delete", {"channel": channel_id, "ts": ts})
    return {"channel": channel_id, "ts": ts, "deleted": True}


def list_scheduled_messages(channel_id=None, cursor=None, limit=100):
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer 1-1000")
    resp = api("chat.scheduledMessages.list", {"channel": channel_id, "cursor": cursor, "limit": limit})
    return {"messages": [{"id": m["id"], "channel": m["channel_id"], "post_at": m["post_at"], "text": m.get("text", "")}
                         for m in resp.get("scheduled_messages", [])],
            "next_cursor": resp.get("response_metadata", {}).get("next_cursor", "")}


def delete_scheduled_message(channel_id, scheduled_message_id):
    api("chat.deleteScheduledMessage", {"channel": channel_id, "scheduled_message_id": scheduled_message_id})
    return {"channel": channel_id, "scheduled_message_id": scheduled_message_id, "deleted": True}


def get_permalink(channel_id, message_ts):
    return {"permalink": api("chat.getPermalink", {"channel": channel_id, "message_ts": message_ts}, get=True)["permalink"]}


def send_message_draft(channel_id, message, thread_ts=None):
    channel = dm_channel(channel_id) if channel_id.startswith("U") else channel_id
    destination = {"channel_id": channel, "thread_ts": thread_ts}
    draft = api("drafts.create", {"client_msg_id": str(uuid.uuid4()), "destinations": [{k: v for k, v in destination.items() if v}],
                                  "blocks": [{"type": "markdown", "text": _text(message, 12_000, "message")}],
                                  "file_ids": [], "is_from_composer": False})["draft"]
    return {"draft_id": draft["id"], "channel_id": channel, "channel_link": f"https://app.slack.com/client/{draft['team_id']}/{channel}"}


# --- charts -----------------------------------------------------------------------

def _pie_chart(chart):
    segments = chart.get("segments") or []
    if not 1 <= len(segments) <= 12:
        raise ValueError(f"pie chart needs 1-12 segments, got {len(segments)}")
    out = []
    for seg in segments:
        label = _text(seg.get("label"), 20, "segment label")
        value = _number(seg.get("value"), f"segment {label!r} value")
        if value <= 0:
            raise ValueError(f"segment {label!r} value must be greater than 0, got {value}")
        out.append({"label": label, "value": value})
    return {"type": "pie", "segments": out}


def _axis_chart(chart):
    kind = chart["type"]
    categories = chart.get("categories") or []
    if not 1 <= len(categories) <= 20:
        raise ValueError(f"{kind} chart needs 1-20 categories, got {len(categories)}")
    for c in categories:
        _text(c, 20, "category label")
    if len(set(categories)) != len(categories):
        raise ValueError("category labels must be unique")
    series = chart.get("series") or []
    if not 1 <= len(series) <= 12:
        raise ValueError(f"{kind} chart needs 1-12 series, got {len(series)}")
    names = [_text(s.get("name"), 20, "series name") for s in series]
    if len(set(names)) != len(names):
        raise ValueError(f"series names must be unique, got {names}")
    out = []
    for name, s in zip(names, series):
        values = s.get("values") or []
        if len(values) != len(categories):
            raise ValueError(f"series {name!r} has {len(values)} values, expected one per category ({len(categories)})")
        out.append({"name": name, "data": [{"label": c, "value": _number(v, f"series {name!r} value")}
                                           for c, v in zip(categories, values)]})
    axis = {"categories": list(categories)}
    for key in ("x_label", "y_label"):
        if chart.get(key):
            axis[key] = _text(chart[key], 50, key)
    return {"type": kind, "series": out, "axis_config": axis}


def chart_block(chart):
    """One data_visualization block from a simple chart spec; raises ValueError naming the broken Slack limit."""
    title = _text(chart.get("title"), 50, "chart title")
    if chart.get("type") not in CHART_TYPES:
        raise ValueError(f"chart type must be one of {', '.join(CHART_TYPES)}, got {chart.get('type')!r}")
    body = _pie_chart(chart) if chart["type"] == "pie" else _axis_chart(chart)
    return {"type": "data_visualization", "title": title, "chart": body}


def chart_blocks(charts):
    if not isinstance(charts, list) or not 1 <= len(charts) <= 2:
        raise ValueError("charts must be a list of 1-2 items (Slack allows 2 charts per message)")
    return [chart_block(c) for c in charts]


def post_chart(channel_id, charts, text=None, thread_ts=None, metadata=None):
    blocks = _intro(text) + chart_blocks(charts)
    return _post(channel_id, blocks, text or charts[0]["title"], thread_ts, metadata=metadata)


# --- tables -----------------------------------------------------------------------

def _is_numeric_cell(cell):
    return _is_number(cell) or (isinstance(cell, dict) and "url" not in cell and _is_number(cell.get("value")))


def _cell(cell, numeric, empty):
    if isinstance(cell, dict) and cell.get("date"):
        return _rich_text(rich_date(cell["date"], cell.get("style", "short")))
    if isinstance(cell, dict) and cell.get("url"):
        return _rich_text({"type": "link", "url": cell["url"], "text": str(cell.get("text") or cell["url"])})
    if numeric:
        value = cell["value"] if isinstance(cell, dict) else cell
        shown = cell.get("text") if isinstance(cell, dict) else None
        return {"type": "raw_number", "value": value, "text": str(shown or value)}
    if isinstance(cell, dict):
        cell = cell.get("text")
    return {"type": "raw_text", "text": empty if cell is None or cell == "" else str(cell)}


def _cell_chars(cell):
    if cell["type"] == "rich_text":
        element = cell["elements"][0]["elements"][0]
        return len(element.get("text") or element.get("fallback", ""))
    return len(cell["text"])


def table_block(header, rows, caption=None, style="data_table", page_size=None, align=None, empty="none"):
    """A data_table (sortable, paged) or plain table block; raises ValueError naming the broken Slack limit.

    Slack rejects empty text cells, so null and "" cells show the empty placeholder (default "none")."""
    if style not in ("data_table", "simple"):
        raise ValueError(f"table style must be data_table or simple, got {style!r}")
    simple = style == "simple"
    max_rows, max_chars = (99, 10_000) if simple else (200, 20_000)
    if not isinstance(header, list) or not 1 <= len(header) <= 20:
        raise ValueError("header must be a list of 1-20 column names")
    if not isinstance(rows, list) or not 1 <= len(rows) <= max_rows:
        raise ValueError(f"rows must be a list of 1-{max_rows} rows for style {style}")
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != len(header):
            raise ValueError(f"row {i} has {len(row) if isinstance(row, list) else 'no'} cells, expected {len(header)}")
    if not simple:
        caption = _text(caption, 1000, "caption (required for data_table)")
    _text(empty, 100, "empty")
    if page_size is not None and not 1 <= page_size <= 100:
        raise ValueError(f"page_size must be 1-100, got {page_size}")
    numeric = [all(_is_numeric_cell(row[c]) for row in rows) for c in range(len(header))]
    cells = [[{"type": "raw_text", "text": _text(h, 1000, "header cell")} for h in header]]
    cells += [[_cell(v, numeric[c], empty) for c, v in enumerate(row)] for row in rows]
    chars = sum(_cell_chars(c) for row in cells for c in row)
    if chars > max_chars:
        raise ValueError(f"table has {chars} characters, max {max_chars} for style {style}; split it into several messages")
    if simple:
        block = {"type": "table", "rows": cells}
        if align:
            if len(align) > len(header) or any(a not in (None, "left", "center", "right") for a in align):
                raise ValueError("align must list left|center|right (or null) for at most one entry per column")
            block["column_settings"] = [{"align": a} if a else None for a in align]
        return block
    block = {"type": "data_table", "caption": caption, "rows": cells}
    if page_size:
        block["page_size"] = page_size
    return block


def post_table(channel_id, header, rows, caption=None, style="data_table", page_size=None, align=None, empty="none", text=None,
               thread_ts=None, metadata=None):
    block = table_block(header, rows, caption, style, page_size, align, empty)
    return _post(channel_id, _intro(text) + [block], text or caption or "Table", thread_ts, metadata=metadata)


# --- dashboard ----------------------------------------------------------------------

def _stats_block(stats, label):
    if not isinstance(stats, list) or not 1 <= len(stats) <= 15:
        raise ValueError("stats must be a list of 1-15 {value, label} items (3 per row, 5 rows)")
    sections = []
    for s in stats:
        sections.append(_section(f"*{_text(str(s.get('value', '')), 40, 'stat value')}*\n{_text(s.get('label'), 100, 'stat label')}"))
    rows = [{"items": [{"block": b} for b in sections[i:i + 3]]} for i in range(0, len(sections), 3)]
    fallback = " | ".join(f"*{s['value']}* {s['label']}" for s in stats)
    return {"type": "layout", "label": label, "rows": rows, "fallback": [_section(fallback)]}


def _card(i, card):
    out = {"type": "card", "title": _mrkdwn(f"*{_text(card.get('title'), 150, 'card title')}*")}
    if card.get("body"):
        out["body"] = _mrkdwn(_text(card["body"], 200, "card body"))
    if card.get("subtext"):
        out["subtext"] = _mrkdwn(_text(card["subtext"], 200, "card subtext"))
    if card.get("url"):
        out["actions"] = [{"type": "button", "text": _plain(_text(card.get("button_text") or "Open", 75, "button_text")),
                           "url": card["url"], "action_id": f"card_{i}"}]
    return out


def _carousel_block(cards):
    if not isinstance(cards, list) or not 1 <= len(cards) <= 10:
        raise ValueError("cards must be a list of 1-10 items")
    return {"type": "carousel", "elements": [_card(i, c) for i, c in enumerate(cards)]}


def _task(prefix, i, t):
    if t.get("status") not in TASK_STATUSES:
        raise ValueError(f"task {i} status must be one of {', '.join(TASK_STATUSES)}, got {t.get('status')!r}")
    task = {"task_id": f"{prefix}{i}", "title": _text(t.get("title"), 150, f"task {i} title"), "status": t["status"]}
    if t.get("details"):
        task["details"] = _rich_text({"type": "text", "text": t["details"]})
    if t.get("url"):
        task["sources"] = [{"type": "url", "url": t["url"], "text": t.get("link_text") or "Open"}]
    return task


def _plan_block(tasks, title):
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 50:
        raise ValueError("tasks must be a list of 1-50 items")
    return {"type": "plan", "title": _text(title, 150, "tasks_title"), "tasks": [_task("t", i, t) for i, t in enumerate(tasks, 1)]}


def _task_cards(tasks):
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 20:
        raise ValueError("task_cards must be a list of 1-20 items")
    return [{"type": "task_card", **_task("c", i, t)} for i, t in enumerate(tasks, 1)]


def _buttons_block(buttons):
    if not isinstance(buttons, list) or not 1 <= len(buttons) <= 25:
        raise ValueError("buttons must be a list of 1-25 {text, url} items")
    elements = []
    for i, b in enumerate(buttons):
        el = {"type": "button", "text": _plain(_text(b.get("text"), 75, f"button {i} text")),
              "url": _text(b.get("url"), 3000, f"button {i} url"), "action_id": f"link_{i}"}
        if b.get("style"):
            if b["style"] not in ("primary", "danger"):
                raise ValueError(f"button style must be primary or danger, got {b['style']!r}")
            el["style"] = b["style"]
        elements.append(el)
    return {"type": "actions", "elements": elements}


def _container_block(section):
    children = list(section.get("blocks") or [])
    for child in children:
        if child.get("type") not in CONTAINER_CHILDREN:
            raise ValueError(f"a {child.get('type')} block cannot go inside a collapsible container; allowed: {', '.join(sorted(CONTAINER_CHILDREN))}")
    if section.get("text"):
        children.append(_section(section["text"]))
    if section.get("table"):
        children.append(table_block(**{**section["table"], "style": "simple"}))
    if not 1 <= len(children) <= 10:
        raise ValueError("a collapsible section needs 1-10 child blocks (text, table or blocks)")
    return {"type": "container", "title": _plain(_text(section.get("title"), 150, "collapsible title")),
            "is_collapsible": True, "default_collapsed": section.get("collapsed", True), "child_blocks": children}


def _summary_text(summary):
    """A mrkdwn section body: a string as is, or a list of bullet lines."""
    if isinstance(summary, list):
        summary = "\n".join(f"• {line}" for line in summary)
    return _text(summary, 3000, "summary")


def dashboard_blocks(title=None, stats=None, charts=None, table=None, cards=None, tasks=None, tasks_title="Tasks",
                     collapsible=None, footer=None, buttons=None, markdown=None, task_cards=None, accent_color=None, summary=None):
    """Compose (blocks, attachments) in fixed order: header, summary, markdown, stats, charts, table, cards, tasks, task_cards,
    collapsible sections, buttons, footer. With accent_color the charts move into a legacy attachment with a colored
    border, which Slack renders below the other blocks."""
    if not (summary or markdown or stats or charts or table or cards or tasks or task_cards or collapsible or buttons):
        raise ValueError("dashboard needs at least one of summary, markdown, stats, charts, table, cards, tasks, task_cards, collapsible, buttons")
    if tasks and task_cards:
        raise ValueError("Slack rejects a plan block and task_card blocks in the same message; use tasks or task_cards")
    if accent_color and not (charts and ACCENT_COLOR.match(accent_color)):
        raise ValueError("accent_color needs charts and must be #RRGGBB, good, warning or danger")
    blocks, attachments = [], []
    if title:
        blocks.append({"type": "header", "text": _plain(_text(title, 150, "title"))})
    if summary:
        blocks.append(_section(_summary_text(summary)))
    if markdown:
        blocks.append({"type": "markdown", "text": _text(markdown, 12_000, "markdown")})
    if stats:
        blocks.append(_stats_block(stats, title or "Summary"))
    if charts:
        chart_list = chart_blocks(charts)
        if accent_color:
            attachments.append({"color": accent_color, "blocks": chart_list})
        else:
            blocks += chart_list
    if table:
        blocks.append(table_block(**table))
    if cards:
        blocks.append(_carousel_block(cards))
    if tasks:
        blocks.append(_plan_block(tasks, tasks_title))
    if task_cards:
        blocks += _task_cards(task_cards)
    blocks += [_container_block(s) for s in collapsible or []]
    if buttons:
        blocks.append(_buttons_block(buttons))
    if footer:
        blocks.append({"type": "context", "elements": [_mrkdwn(footer)]})
    return blocks, attachments


def post_dashboard(channel_id, title=None, stats=None, charts=None, table=None, cards=None, tasks=None, tasks_title="Tasks",
                   collapsible=None, footer=None, buttons=None, markdown=None, task_cards=None, accent_color=None, text=None,
                   thread_ts=None, metadata=None, summary=None):
    blocks, attachments = dashboard_blocks(title, stats, charts, table, cards, tasks, tasks_title, collapsible, footer,
                                           buttons, markdown, task_cards, accent_color, summary)
    return _post(channel_id, blocks, text or title or "Dashboard", thread_ts, attachments or None, metadata)


# --- validate ---------------------------------------------------------------------

def validate_blocks(blocks):
    url = "https://app.slack.com/block-kit-builder/#" + urllib.parse.quote(
        json.dumps({"blocks": blocks}, separators=(",", ":"), ensure_ascii=False), safe=":,$")
    try:
        api("blocks.validate", {"blocks": blocks})
    except RuntimeError as e:
        text = str(e)
        if "invalid_blocks" not in text:
            raise
        tail = text.split("invalid_blocks", 1)[1].strip()
        try:
            errors = ast.literal_eval(tail)
        except (ValueError, SyntaxError):
            errors = tail
        return {"valid": False, "errors": errors, "preview_url": url}
    return {"valid": True, "errors": [], "preview_url": url}


# --- image ------------------------------------------------------------------------

def _post_when_file_ready(payload):
    """Slack needs a moment to process bigger uploads and answers 'invalid slack file' until then."""
    for attempt in range(FILE_READY_ATTEMPTS):
        try:
            return api("chat.postMessage", payload)
        except RuntimeError as e:
            if "invalid slack file" not in str(e) or attempt == FILE_READY_ATTEMPTS - 1:
                raise
            time.sleep(1)


def _image_path(path):
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if os.path.splitext(path)[1].lower() not in IMAGE_TYPES:
        raise ValueError(f"image block supports {', '.join(IMAGE_TYPES)}, got {os.path.basename(path)}")
    return path


def _image_block(source, alt_text, title=None):
    block = {"type": "image", **source, "alt_text": alt_text}
    if title:
        block["title"] = _plain(title)
    return block


def post_image(channel_id, path, alt_text=None, title=None, text=None, thread_ts=None):
    path = _image_path(path)
    preflight_write(channel_id)
    file_id = upload_unshared(path)["file_id"]
    block = _image_block({"slack_file": {"id": file_id}}, alt_text or title or os.path.basename(path), title)
    blocks = _intro(text) + [block]
    payload = {"channel": channel_id, "text": text or title or block["alt_text"], "blocks": blocks}
    if thread_ts:
        payload["thread_ts"] = thread_ts
    resp = _post_when_file_ready(payload)
    return {"channel": resp["channel"], "ts": resp["ts"], "file_id": file_id}


# --- report -----------------------------------------------------------------------

def _report_images(images):
    """Normalise a section's images (path or {path, alt_text, title}) and check the files exist."""
    out = []
    for img in images or []:
        spec = {"path": img} if isinstance(img, str) else dict(img)
        spec["path"] = _image_path(_text(spec.get("path"), 1000, "image path"))
        spec["alt_text"] = spec.get("alt_text") or spec.get("title") or os.path.basename(spec["path"])
        out.append(spec)
    return out


def _report_section(index, section, sources=None):
    """Blocks of one thread reply. sources: one {slack_file|image_url} per image; None uses a placeholder for validation."""
    title = _text(section.get("title"), 150, f"thread section {index} title")
    head = f"*{title}*" + (f"\n{section['text']}" if section.get("text") else "")
    blocks = [_section(_text(head, 3000, f"thread section {index} text"))]
    if section.get("charts"):
        blocks += chart_blocks(section["charts"])
    if section.get("table"):
        blocks.append(table_block(**section["table"]))
    images = _report_images(section.get("images"))
    for i, img in enumerate(images):
        blocks.append(_image_block((sources or [{"image_url": PLACEHOLDER_IMAGE}] * len(images))[i], img["alt_text"], img.get("title")))
    return blocks, images


def _validate_with_slack(label, blocks):
    result = validate_blocks(blocks)
    if not result["valid"]:
        raise ValueError(f"{label} rejected by blocks.validate, nothing was posted: {result['errors']}")


def _delete_files(file_ids):
    for file_id in file_ids:
        api("files.delete", {"file": file_id})


def post_report(channel_id, title, summary=None, kpis=None, charts=None, table=None, footer=None, accent_color=None,
                thread=None, text=None, metadata=None):
    """Root message (title, summary, KPIs, charts, table, footer) plus one threaded reply per section.

    Everything is built locally and checked with blocks.validate before the first post, so a bad section posts nothing."""
    thread = thread or []
    if len(thread) > MAX_REPORT_SECTIONS:
        raise ValueError(f"a report takes at most {MAX_REPORT_SECTIONS} thread sections, got {len(thread)}")
    root_blocks, root_attachments = dashboard_blocks(title=title, summary=summary, stats=kpis, charts=charts, table=table,
                                                     footer=footer, accent_color=accent_color)
    replies = [_report_section(i, section) for i, section in enumerate(thread, 1)]
    _validate_with_slack("root message", root_blocks)
    for att in root_attachments:
        _validate_with_slack("root attachment", att["blocks"])
    for i, (blocks, _) in enumerate(replies, 1):
        _validate_with_slack(f"thread section {i} ({thread[i - 1]['title']})", blocks)

    preflight_write(channel_id)
    uploaded, sources = [], []
    try:
        for _, images in replies:
            row = []
            for img in images:
                uploaded.append(upload_unshared(img["path"])["file_id"])
                row.append({"slack_file": {"id": uploaded[-1]}})
            sources.append(row)
    except Exception as e:
        try:
            _delete_files(uploaded)
        except Exception as cleanup_error:
            e.cleanup_error = cleanup_error
        raise
    root_payload = _post_payload(channel_id, root_blocks, text or title, attachments=root_attachments or None, metadata=metadata)
    try:
        root = api("chat.postMessage", root_payload)
    except Exception as e:
        try:
            _delete_files(uploaded)
        except Exception as cleanup_error:
            e.cleanup_error = cleanup_error
        raise
    reply_ts = []
    try:
        for i, section in enumerate(thread, 1):
            blocks, _ = _report_section(i, section, sources[i - 1])
            resp = _post_when_file_ready(_post_payload(channel_id, blocks, section["title"], thread_ts=root["ts"]))
            reply_ts.append(resp["ts"])
    except Exception as e:
        raise RuntimeError(f"report partly posted (root {root['ts']}, {len(reply_ts)} of {len(thread)} replies): {e}") from e
    permalink = api("chat.getPermalink", {"channel": root["channel"], "message_ts": root["ts"]}, get=True)["permalink"]
    return {"channel": root["channel"], "ts": root["ts"], "reply_ts": reply_ts, "permalink": permalink}


# --- ephemeral and /me --------------------------------------------------------------

def post_ephemeral(channel_id, user_id, message, blocks=None, thread_ts=None):
    resp = api("chat.postEphemeral", {"channel": channel_id, "user": user_id, "text": message, "blocks": blocks,
                                      "thread_ts": thread_ts})
    return {"channel": channel_id, "user": user_id, "message_ts": resp["message_ts"]}


def me_message(channel_id, message):
    resp = api("chat.meMessage", {"channel": channel_id, "text": message})
    return {"channel": resp["channel"], "ts": resp["ts"]}


# --- block catalog --------------------------------------------------------------------

def _entry(template, works_in, limits, notes=None, variants=None):
    entry = {"template": template, "works_in": works_in, "limits": limits}
    if notes:
        entry["notes"] = notes
    if variants:
        entry["variants"] = variants
    return entry


def _catalog():
    chart = lambda ctype, **extra: chart_block({"title": f"Tickets by {ctype}", "type": ctype, **extra})  # noqa: E731
    axis = {"categories": ["Mon", "Tue", "Wed"], "series": [{"name": "Open", "values": [4, 6, 3]}, {"name": "Done", "values": [1, 2, 5]}],
            "x_label": "Day", "y_label": "Tickets"}
    table = lambda style, **extra: table_block(["Ticket", "State", "Days late"],  # noqa: E731
                                              [[{"text": "NT-101", "url": "https://example.com/tickets/nt-101/"}, "proposed", 21],
                                               ["NT-102", "proposed", 36]], style=style, **extra)
    link_button = {"type": "button", "text": _plain("Open ticket"), "url": "https://example.com/tickets/nt-101/", "action_id": "open_ticket"}
    return {
        "header": _entry({"type": "header", "text": _plain("Weekly status"), "level": 1}, "messages, modals, home",
                         ["text: plain_text, max 150 chars", "level: 1-4 (optional)"]),
        "section": _entry({"type": "section", "text": _mrkdwn("*NT-101* refund flow retest\nDue 30/11"),
                           "fields": [_mrkdwn("*Owner*\nAlex"), _mrkdwn("*State*\nproposed")], "accessory": link_button},
                          "messages, modals, home",
                          ["text: 1-3000 chars (optional when fields is given)", "fields: max 10, 2 columns, 2000 chars each",
                           "accessory: button, image, overflow, select menus, date/time pickers, checkboxes, radio buttons"],
                          "Use a button with url as accessory so no interactivity handler is needed. Dates: put {{date:UNIX[:style]}} in any mrkdwn text "
                          "(styles short, date, long, time, ago, iso) or the raw token <!date^UNIX^{date_short_pretty} {time}|fallback>; Slack renders it in the reader's timezone.",
                          {"date_token": _section(f"Report ready {date_token(1795801446)}, {date_token(1795801446, 'ago')}")}),
        "divider": _entry({"type": "divider"}, "messages, modals, home", ["no fields"]),
        "context": _entry({"type": "context", "elements": [_mrkdwn("Source: ops tracker"), _mrkdwn("Updated *27/11*")]},
                          "messages, modals, home", ["elements: max 10 image elements or text objects"]),
        "context_actions": _entry({"type": "context_actions", "elements": [{
            "type": "feedback_buttons", "action_id": "feedback",
            "positive_button": {"text": _plain("Good"), "value": "good"}, "negative_button": {"text": _plain("Bad"), "value": "bad"}}]},
                                  "messages", ["elements: max 5 feedback_buttons or icon_button (icon: trash only)"],
                                  "Feedback buttons need an app that handles the click; they render but do nothing otherwise."),
        "actions": _entry({"type": "actions", "elements": [link_button, {**link_button, "text": _plain("Open board"),
                                                                           "url": "https://example.com/", "action_id": "open_board", "style": "primary"}]},
                          "messages, modals, home", ["elements: max 25", "button text max 75 chars", "style: primary or danger"],
                          "Buttons with url open the link in the browser, so no interactivity handler is needed."),
        "image": _entry({"type": "image", "image_url": "https://a.slack-edge.com/80588/img/plugins/app/bot_48.png",
                         "alt_text": "App icon", "title": _plain("App icon")},
                        "messages, modals, home", ["alt_text required, max 2000 chars", "image_url public, max 3000 chars",
                                                   "png, jpg, jpeg, gif", "title: plain_text, max 2000 chars"],
                        "For a local file use slack_post_image, or upload and pass slack_file {id} instead of image_url."),
        "video": _entry({"type": "video", "alt_text": "Intro video", "title": _plain("Intro video"), "title_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                         "video_url": "https://www.youtube.com/embed/dQw4w9WgXcQ", "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"},
                        "messages, modals, home",
                        ["title and description max 200 chars", "author_name max 50 chars", "alt_text, title, thumbnail_url, video_url required"],
                        "Slack accepted it from a user token in testing. Slack documents links.embed:write and an unfurl-domain match for apps, so another token may reject it."),
        "rich_text": _entry({"type": "rich_text", "elements": [
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "Hello ", "style": {"bold": True}},
                                                       {"type": "user", "user_id": "U012AB3CD"}, {"type": "text", "text": " see "},
                                                       {"type": "link", "url": "https://example.com/", "text": "example.com"}]},
            {"type": "rich_text_list", "style": "bullet", "elements": [
                {"type": "rich_text_section", "elements": [{"type": "text", "text": "first item"}]},
                {"type": "rich_text_section", "elements": [{"type": "text", "text": "second item", "style": {"italic": True}}]}]},
            {"type": "rich_text_quote", "elements": [{"type": "text", "text": "a quoted line"}]},
            {"type": "rich_text_preformatted", "elements": [{"type": "text", "text": "print('code block')"}]}]},
                            "messages, modals, home",
                            ["elements: rich_text_section, rich_text_list (style bullet|ordered), rich_text_quote, rich_text_preformatted",
                             "inline: text (styles bold, italic, strike, code), link, user, channel, usergroup, emoji, date, broadcast, color"],
                            "The date element shows a timestamp in the reader's timezone: {type: date, timestamp, format with {date_short_pretty} {time} tokens, fallback}.",
                            {"date_element": _rich_text({"type": "text", "text": "Updated "}, rich_date(1795801446))}),
        "markdown": _entry({"type": "markdown", "text": "## Plan\n- **bold** and _italic_\n- [link](https://example.com/)\n\n> quote\n\n```\ncode\n```"},
                           "messages", ["text: standard markdown, 12,000 chars across all markdown blocks in a message", "block_id is ignored",
                                        "not allowed inside layout"],
                           "Slack converts it to header and rich_text blocks when the message is read back."),
        "table": _entry(table("simple", align=["left", "left", "right"]), "messages, modals, home",
                        ["max 100 rows and 20 columns", "10,000 characters across all cells", "cells: raw_text, raw_number, rich_text"],
                        "slack_post_table with style simple builds this. First row is the header."),
        "data_table": _entry(table("data_table", caption="Late tickets", page_size=5), "messages, home",
                             ["caption required", "page_size 1-100 (default 5)", "2-201 rows (header + 200), 1-20 columns",
                              "20,000 characters across all cells", "header cells cannot be rich_text", "raw_text needs at least 1 char",
                              "cells: raw_text, raw_number, rich_text, action_cell (button)"],
                             "Sortable and paged; a column of only raw_number sorts numerically. slack_post_table builds this."),
        "data_visualization": _entry(chart("bar", **axis), "messages, home, layout (alone in its row, wide)",
                                     ["title max 50 chars", "only pie, bar, line, area: no color, orientation or stacking fields",
                                      "1-12 series (or pie segments), 1-20 points, labels and series names max 20 chars, series names unique",
                                      "every series needs one value per category; negative values are fine (not for pie)", "multi-series bar is grouped",
                                      "max 2 per message", "rejected inside container", "fine in a thread reply and inside a legacy attachment with color"],
                                     "slack_post_chart builds these from simple input.",
                                     {"pie": chart("pie", segments=[{"label": "proposed", "value": 6}, {"label": "parked", "value": 1}, {"label": "held", "value": 1}]),
                                      "line": chart("line", **axis), "area": chart("area", **axis)}),
        "layout": _entry({"type": "layout", "label": "Overview", "grid_lines": "outer", "rows": [{"items": [
            {"block": _section("*9*\nopen tickets")}, {"block": _section("*5*\noverdue")}, {"block": _section("*6*\nSLA unacked")}]}],
            "fallback": [_section("9 open | 5 overdue | 6 SLA unacked")]},
                         "messages, modals, home",
                         ["label required, max 150 chars", "rows 1-5, items 1-3 per row", "grid_lines: none, rows, outer", "item width: narrow, standard, wide",
                          "at most one wide block (data_visualization, data_table, carousel) per row", "no markdown blocks inside",
                          "layout > container > layout is too deep"],
                         "Add fallback (context, divider, header, image, rich_text, section, table, video) for clients without layout support."),
        "container": _entry({"type": "container", "title": _plain("Team: 3 tickets late"), "is_collapsible": True, "default_collapsed": True,
                             "child_blocks": [table("simple")]},
                            "messages, modals, home",
                            ["title plain_text max 150 chars (or rich_text_title)", "child_blocks max 10",
                             "children: actions, context, divider, file, header, image, input, layout, rich_text, section, table, video",
                             "data_visualization, data_table, carousel, card, plan are rejected inside"]),
        "card": _entry(_card(0, {"title": "Maya", "body": "Check template v3 before the 14:00 call", "subtext": "Direct message",
                                 "url": "https://example.slack.com/", "button_text": "Open Slack"}),
                       "messages, carousel", ["title and subtitle max 150 chars", "body and subtext max 200 chars", "actions: max 3 buttons",
                                              "needs at least one of hero_image, title, actions, body"],
                       "Title, body and subtext are text objects (mrkdwn or plain_text)."),
        "carousel": _entry(_carousel_block([{"title": "Maya", "body": "Check v3", "url": "https://example.slack.com/"},
                                            {"title": "Ravi", "body": "Reply on the supplier quote"}]),
                           "messages", ["elements: 1-10 cards"], "Cannot share a layout row with data_table or data_visualization."),
        "plan": _entry(_plan_block([{"title": "Call Maya", "status": "complete"},
                                    {"title": "Retest NT-101", "status": "in_progress", "details": "Due 30/11", "url": "https://example.com/tickets/nt-101/"},
                                    {"title": "Fix payment alert", "status": "error"}], "Today"),
                       "messages", ["title required", "tasks 1-50, unique task_id", "status: in_progress, complete, error",
                                    "details and output are single rich_text objects, sources are url elements"]),
        "task_card": _entry({"type": "task_card", **_task("c", 1, {"title": "Retest NT-101", "status": "in_progress", "details": "Due 30/11"})},
                            "messages", ["task_id, title, status required", "status: in_progress, complete, error", "hide_title hides the title"],
                            "A single task outside a plan. Slack rejects a plan block and task_card blocks in the same message."),
        "file": _entry({"type": "file", "external_id": "ABCD1", "source": "remote"}, "messages (read only)",
                       ["external_id and source required; source is always remote"],
                       "Cannot be posted directly: it only shows up when reading messages that carry a remote file (files.remote.add). Use slack_upload_file to share files."),
        "alert": _entry({"type": "alert", "level": "warning", "text": _mrkdwn("Heads up: this is a modal alert")}, "modals only (not messages)",
                        ["text max 500 chars", "level: default, info, warning, error, success"],
                        "Slack rejects alert blocks in messages; shown for completeness."),
    }


def block_catalog(block_type=None):
    catalog = _catalog()
    if block_type is None:
        return catalog
    if block_type not in catalog:
        raise ValueError(f"unknown block_type {block_type!r}; choose from {', '.join(catalog)}")
    return {block_type: catalog[block_type]}


# --- tool registry --------------------------------------------------------------------

def _list(item, desc):
    return {"type": "array", "items": item, "description": desc}


CHART = {"type": "object", "description": "pie: segments. bar/line/area: categories + series.", "properties": {
    "title": {"type": "string", "description": "max 50 chars"},
    "type": action_enum(*CHART_TYPES),
    "categories": _list(S, "x-axis labels, 1-20, each max 20 chars, unique (bar/line/area)"),
    "series": _list(schema({"name": {"type": "string", "description": "max 20 chars, unique"},
                            "values": _list({"type": "number"}, "one value per category")}, ["name", "values"]),
                    "1-12 series (bar/line/area)"),
    "segments": _list(schema({"label": {"type": "string", "description": "max 20 chars"},
                              "value": {"type": "number", "description": "must be > 0"}}, ["label", "value"]),
                      "1-12 slices (pie)"),
    "x_label": {"type": "string", "description": "max 50 chars"}, "y_label": {"type": "string", "description": "max 50 chars"}},
    "required": ["title", "type"]}
CHARTS = _list(CHART, "1-2 charts (Slack allows 2 per message)")
THREAD = {"thread_ts": TS}
METADATA = {"type": "object", "description": "Slack message metadata so pipelines can find their own messages later: {event_type (letters, digits, _ -), event_payload: {...}}. Read back with conversations.history include_all_metadata=true",
            "properties": {"event_type": S, "event_payload": {"type": "object"}}, "required": ["event_type", "event_payload"]}
TASK = schema({"title": S, "status": action_enum(*TASK_STATUSES), "details": S, "url": S, "link_text": S}, ["title", "status"])
INTRO = {"type": "string", "description": "Optional mrkdwn line shown above; also the notification text. {{date:UNIX[:style]}} renders in the reader's timezone"}
CELL_NOTE = ("Cell: string, number, null, {text,url} for a link, {value,text} for a number with custom display, or {date: unix, style} for a date in the reader's timezone. "
             "A column whose cells are all numbers sorts numerically.")
TABLE_PROPS = {
    "header": _list(S, "1-20 column names"),
    "rows": _list({"type": "array", "items": {}}, f"Rows of cells, one cell per column. {CELL_NOTE}"),
    "caption": {"type": "string", "description": "Required for style data_table"},
    "style": {"type": "string", "enum": ["data_table", "simple"], "description": "data_table (default): sortable, paged, <=200 rows. simple: plain table block, <=99 rows"},
    "page_size": {"type": "integer", "description": "Rows per page 1-100 (data_table, Slack default 5)"},
    "empty": {"type": "string", "description": "Text shown for null or empty cells (Slack rejects empty cells). Default \"none\""},
    "align": _list({"type": ["string", "null"], "enum": ["left", "center", "right", None]}, "Per-column alignment (simple style)")}
SUMMARY = {"type": ["string", "array"], "items": S, "description": "Summary section: a mrkdwn string, or a list of bullet lines (max 3000 chars)"}
TABLE = schema(TABLE_PROPS, ["header", "rows"])
TABLE["description"] = "Table spec (same fields as slack_post_table)"

TOOLS = {
    "slack_send_message": (send_message, "Send a message as the authenticated user (no app footer). Optional blocks (Block Kit) and metadata; message stays the notification text. Use thread_ts to reply in a thread.",
                           schema({"channel_id": CH, "message": S, "thread_ts": TS, "reply_broadcast": B, "blocks": BLOCKS, "metadata": METADATA,
                                   "markdown_text": S, "parse": action_enum("none", "full"), "mrkdwn": B, "unfurl_links": B, "unfurl_media": B,
                                   "attachments": {"type": "array", "items": {"type": "object"}}}, ["channel_id"])),
    "slack_update_message": (update_message, "Replace the text and blocks of one of the authenticated user's own messages. Slack drops the old blocks when blocks is omitted (same as []), so resend the full blocks to keep a rich message.",
                             schema({"channel_id": CH, "ts": TS, "message": S, "blocks": BLOCKS, "attachments": {"type": "array", "items": {"type": "object"}},
                                     "parse": action_enum("none", "full")}, ["channel_id", "ts", "message"])),
    "slack_schedule_message": (schedule_message, "Schedule a message as the authenticated user (no app footer), optionally with blocks. post_at: unix seconds or ISO-8601 with offset. No metadata option: Slack posts scheduled messages without it.",
                               schema({"channel_id": CH, "message": S, "post_at": N, "thread_ts": TS, "blocks": BLOCKS},
                                      ["channel_id", "message", "post_at"])),
    "slack_delete_message": (delete_message, "Delete one of the authenticated user's own messages.",
                             schema({"channel_id": CH, "ts": TS}, ["channel_id", "ts"])),
    "slack_list_scheduled_messages": (list_scheduled_messages, "List the authenticated user's pending scheduled messages.",
                                      schema({"channel_id": CH, "cursor": S, "limit": {"type": "integer"}}, [])),
    "slack_delete_scheduled_message": (delete_scheduled_message, "Cancel a scheduled message.",
                                       schema({"channel_id": CH, "scheduled_message_id": S}, ["channel_id", "scheduled_message_id"])),
    "slack_get_permalink": (get_permalink, "Get the permalink of a message.", schema({"channel_id": CH, "message_ts": TS}, ["channel_id", "message_ts"])),
    "slack_send_message_draft": (send_message_draft, "Save a draft in the authenticated user's \"Drafts & sent\" without sending it. message is standard markdown; thread_ts drafts a thread reply; "
                                 "channel_id may be a channel, a DM (D...) or a user ID with an open DM. Slack has no public drafts method, so this calls drafts.create, the "
                                 "method Slack's own clients use. It works with a user token but is undocumented and may change. Slack keeps one draft per channel: while one "
                                 "exists the call fails with attached_draft_exists, and the API cannot list, edit or delete drafts (do that in Slack). Files cannot be attached.",
                                 schema({"channel_id": CH, "message": {**S, "description": "Draft text in standard markdown, max 12000 chars"}, "thread_ts": TS},
                                        ["channel_id", "message"])),
    "slack_post_chart": (post_chart, "Post 1-2 native Slack charts from simple data. Only pie, bar, line, area (no color, orientation or stacking; multi-series bar is grouped; negatives OK except pie). Checked locally: title 50 chars, labels and series names 20, 1-12 series or segments, 1-20 points, max 2 charts per message. Works in thread replies.",
                         schema({"channel_id": CH, "charts": CHARTS, "text": INTRO, "metadata": METADATA, **THREAD}, ["channel_id", "charts"])),
    "slack_post_table": (post_table, "Post a native table. style data_table (default): sortable, paged, numeric columns sort as numbers, {text,url} cells become links. style simple: plain table block.",
                         schema({"channel_id": CH, **TABLE_PROPS, "text": INTRO, "metadata": METADATA, **THREAD}, ["channel_id", "header", "rows"])),
    "slack_post_dashboard": (post_dashboard, "Post one message built from parts, in this order: title header, summary, markdown, stats (3 per row), up to 2 charts, a table, cards (carousel, max 10), tasks (plan) or task_cards (standalone, not both: Slack refuses them in one message), collapsible sections (no charts inside), link buttons, footer. With accent_color the charts go into a colored-border attachment that Slack shows below the other blocks. Use for a visual summary of tasks or metrics.",
                             schema({"channel_id": CH, "title": S, "summary": SUMMARY, "metadata": METADATA,
                                     "stats": _list(schema({"value": N, "label": S}, ["value", "label"]), "Up to 15 big-number tiles"),
                                     "charts": CHARTS, "table": TABLE,
                                     "cards": _list(schema({"title": S, "body": {"type": "string", "description": "max 200 chars"},
                                                            "subtext": {"type": "string", "description": "max 200 chars"},
                                                            "url": S, "button_text": S}, ["title"]), "Carousel cards, max 10"),
                                     "tasks": _list(TASK, "Plan tasks, max 50"),
                                     "tasks_title": S,
                                     "collapsible": _list(schema({"title": S, "collapsed": B, "text": S, "table": TABLE,
                                                                  "blocks": BLOCKS}, ["title"]), "Collapsible sections; table renders as a simple table"),
                                     "task_cards": _list(TASK, "Standalone task cards, max 20"),
                                     "buttons": _list(schema({"text": S, "url": S, "style": action_enum("primary", "danger")}, ["text", "url"]),
                                                      "Row of link buttons, max 25"),
                                     "markdown": {"type": "string", "description": "Standard markdown block, max 12000 chars"},
                                     "accent_color": {"type": "string", "description": "#RRGGBB, good, warning or danger: wraps the charts in a colored attachment"},
                                     "footer": {"type": "string", "description": "Small context line at the bottom (mrkdwn)"},
                                     "text": {"type": "string", "description": "Notification text; defaults to title"},
                                     **THREAD}, ["channel_id"])),
    "slack_post_report": (post_report, "Post a full report in one call: root message (title, summary bullets, KPI tiles 3 per row, up to 2 charts, a table, footer, optional accent_color) plus one threaded reply per thread section (title, text, up to 2 charts, a table, local PNG/JPG images). Everything is validated locally and with blocks.validate before the first post, so a bad section posts nothing. Dates: {{date:UNIX[:style]}} in any text renders in the reader's timezone. Returns root ts, reply ts list and permalink.",
                          schema({"channel_id": CH, "title": S, "summary": SUMMARY,
                                  "kpis": _list(schema({"value": N, "label": S}, ["value", "label"]), "Up to 15 big-number tiles, 3 per row"),
                                  "charts": CHARTS, "table": TABLE, "footer": S,
                                  "accent_color": {"type": "string", "description": "#RRGGBB, good, warning or danger: wraps the root charts in a colored attachment"},
                                  "thread": _list(schema({"title": S, "text": {"type": "string", "description": "mrkdwn under the section title"},
                                                          "charts": CHARTS, "table": TABLE,
                                                          "images": _list({"type": ["string", "object"], "description": "Local image path, or {path, alt_text, title}"},
                                                                          "Local png/jpg/gif files uploaded and shown in this reply")}, ["title"]),
                                                  f"Up to {MAX_REPORT_SECTIONS} threaded sections, posted in order"),
                                  "text": {"type": "string", "description": "Notification text; defaults to title"}, "metadata": METADATA},
                                 ["channel_id", "title"])),
    "slack_block_catalog": (block_catalog, "Minimal valid JSON template, limits and where it works for every Block Kit block usable in messages (header, section, divider, context, context_actions, actions, image, video, rich_text, markdown, table, data_table, data_visualization, layout, container, card, carousel, plan, task_card, file; alert is modal-only). Omit block_type for all. Copy a template into the blocks param of slack_send_message.",
                            schema({"block_type": {"type": "string", "enum": list(_catalog())}}, [])),
    "slack_validate_blocks": (validate_blocks, "Validate Block Kit blocks with Slack (nothing is posted). Returns errors with JSON pointers and a Block Kit Builder preview URL.",
                              schema({"blocks": BLOCKS}, ["blocks"])),
    "slack_post_image": (post_image, "Upload a local png/jpg/gif and post it in one message as an image block, with optional title, alt text and intro line.",
                         schema({"channel_id": CH, "path": {"type": "string", "description": "Absolute local path"},
                                 "alt_text": S, "title": S, "text": INTRO, **THREAD}, ["channel_id", "path"])),
    "slack_post_ephemeral": (post_ephemeral, "Post a message only user_id can see, in a channel they belong to. Disappears on reload; cannot be edited or deleted.",
                             schema({"channel_id": CH, "user_id": S, "message": S, "blocks": BLOCKS, **THREAD},
                                    ["channel_id", "user_id", "message"])),
    "slack_me_message": (me_message, "Post a /me style action message as the authenticated user (italic, e.g. 'Alex is out for lunch').",
                         schema({"channel_id": CH, "message": S}, ["channel_id", "message"])),
}
READ_ONLY = {"slack_validate_blocks", "slack_block_catalog", "slack_list_scheduled_messages", "slack_get_permalink"}
DESTRUCTIVE = {"slack_update_message", "slack_delete_message", "slack_delete_scheduled_message"}
