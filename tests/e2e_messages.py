"""Live E2E for tools/messages.py, in the E2E channel only. Usage: python -I tests/e2e_messages.py [--transient]
Prints PASS name / FAIL name: reason / SKIP name: reason and exits 1 on any FAIL. Without --transient the showcase messages stay."""
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_msg as live  # noqa: E402
from fixtures import northwind  # noqa: E402
from live_msg import CHANNEL, ME, SHOWCASE, api, check, delete, fetch, make_png, post, tidy  # noqa: E402

from slack_mcp.tools import messages  # noqa: E402

RUN_DATE = date(2026, 11, 27)
STAMP = 1795801446  # 2026-11-27 17:44 UTC, shown in each reader's timezone via {{date:...}}
TICKET = "https://example.com/tickets/{}/"
# Fictional support tickets: id, state, due date, SLA unacknowledged, title.
TICKETS = [
    ("NT-101", "open", "2026-10-22", True, "Refund flow fails for split payments"),
    ("NT-102", "open", "2026-10-25", True, "Supplier feed drops hotel rates"),
    ("NT-103", "open", "2026-11-06", True, "Booking emails arrive twice"),
    ("NT-104", "parked", "2026-08-28", False, "Review the fare cache settings"),
    ("NT-105", "held", None, False, "Partner API access request"),
    ("NT-106", "delivered", None, False, "Mobile checkout redesign"),
]
TEAM_DUE = {"24/11": 6, "25/11": 4, "26/11": 6, "27/11": 6, "28/11": 3, "30/11": 2, "01/12": 1, "03/12": 1}
LAST = [None]


def late_days(due):
    return (RUN_DATE - date.fromisoformat(due)).days if due else 0


def block_types(ts):
    return [b["type"] for b in fetch(ts).get("blocks", [])]


def expect_types(ts, expected):
    got = block_types(ts)
    assert got == expected, f"stored block types {got}, expected {expected}"


def showcase(label, text=""):
    return f"{SHOWCASE} *{label}*" + (f": {text}" if text else "")


def late_tickets():
    return sorted([(t[0], late_days(t[2])) for t in TICKETS if late_days(t[2]) > 0], key=lambda x: -x[1])


def ticket_rows():
    return [[{"text": tid, "url": TICKET.format(tid.lower())}, state, late_days(due), "not acked" if sla else None, title]
            for tid, state, due, sla, title in sorted(TICKETS, key=lambda t: -late_days(t[2]))]


def raises(exc, needle, fn):
    try:
        fn()
    except exc as e:
        assert needle in str(e), f"{needle!r} not in {e}"
    else:
        raise AssertionError(f"no {exc.__name__} for {needle!r}")


# --- send, schedule, drafts ----------------------------------------------------------

def check_send_update_delete():
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": "e2e send"}}, {"type": "section", "text": {"type": "mrkdwn", "text": "*bold* body"}}]
    ts = messages.send_message(CHANNEL, "e2e send_message with blocks", blocks=blocks)["ts"]
    try:
        expect_types(ts, ["header", "section"])
        messages.update_message(CHANNEL, ts, "e2e updated", blocks=[blocks[0]])
        expect_types(ts, ["header"])
        messages.update_message(CHANNEL, ts, "e2e updated, blocks omitted")
        stored = fetch(ts)
        assert [b["type"] for b in stored["blocks"]] == ["rich_text"] and stored["text"] == "e2e updated, blocks omitted", stored
    finally:
        out = messages.delete_message(CHANNEL, ts)
    assert out["deleted"], out
    raises(RuntimeError, "message_not_found", lambda: messages.delete_message(CHANNEL, ts))


