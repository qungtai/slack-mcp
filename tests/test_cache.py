"""Offline tests for the response cache: expiry, errors, writes, token isolation and the wiring in webapi.api()."""
import io
import json
from unittest import mock

import pytest

from slack_mcp import cache, webapi


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN", "xoxp-test")


class Resp(io.BytesIO):
    headers = {"x-oauth-scopes": "users:read"}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply(body):
    return Resp(json.dumps(body).encode())


def test_a_read_is_served_from_the_cache_on_the_second_call():
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": True, "value": 1})) as urlopen:
        first = webapi.api("users.info", {"user": "U1"}, get=True)
        second = webapi.api("users.info", {"user": "U1"}, get=True)
    assert first == second == {"ok": True, "value": 1}
    assert urlopen.call_count == 1


def test_different_parameters_are_cached_separately():
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": True})) as urlopen:
        webapi.api("users.info", {"user": "U1"}, get=True)
        webapi.api("users.info", {"user": "U2"}, get=True)
    assert urlopen.call_count == 2


def test_an_expired_entry_is_fetched_again(monkeypatch):
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": True, "value": 1})) as urlopen:
        webapi.api("users.info", {"user": "U1"}, get=True)
        with mock.patch.object(cache.time, "time", return_value=cache.time.time() + cache.STABLE_TTL_S + 1):
            webapi.api("users.info", {"user": "U1"}, get=True)
    assert urlopen.call_count == 2


def test_a_failed_response_is_never_cached():
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": False, "error": "not_found"})):
        with pytest.raises(RuntimeError):
            webapi.api("users.info", {"user": "U1"}, get=True)
    assert cache.get("xoxp-test", "users.info", {"user": "U1"}) is None


def test_a_write_is_never_cached():
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": True, "ts": "1.2"})) as urlopen:
        webapi.api("chat.postMessage", {"channel": "C1", "text": "hi"})
        webapi.api("chat.postMessage", {"channel": "C1", "text": "hi"})
    assert urlopen.call_count == 2


def test_one_token_never_sees_another_tokens_entries():
    cache.put("xoxp-one", "users.info", {"user": "U1"}, {"ok": True, "who": "one"})
    assert cache.get("xoxp-two", "users.info", {"user": "U1"}) is None
    assert cache.get("xoxp-one", "users.info", {"user": "U1"}) == {"ok": True, "who": "one"}


def test_the_cache_ttl_follows_the_method_and_the_environment(monkeypatch):
    assert cache.ttl("users.info") == cache.STABLE_TTL_S
    assert cache.ttl("conversations.history") == cache.READ_TTL_S
    monkeypatch.setenv("SLACK_MCP_CACHE_TTL", "0")
    assert cache.ttl("users.info") == 0
    assert cache.get("xoxp-test", "users.info", {"user": "U1"}) is None
    monkeypatch.setenv("SLACK_MCP_CACHE_TTL", "60")
    assert cache.ttl("conversations.history") == 60


def test_a_zero_ttl_disables_the_cache_entirely(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_CACHE_TTL", "0")
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": True, "value": 1})) as urlopen:
        webapi.api("users.info", {"user": "U1"}, get=True)
        webapi.api("users.info", {"user": "U1"}, get=True)
    assert urlopen.call_count == 2


def test_the_guard_still_refuses_a_cached_read(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_CHANNELS", "C2")
    with mock.patch("slack_mcp.webapi._open", side_effect=lambda *a, **k: reply({"ok": True, "messages": []})):
        with pytest.raises(PermissionError):
            webapi.api("conversations.history", {"channel": "C1"}, get=True)
    assert cache.get("xoxp-test", "conversations.history", {"channel": "C1"}) is None


def test_clear_empties_the_store():
    cache.put("xoxp-test", "users.info", {"user": "U1"}, {"ok": True})
    assert cache.clear() == 1
    assert cache.get("xoxp-test", "users.info", {"user": "U1"}) is None
    assert cache.clear() == 0


def test_the_cache_tool_only_touches_local_state():
    from slack_mcp.tools import diagnostics
    cache.put("xoxp-test", "users.info", {"user": "U1"}, {"ok": True})
    assert diagnostics.cache_clear() == {"cleared": 1}
    assert "slack_cache_clear" not in diagnostics.READ_ONLY
    assert "slack_cache_clear" not in diagnostics.DESTRUCTIVE
