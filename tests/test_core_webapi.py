import io
import json
import urllib.error
from unittest import mock

import pytest

from slack_mcp import webapi


class Resp(io.BytesIO):
    headers = {"x-oauth-scopes": "chat:write,users:read"}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply(body):
    return Resp(json.dumps(body).encode())


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN", "xoxp-test")


def test_post_sends_json_with_bearer_and_drops_none():
    with mock.patch("urllib.request.urlopen", return_value=reply({"ok": True, "ts": "1.2"})) as urlopen:
        out = webapi.api("chat.postMessage", {"channel": "C1", "text": "hi", "thread_ts": None})
    req = urlopen.call_args.args[0]
    assert out["ts"] == "1.2"
    assert req.full_url == "https://slack.com/api/chat.postMessage"
    assert req.get_header("Authorization") == "Bearer xoxp-test"
    assert json.loads(req.data) == {"channel": "C1", "text": "hi"}


def test_get_encodes_lists_as_json_in_the_query():
    with mock.patch("urllib.request.urlopen", return_value=reply({"ok": True})) as urlopen:
        webapi.api("users.info", {"user": "U1", "include": ["a", "b"]}, get=True)
    assert urlopen.call_args.args[0].full_url == "https://slack.com/api/users.info?user=U1&include=%5B%22a%22%2C+%22b%22%5D"


def test_slack_errors_name_the_method_and_needed_scope():
    body = {"ok": False, "error": "missing_scope", "needed": "chat:write"}
    with mock.patch("urllib.request.urlopen", return_value=reply(body)):
        with pytest.raises(RuntimeError, match=r"slack chat.postMessage failed: missing_scope \(needed: chat:write\)"):
            webapi.api("chat.postMessage", {"channel": "C1"})


def test_rate_limit_retries_once():
    limited = urllib.error.HTTPError("u", 429, "slow down", {"Retry-After": "0"}, None)
    with mock.patch("urllib.request.urlopen", side_effect=[limited, reply({"ok": True})]) as urlopen, mock.patch("time.sleep") as sleep:
        webapi.api("users.list", get=True)
    assert urlopen.call_count == 2
    sleep.assert_called_once_with(0)


def test_second_rate_limit_raises():
    limited = urllib.error.HTTPError("u", 429, "slow down", {"Retry-After": "0"}, None)
    with mock.patch("urllib.request.urlopen", side_effect=[limited, limited]), mock.patch("time.sleep"):
        with pytest.raises(urllib.error.HTTPError):
            webapi.api("users.list", get=True)


def test_guard_runs_before_any_network_call(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    with mock.patch("urllib.request.urlopen") as urlopen:
        with pytest.raises(PermissionError, match="SLACK_MCP_WRITE_CHANNELS"):
            webapi.api("chat.postMessage", {"channel": "C2", "text": "x"})
    urlopen.assert_not_called()


def test_request_returns_headers():
    with mock.patch("urllib.request.urlopen", return_value=reply({"ok": True})):
        _, headers = webapi.request("auth.test", get=True)
    assert headers["x-oauth-scopes"] == "chat:write,users:read"


def test_paginate_follows_cursors_and_honours_limit():
    pages = [reply({"ok": True, "items": [1, 2], "response_metadata": {"next_cursor": "n"}}), reply({"ok": True, "items": [3, 4]})]
    with mock.patch("urllib.request.urlopen", side_effect=pages) as urlopen:
        assert webapi.paginate("x.list", "items") == [1, 2, 3, 4]
    assert "cursor=n" in urlopen.call_args.args[0].full_url
    with mock.patch("urllib.request.urlopen", side_effect=[reply({"ok": True, "items": [1, 2], "response_metadata": {"next_cursor": "n"}})]):
        assert webapi.paginate("x.list", "items", limit=1) == [1]
