"""Offline tests for the browser-session transport, its guard integration, the toolset gate and every session tool."""
import io
import json
import urllib.parse
from unittest import mock

import pytest

from slack_mcp import session, tools, webapi
from slack_mcp.tools import session_tools
from slack_mcp.webapi import SlackError


class Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply(body):
    return Resp(json.dumps(body).encode())


@pytest.fixture
def creds(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_SESSION_TOKEN", "xoxc-test")
    monkeypatch.setenv("SLACK_MCP_SESSION_COOKIE", "xoxd-test")


def sent(call_args):
    req = call_args.args[0]
    return req, dict(urllib.parse.parse_qsl(req.data.decode()))


# --- transport ---------------------------------------------------------------

def test_post_sends_bearer_cookie_and_form_body(creds):
    with mock.patch("slack_mcp.session._open", return_value=reply({"ok": True, "counts": []})) as urlopen:
        out = session.call("client.counts", {"thread_count_by_last_read": True, "cursor": None})
    req, body = sent(urlopen.call_args)
    assert out["ok"] is True
    assert req.full_url == "https://slack.com/api/client.counts"
    assert req.get_header("Authorization") == "Bearer xoxc-test"
    assert req.get_header("Cookie") == "d=xoxd-test"
    assert req.get_header("Content-type") == "application/x-www-form-urlencoded"
    assert body == {"thread_count_by_last_read": "true"}  # None dropped, bool JSON-encoded
    assert urlopen.call_args.kwargs == {"timeout": 30}


def test_lists_are_json_encoded_in_the_form_body(creds):
    with mock.patch("slack_mcp.session._open", return_value=reply({"ok": True})) as urlopen:
        session.call("drafts.create", {"destinations": [{"channel_id": "C1"}]})
    _, body = sent(urlopen.call_args)
    assert json.loads(body["destinations"]) == [{"channel_id": "C1"}]


def test_missing_credentials_raise_before_any_network_call():
    with mock.patch("slack_mcp.session._open") as urlopen:
        with pytest.raises(session.SessionError, match="SLACK_MCP_SESSION_TOKEN"):
            session.call("client.counts")
    urlopen.assert_not_called()


def test_partial_credentials_are_not_enough(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_SESSION_TOKEN", "xoxc-test")
    assert not session.configured()


@pytest.mark.parametrize("error", ["not_authed", "invalid_auth", "token_expired"])
def test_expired_credentials_name_the_fix(creds, error):
    with mock.patch("slack_mcp.session._open", return_value=reply({"ok": False, "error": error})):
        with pytest.raises(session.SessionError, match=r"supply a fresh SLACK_MCP_SESSION_TOKEN"):
            session.call("client.counts")


def test_other_slack_errors_raise_slack_error(creds):
    with mock.patch("slack_mcp.session._open", return_value=reply({"ok": False, "error": "unknown_method"})):
        with pytest.raises(SlackError, match="slack today.items.list failed: unknown_method"):
            session.call("today.items.list")


def test_transport_uses_the_shared_no_redirect_opener():
    assert session._open is webapi._open


# --- guard integration ---------------------------------------------------------

def test_write_outside_the_allowlist_is_blocked_before_any_network_call(creds, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    with mock.patch("slack_mcp.session._open") as urlopen:
        with pytest.raises(PermissionError, match="SLACK_MCP_WRITE_CHANNELS"):
            session.call("drafts.create", {"destinations": [{"channel_id": "C2"}], "blocks": []})
        with pytest.raises(PermissionError, match="SLACK_MCP_WRITE_CHANNELS"):
            session.call("subscriptions.thread.mark", {"channel": "C2", "thread_ts": "1.2", "ts": "1.2", "read": True})
    urlopen.assert_not_called()


def test_write_inside_the_allowlist_passes(creds, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    with mock.patch("slack_mcp.session._open", return_value=reply({"ok": True})) as urlopen:
        session.call("subscriptions.thread.mark", {"channel": "C1", "thread_ts": "1.2", "ts": "1.2", "read": True})
    urlopen.assert_called_once()


def test_a_call_that_names_no_channel_fails_closed_under_a_channel_list(creds, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_CHANNELS", "C1")
    with mock.patch("slack_mcp.session._open") as urlopen:
        for method in ("client.counts", "activity.feed", "ai.alpha.summarize.unreadsSnapshot", "drafts.list",
                       "saved.list", "subscriptions.thread.getView", "search.modules.messages"):
            with pytest.raises(PermissionError, match="SLACK_MCP_READ_CHANNELS"):
                session.call(method)
    urlopen.assert_not_called()


def test_a_write_that_names_no_channel_fails_closed_under_a_write_list(creds, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    with mock.patch("slack_mcp.session._open") as urlopen:
        for method in ("drafts.delete", "saved.add", "saved.delete"):
            with pytest.raises(PermissionError, match="SLACK_MCP_WRITE_CHANNELS"):
                session.call(method, {"item_id": "C1", "item_type": "message", "ts": "1.2"})
    urlopen.assert_not_called()


def test_a_channel_scoped_call_still_passes_under_a_list(creds, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    with mock.patch("slack_mcp.session._open", side_effect=lambda *a, **k: reply({"ok": True})) as urlopen:
        session.call("drafts.create", {"destinations": [{"channel_id": "C1"}], "blocks": []})
        session.call("drafts.update", {"destinations": [{"channel_id": "C1"}], "blocks": [], "draft_id": "D1", "client_last_updated_ts": "1.2"})
    assert urlopen.call_count == 2


def test_no_channel_list_means_no_refusal(creds):
    with mock.patch("slack_mcp.session._open", side_effect=lambda *a, **k: reply({"ok": True})) as urlopen:
        session.call("client.counts")
        session.call("drafts.list")
    assert urlopen.call_count == 2


def test_session_reads_count_as_reads_under_read_only(creds, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    with mock.patch("slack_mcp.session._open", side_effect=lambda *a, **k: reply({"ok": True})) as urlopen:
        for method in ("client.counts", "activity.feed", "ai.alpha.summarize.unreadsSnapshot", "drafts.list", "saved.list",
                       "subscriptions.thread.getView", "search.modules.messages"):
            session.call(method)
    assert urlopen.call_count == 7
    with mock.patch("slack_mcp.session._open") as urlopen:
        for method in ("drafts.update", "drafts.delete", "saved.add", "saved.delete", "subscriptions.thread.mark"):
            with pytest.raises(PermissionError, match="read-only"):
                session.call(method, {"channel": "C1"})
    urlopen.assert_not_called()


# --- toolset gating --------------------------------------------------------------

def test_session_toolset_is_hidden_without_credentials():
    registry, read_only, destructive, errors = tools.load()
    assert not [n for n, entry in registry.items() if entry[3] == "session"]
    assert "slack_unreads" not in registry
    assert errors == []
    assert "slack_drafts" not in destructive and "slack_unreads" not in read_only


def test_session_toolset_loads_when_both_values_exist(creds):
    registry, read_only, destructive, errors = tools.load()
    names = {n for n, entry in registry.items() if entry[3] == "session"}
    assert names == {"slack_unreads", "slack_activity", "slack_drafts", "slack_saved_items",
                     "slack_ai_summary", "slack_thread_inbox", "slack_search_workspace"}
    assert {"slack_unreads", "slack_activity", "slack_ai_summary", "slack_search_workspace"} <= read_only
    assert {"slack_drafts", "slack_saved_items"} <= destructive
    assert not names & (read_only & destructive)  # no tool is both
    assert errors == []
    for name in names:
        assert "undocumented browser-session API" in registry[name][1]


def test_toolsets_variable_can_exclude_or_select_session(creds):
    registry, _, _, _ = tools.load({"messages"})
    assert not [n for n, entry in registry.items() if entry[3] == "session"]
    registry, _, _, errors = tools.load({"session"})
    assert {entry[3] for entry in registry.values()} == {"session"} and errors == []


def test_unknown_toolset_error_still_names_session_as_known():
    _, _, _, errors = tools.load({"session", "nope"})
    assert errors == ["SLACK_MCP_TOOLSETS: unknown toolset nope"]


# --- tools ---------------------------------------------------------------------

def run(fn, **kw):
    calls = []

    def call(method, payload=None):
        calls.append((method, payload))
        return {"ok": True}

    with mock.patch.object(session_tools, "call", call):
        out = fn(**kw)
    assert out == {"ok": True}
    return calls


def test_unreads_and_ai_summary_endpoints():
    assert run(session_tools.unreads) == [("client.counts", None)]
    assert run(session_tools.ai_summary) == [("ai.alpha.summarize.unreadsSnapshot", None)]


def test_activity_defaults_to_the_full_chrono_feed():
    (method, payload), = run(session_tools.activity, limit=10, cursor="abc")
    assert method == "activity.feed"
    assert payload["mode"] == "chrono_v1" and payload["limit"] == 10 and payload["cursor"] == "abc"
    assert "dm" in payload["types"] and "thread_v2" in payload["types"]


def test_drafts_list_create_and_update():
    assert run(session_tools.drafts, action="list", is_active=True) == [("drafts.list", {"is_active": True, "limit": None})]
    (method, payload), = run(session_tools.drafts, action="create", channel_id="C1", text="hi", thread_ts="1.2", broadcast=True)
    assert method == "drafts.create"
    assert payload["destinations"] == [{"channel_id": "C1", "thread_ts": "1.2", "broadcast": True}]
    assert payload["blocks"][0]["elements"][0]["elements"] == [{"type": "text", "text": "hi"}]
    assert payload["is_from_composer"] is True and payload["client_msg_id"]
    (method, payload), = run(session_tools.drafts, action="update", draft_id="D1", channel_id="C1", text="x", client_last_updated_ts="9.1234")
    assert method == "drafts.update" and payload["draft_id"] == "D1"
    assert payload["client_last_updated_ts"] == "9.1234000"  # padded to 7 decimals


def test_drafts_delete_fetches_the_timestamp_when_omitted():
    calls = []

    def call(method, payload=None):
        calls.append((method, payload))
        if method == "drafts.list":
            return {"ok": True, "drafts": [{"id": "D1", "last_updated_ts": "5.1"}]}
        return {"ok": True}

    with mock.patch.object(session_tools, "call", call):
        session_tools.drafts(action="delete", draft_id="D1")
        with pytest.raises(ValueError, match="draft D2 not found"):
            session_tools.drafts(action="delete", draft_id="D2")
    assert calls[0] == ("drafts.list", None)
    assert calls[1] == ("drafts.delete", {"draft_id": "D1", "client_last_updated_ts": "5.1000000"})


def test_drafts_validates_actions_and_required_fields():
    with pytest.raises(ValueError, match="action=create needs text"):
        run(session_tools.drafts, action="create", channel_id="C1")
    with pytest.raises(ValueError, match="action=update needs"):
        run(session_tools.drafts, action="update", draft_id="D1")
    with pytest.raises(ValueError, match="action must be one of"):
        run(session_tools.drafts, action="send")


def test_saved_items_actions():
    assert run(session_tools.saved_items, action="list", cursor="c") == [("saved.list", {"cursor": "c", "limit": None})]
    assert run(session_tools.saved_items, action="add", item_type="message", item_id="C1", ts="1.2") == [
        ("saved.add", {"item_type": "message", "item_id": "C1", "ts": "1.2", "date_due": None})]
    assert run(session_tools.saved_items, action="delete", item_type="message", item_id="C1", ts="1.2") == [
        ("saved.delete", {"item_type": "message", "item_id": "C1", "ts": "1.2"})]
    with pytest.raises(ValueError, match="action=add needs ts"):
        run(session_tools.saved_items, action="add", item_type="message", item_id="C1")
    with pytest.raises(ValueError, match="action must be one of"):
        run(session_tools.saved_items, action="get")


def test_thread_inbox_view_and_mark():
    assert run(session_tools.thread_inbox, action="view", limit=5) == [("subscriptions.thread.getView", {"limit": 5})]
    assert run(session_tools.thread_inbox, action="mark", channel="C1", thread_ts="1.2", ts="1.3", read=False) == [
        ("subscriptions.thread.mark", {"channel": "C1", "thread_ts": "1.2", "ts": "1.3", "read": False})]
    with pytest.raises(ValueError, match="action=mark needs ts"):
        run(session_tools.thread_inbox, action="mark", channel="C1", thread_ts="1.2")
    with pytest.raises(ValueError, match="action must be one of"):
        run(session_tools.thread_inbox, action="list")


def test_search_workspace_maps_each_module():
    for module in ("messages", "files", "channels", "people"):
        assert run(session_tools.search_workspace, module=module, query="q", count=5) == [
            (f"search.modules.{module}", {"query": "q", "cursor": None, "count": 5})]
    with pytest.raises(ValueError, match="module must be one of"):
        run(session_tools.search_workspace, module="dms", query="q")