def check_thread_reply():
    root = post("e2e thread root")
    try:
        reply = messages.send_message(CHANNEL, "e2e reply", thread_ts=root, reply_broadcast=True,
                                      blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": "reply with blocks"}}])["ts"]
        try:
            stored = [m for m in api("conversations.replies", {"channel": CHANNEL, "ts": root}, get=True)["messages"] if m["ts"] == reply]
            assert stored and stored[0].get("thread_ts") == root, f"reply not in thread {root}"
            assert [b["type"] for b in stored[0]["blocks"]] == ["section"], stored[0].get("blocks")
            assert stored[0].get("subtype") == "thread_broadcast", stored[0].get("subtype")
        finally:
            delete(reply)
    finally:
        delete(root)


def check_permalink():
    ts = post("e2e permalink")
    try:
        link = messages.get_permalink(CHANNEL, ts)["permalink"]
        assert link.startswith("https://") and ts.replace(".", "") in link, link
    finally:
        delete(ts)


def check_schedule_list_delete():
    post_at = int(time.time()) + 24 * 3600
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "scheduled e2e"}}]
    unix = messages.schedule_message(CHANNEL, "e2e scheduled (unix)", post_at, blocks=blocks)
    iso = messages.schedule_message(CHANNEL, "e2e scheduled (iso)", (datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
    ids = [unix["scheduled_message_id"], iso["scheduled_message_id"]]
    try:
        assert unix["post_at"] == post_at, unix
        listed = {m["id"]: m for m in messages.list_scheduled_messages(CHANNEL)}
        assert set(ids) <= set(listed), f"{ids} not in {list(listed)}"
        assert listed[ids[0]]["post_at"] == post_at and listed[ids[0]]["channel"] == CHANNEL, listed[ids[0]]
        assert set(ids) <= {m["id"] for m in messages.list_scheduled_messages()}, "unfiltered list misses them"
    finally:
        for sid in ids:
            messages.delete_scheduled_message(CHANNEL, sid)
    left = {m["id"] for m in messages.list_scheduled_messages(CHANNEL)}
    assert not set(ids) & left, "scheduled messages still listed after delete"


def check_draft():
    try:
        out = messages.send_message_draft(CHANNEL, "**e2e draft**: written by slack_send_message_draft, safe to delete")
    except RuntimeError as e:
        # Slack keeps one draft per channel and the API cannot delete drafts, so a draft from an earlier run is expected.
        assert "attached_draft_exists" in str(e), e
        return
    assert out["draft_id"].startswith("Dr") and out["channel_id"] == CHANNEL and out["channel_link"].endswith(f"/{CHANNEL}"), out


# --- blocks ----------------------------------------------------------------------------

def check_validate():
    good = messages.validate_blocks([{"type": "section", "text": {"type": "mrkdwn", "text": "ok"}}])
    assert good["valid"] and good["errors"] == [], good
    bad = messages.validate_blocks([{"type": "section", "text": {"type": "bogus", "text": "x"}}])
    assert not bad["valid"] and any(e.get("pointer") == "/0/text/type" for e in bad["errors"]), bad
    assert bad["preview_url"].startswith("https://app.slack.com/block-kit-builder/#"), bad["preview_url"]
    assert messages.validate_blocks([messages.chart_block({"title": "t", "type": "pie", "segments": [{"label": "a", "value": 1}]})])["valid"]


def check_catalog_tool():
    everything = messages.block_catalog()
    assert len(everything) == 21, list(everything)
    assert list(messages.block_catalog("divider")) == ["divider"]


def check_catalog_validates():
    for name, entry in messages.block_catalog().items():
        if name == "alert":
            continue
        for block in [entry["template"], *entry.get("variants", {}).values()]:
            result = messages.validate_blocks([block])
            assert result["valid"], f"{name}: {result['errors']}"
            time.sleep(1)  # blocks.validate rate limits quick bursts


def check_catalog_posts():
    stored = {"markdown": ["header", "rich_text"]}  # Slack converts markdown blocks when storing them
    posted = []
    for name, entry in messages.block_catalog().items():
        if name in ("file", "alert"):
            continue
        for variant, block in {"template": entry["template"], **entry.get("variants", {})}.items():
            label = name if variant == "template" else f"{name} ({variant})"
            ts = messages.send_message(CHANNEL, f"{SHOWCASE} Block catalog: {label}", blocks=[
                {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Block catalog* · `{label}` · template from slack_block_catalog"}]}, block])["ts"]
            posted.append(ts)
            expect_types(ts, ["context"] + stored.get(name, [name]))
    tidy(*posted)


def check_catalog_file_and_alert_rejected():
    catalog = messages.block_catalog()
    for name in ("file", "alert"):
        raises(RuntimeError, "invalid_blocks", lambda name=name: messages.send_message(CHANNEL, f"e2e {name} must be rejected", blocks=[catalog[name]["template"]]))


# --- charts, tables, dashboards ---------------------------------------------------------

def check_chart_pie_bar():
    states = {}
    for _, state, *_ in TICKETS:
        states[state] = states.get(state, 0) + 1
    late = late_tickets()
    out = messages.post_chart(CHANNEL, [
        {"title": "Tickets by state", "type": "pie", "segments": [{"label": k, "value": v} for k, v in sorted(states.items(), key=lambda x: -x[1])]},
        {"title": "Days overdue", "type": "bar", "categories": [t for t, _ in late], "series": [{"name": "Days late", "values": [d for _, d in late]}], "y_label": "Days"}],
        text=showcase("slack_post_chart", "pie by state and bar of overdue days"))
    expect_types(out["ts"], ["section", "data_visualization", "data_visualization"])
    tidy(out["ts"])


def check_chart_line_area():
    days = list(TEAM_DUE)
    out = messages.post_chart(CHANNEL, [
        {"title": "Tickets due per day", "type": "line", "categories": days, "series": [{"name": "Tickets", "values": list(TEAM_DUE.values())}],
         "x_label": "Due date", "y_label": "Tickets"},
        {"title": "Cumulative tickets due", "type": "area", "categories": days,
         "series": [{"name": "Total", "values": [sum(list(TEAM_DUE.values())[:i + 1]) for i in range(len(days))]}]}],
        text=showcase("slack_post_chart", "line and area"))
    expect_types(out["ts"], ["section", "data_visualization", "data_visualization"])
    tidy(out["ts"])


def check_chart_multi_series():
    out = messages.post_chart(CHANNEL, [{
        "title": "Tickets due by owner", "type": "bar", "categories": ["maya", "ravi", "jun", "ana"],
        "series": [{"name": "Overdue", "values": [14, 1, 2, 0]}, {"name": "Today", "values": [3, 1, 0, 1]}, {"name": "Upcoming", "values": [3, 0, 0, 2]}], "y_label": "Tickets"}],
        text=showcase("slack_post_chart", "grouped multi-series bar"))
    expect_types(out["ts"], ["section", "data_visualization"])
    tidy(out["ts"])


def check_chart_in_thread():
    root = post("e2e chart thread root")
    try:
        out = messages.post_chart(CHANNEL, [{"title": "Thread chart", "type": "pie", "segments": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]}], thread_ts=root)
        try:
            stored = [m for m in api("conversations.replies", {"channel": CHANNEL, "ts": root}, get=True)["messages"] if m["ts"] == out["ts"]]
            assert stored and [b["type"] for b in stored[0]["blocks"]] == ["data_visualization"], stored
        finally:
            delete(out["ts"])
    finally:
        delete(root)


def check_chart_rejected_locally():
    raises(ValueError, "chart title", lambda: messages.post_chart(CHANNEL, [{"title": "x" * 51, "type": "pie", "segments": [{"label": "a", "value": 1}]}]))


def check_table_data():
    out = messages.post_table(CHANNEL, ["Ticket", "State", "Days late", "SLA", "Title"], ticket_rows(), caption="Open tickets", page_size=5,
                              text=showcase("slack_post_table", "data_table with ticket links and a numeric column"))
    expect_types(out["ts"], ["section", "data_table"])
    table = fetch(out["ts"])["blocks"][1]
    assert [c["type"] for c in table["rows"][1]][0] == "rich_text", table["rows"][1]
    assert table["page_size"] == 5, table.get("page_size")
    assert any(r[3].get("text") == "none" for r in table["rows"][1:]), "empty SLA cells not replaced by the placeholder"
    assert [r[2]["type"] for r in table["rows"][1:]] == ["raw_number"] * len(TICKETS), "numeric column is not raw_number"
    tidy(out["ts"])


def check_table_simple():
    rows = [[t, state, f"{late_days(due)} days" if due else "-"] for t, state, due, _, _ in TICKETS]
    out = messages.post_table(CHANNEL, ["Ticket", "State", "Late"], rows, style="simple", align=["left", "left", "right"],
                              text=showcase("slack_post_table", "style simple, last column right aligned"))
    expect_types(out["ts"], ["section", "table"])
    tidy(out["ts"])


def check_table_date_cell():
    out = messages.post_table(CHANNEL, ["Run", "When"], [["export", {"date": STAMP}], ["import", {"date": STAMP, "style": "ago"}]], caption="Date cells",
                              text=showcase("slack_post_table", "date cells render in the reader's timezone"))
    expect_types(out["ts"], ["section", "data_table"])
    assert fetch(out["ts"])["blocks"][1]["rows"][1][1]["elements"][0]["elements"][0]["type"] == "date"
    tidy(out["ts"])


def check_dashboard():
    late = late_tickets()
    team_late = [["NT-201", "maya", "24/11", "Fare rules page rollout"], ["NT-202", "jun", "24/11", "Voucher export for finance"]]
    out = messages.post_dashboard(
        CHANNEL, title="Support board 27/11",
        stats=[{"value": len(TICKETS), "label": "open tickets"}, {"value": len(late), "label": "overdue"}, {"value": sum(t[3] for t in TICKETS), "label": "SLA not acked"}],
        charts=[{"title": "Days overdue", "type": "bar", "categories": [t for t, _ in late], "series": [{"name": "Days late", "values": [d for _, d in late]}], "y_label": "Days"},
                {"title": "Tickets due per day", "type": "line", "categories": list(TEAM_DUE), "series": [{"name": "Tickets", "values": list(TEAM_DUE.values())}]}],
        table={"header": ["Ticket", "State", "Days late", "Title"], "rows": [[r[0], r[1], r[2], r[4]] for r in ticket_rows()], "caption": "Open tickets", "page_size": 5},
        cards=[{"title": "Maya", "body": "Check the fare template before the 14:00 call", "subtext": "Direct message", "url": "https://example.slack.com/", "button_text": "Open Slack"},
               {"title": "Ravi", "body": "Supplier quote needs a reply"}, {"title": "Jun", "body": "Five monitoring questions due Monday 30/11"}],
        tasks=[{"title": "Call Maya about the fare template", "status": "complete"},
               {"title": "NT-101: retest the refund flow", "status": "in_progress", "details": "Due 30/11 09:00", "url": TICKET.format("nt-101")},
               {"title": "Payment alert keeps firing", "status": "error", "details": "checkout-staging, 160 hits"}],
        tasks_title="Do first today",
        collapsible=[{"title": f"Team: {len(team_late)} tickets past due", "table": {"header": ["Ticket", "Owner", "Due", "Title"], "rows": team_late}}],
        buttons=[{"text": "Open board", "url": "https://example.com/board/", "style": "primary"}, {"text": "NT-101", "url": TICKET.format("nt-101")}],
        markdown="**Today**: call at 14:00, retest NT-101, check the payment alert.",
        footer=f"slack_post_dashboard, data as of {{{{date:{STAMP}:short}}}}", text=showcase("slack_post_dashboard", "every part"))
    expect_types(out["ts"], ["header", "rich_text", "layout", "data_visualization", "data_visualization", "data_table", "carousel", "plan", "container", "actions", "context"])
    tidy(out["ts"])


def check_dashboard_accent():
    out = messages.post_dashboard(
        CHANNEL, title="Dashboard with a colored edge", accent_color="#185AA0",
        stats=[{"value": 5, "label": "overdue"}, {"value": 6, "label": "SLA not acked"}],
        task_cards=[{"title": "Acknowledge 6 SLA tickets", "status": "in_progress", "details": "NT-101, NT-102, NT-103"}, {"title": "Call Maya", "status": "complete"}],
        charts=[{"title": "Days overdue", "type": "bar", "categories": ["NT-104", "NT-101", "NT-102"], "series": [{"name": "Days late", "values": [91, 36, 33]}]}],
        footer="accent_color puts the chart in an attachment with a colored border, which Slack shows below the other blocks",
        text=showcase("slack_post_dashboard", "accent_color"))
    msg = fetch(out["ts"])
    assert [b["type"] for b in msg["blocks"]] == ["header", "layout", "task_card", "task_card", "context"], [b["type"] for b in msg["blocks"]]
    att = msg["attachments"][0]
    assert att.get("color", "").lstrip("#").lower() == "185aa0", att.get("color")
    assert [b["type"] for b in att["blocks"]] == ["data_visualization"], att.get("blocks")
    tidy(out["ts"])


def check_dashboard_rejects():
    raises(ValueError, "plan block", lambda: messages.post_dashboard(
        CHANNEL, tasks=[{"title": "a", "status": "complete"}], task_cards=[{"title": "b", "status": "complete"}]))
    chart = messages.chart_block({"title": "x", "type": "pie", "segments": [{"label": "a", "value": 1}]})
    raises(ValueError, "cannot go inside", lambda: messages.post_dashboard(CHANNEL, collapsible=[{"title": "t", "blocks": [chart]}]))


def check_dashboard_minimal():
    out = messages.post_dashboard(CHANNEL, stats=[{"value": 0, "label": "overdue"}], text="e2e minimal dashboard")
    try:
        expect_types(out["ts"], ["layout"])
    finally:
        delete(out["ts"])


# --- images, ephemeral, /me, metadata ------------------------------------------------------

def check_image():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "overdue-days.png")
        make_png(path, [days for _, days in late_tickets()])
        out = messages.post_image(CHANNEL, path, alt_text="Bar image of overdue days per ticket", title="Days overdue per ticket",
                                  text=showcase("slack_post_image", "local PNG uploaded and attached as an image block"))
    expect_types(out["ts"], ["section", "image"])
    assert fetch(out["ts"])["blocks"][1]["slack_file"]["id"] == out["file_id"]
    if live.TRANSIENT:
        delete(out["ts"])
        api("files.delete", {"file": out["file_id"]})


def check_image_big_waits_for_processing():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "big.png")
        make_png(path, list(range(1, 12)), w=2400, h=1600)
        out = messages.post_image(CHANNEL, path, alt_text="e2e big image")
    try:
        expect_types(out["ts"], ["image"])
    finally:
        delete(out["ts"])
        api("files.delete", {"file": out["file_id"]})


def check_ephemeral():
    out = messages.post_ephemeral(CHANNEL, ME, "e2e ephemeral: gone on reload", blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": "*slack_post_ephemeral* e2e"}}])
    assert out["message_ts"], out


def check_me_message():
    out = messages.me_message(CHANNEL, "is running the slack_me_message e2e")
    delete(out["ts"])


def check_metadata_roundtrip():
    md = {"event_type": "slack_mcp_e2e", "event_payload": {"tool": "send_message", "n": 3, "ok": True}}
    sent = [messages.send_message(CHANNEL, "e2e metadata send", metadata=md)["ts"]]
    sent.append(messages.post_chart(CHANNEL, [{"title": "t", "type": "pie", "segments": [{"label": "a", "value": 1}]}], metadata=md)["ts"])
    sent.append(messages.post_table(CHANNEL, ["A"], [["x"]], caption="c", metadata=md)["ts"])
    sent.append(messages.post_dashboard(CHANNEL, summary=f"e2e metadata dashboard {{{{date:{STAMP}:ago}}}}", metadata=md)["ts"])
    try:
        for ts in sent:
            assert fetch(ts, include_all_metadata=True).get("metadata") == md, ts
        found = [m for m in api("conversations.history", {"channel": CHANNEL, "limit": 50, "include_all_metadata": True}, get=True)["messages"]
                 if m.get("metadata", {}).get("event_type") == "slack_mcp_e2e"]
        assert {m["ts"] for m in found} >= set(sent), "pipeline lookup by event_type missed messages"
        assert "<!date^" in json.dumps(fetch(sent[-1])["blocks"]), "date marker not expanded"
    finally:
        for ts in sent:
            delete(ts)


def check_metadata_rejected_locally():
    raises(ValueError, "event_type", lambda: messages.send_message(CHANNEL, "must not post", metadata={"event_type": "bad type", "event_payload": {}}))


# --- reports ----------------------------------------------------------------------------------

def report_spec():
    data = northwind.paid_media()
    months, channels = data["months"], data["channels"]
    spend = {c: sum(m["cost"] for m in v.values()) for c, v in channels.items()}
    revenue = {c: sum(m["revenue"] for m in v.values()) for c, v in channels.items()}
    total_spend, total_revenue = sum(spend.values()), sum(revenue.values())
    roas = lambda c: revenue[c] / spend[c]  # noqa: E731
    ranked = sorted(spend, key=lambda c: -revenue[c])
    return {
        "title": f"Northwind Travel paid media, {months[0]} to {months[-1]}",
        "summary": [f"Spend ${total_spend:,.0f}, revenue ${total_revenue:,.0f}, blended ROAS {total_revenue / total_spend:.2f}",
                    f"Best return: {max(spend, key=roas)} at {max(map(roas, spend)):.2f}"],
        "kpis": [{"value": f"${total_spend / 1e6:.2f}M", "label": "spend"}, {"value": f"${total_revenue / 1e6:.2f}M", "label": "revenue"},
                 {"value": f"{total_revenue / total_spend:.2f}", "label": "blended ROAS"}],
        "charts": [{"title": "Spend share by channel", "type": "pie", "segments": [{"label": c, "value": round(spend[c])} for c in ranked]},
                   {"title": "Monthly spend and revenue", "type": "line", "categories": months,
                    "series": [{"name": "Spend", "values": [round(sum(v[m]["cost"] for v in channels.values())) for m in months]},
                               {"name": "Revenue", "values": [round(sum(v[m]["revenue"] for v in channels.values())) for m in months]}]}],
        "table": {"header": ["Channel", "Spend", "Revenue", "ROAS"], "rows": [[c, round(spend[c]), round(revenue[c]), round(roas(c), 2)] for c in ranked],
                  "caption": "Channel summary", "page_size": 6},
        "footer": f"Synthetic data, built {{{{date:{STAMP}:short}}}}",
        "metadata": {"event_type": "msg_e2e_report", "event_payload": {"last_month": months[-1]}},
        "text": showcase("slack_post_report", "root message plus one threaded reply per channel"),
        "thread": [{"title": c, "text": f"Spend ${spend[c]:,.0f}, revenue ${revenue[c]:,.0f}, ROAS {roas(c):.2f}. Updated {{{{date:{STAMP}:ago}}}}",
                    "charts": [{"title": f"{c} monthly spend", "type": "bar", "categories": months, "series": [{"name": "Spend", "values": [round(channels[c][m]["cost"]) for m in months]}]}],
                    "table": {"header": ["Month", "Clicks", "Conversions"], "rows": [[m, channels[c][m]["clicks"], channels[c][m]["conversions"]] for m in months[-3:]],
                              "caption": f"{c}, last 3 months", "style": "simple"}} for c in ranked[:3]],
    }


def check_report_northwind():
    spec = report_spec()
    out = messages.post_report(CHANNEL, **spec)
    root = fetch(out["ts"], include_all_metadata=True)
    expected = ["header", "section", "layout"] + ["data_visualization"] * len(spec["charts"]) + ["data_table", "context"]
    assert [b["type"] for b in root["blocks"]] == expected, [b["type"] for b in root["blocks"]]
    assert root.get("reply_count") == len(spec["thread"]), root.get("reply_count")
    assert root["metadata"] == spec["metadata"], root.get("metadata")
    replies = api("conversations.replies", {"channel": CHANNEL, "ts": out["ts"], "limit": 100}, get=True)["messages"][1:]
    assert [m["ts"] for m in replies] == out["reply_ts"], "stored replies differ from reply_ts"
    for section, msg in zip(spec["thread"], replies):
        have = [b["type"] for b in msg["blocks"]]
        assert have == ["section", "data_visualization", "table"], f"reply {section['title']!r}: {have}"
    assert out["permalink"].startswith("https://"), out["permalink"]
    assert "<!date^" in json.dumps(root["blocks"][-1]), "footer date marker was not expanded"
    tidy(*out["reply_ts"][::-1], out["ts"])


def check_report_with_images():
    with tempfile.TemporaryDirectory() as d:
        png = os.path.join(d, "bars.png")
        make_png(png, [5, 9, 3, 7])
        out = messages.post_report(CHANNEL, "slack_post_report e2e with images", summary=["one image in the thread"], kpis=[{"value": 4, "label": "bars"}],
                                   thread=[{"title": "Chart image", "text": "PNG from a local path", "images": [{"path": png, "alt_text": "four bars", "title": "Bars"}]}])
    try:
        reply = api("conversations.replies", {"channel": CHANNEL, "ts": out["ts"]}, get=True)["messages"][1]
        assert [b["type"] for b in reply["blocks"]] == ["section", "image"], reply["blocks"]
        file_id = reply["blocks"][1]["slack_file"]["id"]
    finally:
        for ts in out["reply_ts"]:
            delete(ts)
        delete(out["ts"])
    api("files.delete", {"file": file_id})


def check_report_bad_section_posts_nothing():
    title = f"slack_post_report e2e bad {time.time()}"
    bad_chart = {"title": "x" * 51, "type": "pie", "segments": [{"label": "a", "value": 1}]}
    for bad in ({"title": "bad chart", "charts": [bad_chart]}, {"title": "too long", "text": "x" * 3100}):
        raises(ValueError, "", lambda bad=bad: messages.post_report(CHANNEL, title, summary=["s"], thread=[{"title": "fine"}, bad]))
    recent = api("conversations.history", {"channel": CHANNEL, "limit": 30}, get=True)["messages"]
    assert not [m for m in recent if title in json.dumps(m.get("blocks", [])) or title in m.get("text", "")], "a message was posted by a rejected report"


def check_slack_validation_stops_report():
    bad = {"type": "section", "text": {"type": "bogus", "text": "x"}}
    raises(ValueError, "nothing was posted", lambda: messages._validate_with_slack("probe", [bad]))


def main():
    check("clear_showcases", live.clear_showcases)
    for name, fn in [
        ("send_update_delete", check_send_update_delete), ("thread_reply", check_thread_reply), ("permalink", check_permalink),
        ("schedule_list_delete", check_schedule_list_delete), ("draft", check_draft),
        ("validate_blocks", check_validate), ("catalog_tool", check_catalog_tool), ("catalog_validate_all", check_catalog_validates),
        ("catalog_posts", check_catalog_posts), ("catalog_file_alert_rejected", check_catalog_file_and_alert_rejected),
        ("chart_rejected_locally", check_chart_rejected_locally), ("chart_in_thread", check_chart_in_thread), ("chart_pie_bar", check_chart_pie_bar),
        ("chart_line_area", check_chart_line_area), ("chart_multi_series", check_chart_multi_series),
        ("table_data_table", check_table_data), ("table_simple", check_table_simple), ("table_date_cell", check_table_date_cell),
        ("dashboard", check_dashboard), ("dashboard_accent", check_dashboard_accent), ("dashboard_rejects", check_dashboard_rejects),
        ("dashboard_minimal", check_dashboard_minimal), ("image", check_image), ("image_big_waits", check_image_big_waits_for_processing),
        ("ephemeral", check_ephemeral), ("me_message", check_me_message), ("metadata_roundtrip", check_metadata_roundtrip),
        ("metadata_rejected_locally", check_metadata_rejected_locally), ("report_northwind", check_report_northwind),
        ("report_with_images", check_report_with_images), ("report_bad_section", check_report_bad_section_posts_nothing),
        ("report_slack_validation", check_slack_validation_stops_report),
    ]:
        check(name, fn)
    return live.finish()


if __name__ == "__main__":
    sys.exit(main())
