import io
import json
from unittest.mock import patch

import pytest

from slack_mcp import guard, webapi


def test_preflight_refuses_before_side_effect(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C_ALLOWED")
    with pytest.raises(PermissionError):
        guard.preflight_write("C_OTHER")


def test_pagination_limits_and_pages():
    with patch.object(webapi, "api") as api:
        assert webapi.paginate("files.list", "files", limit=0) == []
        api.assert_not_called()
        for limit in (-1, True):
            with pytest.raises(ValueError):
                webapi.paginate("files.list", "files", limit=limit)
        api.side_effect = [{"files": [1], "paging": {"page": 1, "pages": 2}},
                           {"files": [2], "paging": {"page": 2, "pages": 2}}]
        assert webapi.paginate("files.list", "files") == [1, 2]
        assert api.call_args.args[1]["page"] == 2


def test_structured_error():
    response = {"error": "missing_scope", "needed": "read", "response_metadata": {"warnings": ["warn"]}}
    error = webapi.SlackError("users.list", response)
    assert error.code == "missing_scope" and error.method == "users.list"
    assert error.response is response and error.warnings == ["warn"]
    assert "missing_scope (needed: read)" in str(error)


def test_explicit_bot_identity_and_form(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_BOT", "true")
    monkeypatch.setenv("SLACK_MCP_BOT_TOKEN", "test-token")
    class Response(io.BytesIO):
        headers = {}
    with patch("slack_mcp.webapi._open", return_value=Response(json.dumps({"ok": True}).encode())) as urlopen:
        webapi.api("users.list", {"limit": 4}, identity="bot", encoding="form")
        req = urlopen.call_args.args[0]
        assert req.data == b"limit=4"
        assert req.get_header("Authorization") == "Bearer test-token"
    monkeypatch.delenv("SLACK_MCP_BOT_TOKEN")
    with pytest.raises(RuntimeError, match="no Slack bot token"):
        webapi.api("users.list", identity="bot")


def test_rest_fixed_host_and_rejects_redirect(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_ENTERPRISE", "true")
    monkeypatch.setenv("SLACK_MCP_ENTERPRISE_TOKEN", "test-token")
    class Response(io.BytesIO):
        pass
    opener = webapi.urllib.request.build_opener()
    with patch("urllib.request.build_opener", return_value=opener), patch.object(opener, "open", return_value=Response(b"{}")) as call:
        assert webapi.rest("/audit/v1/logs") == {}
        assert call.call_args.args[0].full_url == "https://api.slack.com/audit/v1/logs"
    with pytest.raises(ValueError):
        webapi.rest("https://example.com/audit/v1/logs")
    with pytest.raises(ValueError):
        webapi.rest("/audit/v1/%2e%2e/secret")
    with pytest.raises(PermissionError):
        webapi._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com")


def test_profile_isolation(monkeypatch):
    from slack_mcp.config import settings
    monkeypatch.setenv("SLACK_MCP_PROFILE", "work")
    monkeypatch.setenv("SLACK_MCP_CREDENTIALS_FILE", "credentials.json")
    assert settings.credentials_file.endswith("credentials.work.json")
    assert settings.keychain_service.endswith(".work")
    monkeypatch.setenv("SLACK_MCP_PROFILE", "../bad")
    with pytest.raises(ValueError):
        _ = settings.credentials_file


def test_app_token_only_for_socket_open(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_BOT", "true")
    monkeypatch.setenv("SLACK_MCP_APP_TOKEN", "app-test")
    class Response(io.BytesIO):
        headers = {}
    with patch("slack_mcp.webapi._open", return_value=Response(b'{"ok": true}')) as call:
        webapi.api("apps.connections.open", identity="app")
        assert call.call_args.args[0].get_header("Authorization") == "Bearer app-test"
    with pytest.raises(PermissionError):
        webapi.api("users.list", identity="app")
    monkeypatch.delenv("SLACK_MCP_APP_TOKEN")
    with pytest.raises(RuntimeError, match="no Slack app token"):
        webapi.api("apps.connections.open", identity="app")


def test_read_5xx_retry_but_write_does_not(monkeypatch):
    import urllib.error
    monkeypatch.setenv("SLACK_MCP_TOKEN", "token")
    failure = urllib.error.HTTPError("u", 503, "unavailable", {}, None)
    class Response(io.BytesIO):
        headers = {}
    with patch("slack_mcp.webapi._open", side_effect=[failure, Response(b'{"ok": true}')]) as call, patch("time.sleep"):
        assert webapi.api("users.list")["ok"]
        assert call.call_count == 2
    with patch("slack_mcp.webapi._open", side_effect=failure) as call:
        with pytest.raises(urllib.error.HTTPError):
            webapi.api("chat.postMessage")
        assert call.call_count == 1


def test_webapi_opener_disables_redirect():
    with patch("urllib.request.build_opener") as builder:
        webapi._open(object(), timeout=4)
        assert isinstance(builder.call_args.args[0], webapi._NoRedirect)


def test_scim_v1_allowed(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_ENTERPRISE", "true")
    monkeypatch.setenv("SLACK_MCP_ENTERPRISE_TOKEN", "test-token")
    class Response(io.BytesIO):
        pass
    opener = webapi.urllib.request.build_opener()
    with patch("urllib.request.build_opener", return_value=opener), patch.object(opener, "open", return_value=Response(b"{}")) as call:
        webapi.rest("/scim/v1/Users")
        assert call.call_args.args[0].full_url == "https://api.slack.com/scim/v1/Users"


def test_rest_empty_response(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_ENTERPRISE", "true")
    monkeypatch.setenv("SLACK_MCP_ALLOW_ENTERPRISE_WRITES", "true")
    monkeypatch.setenv("SLACK_MCP_ENTERPRISE_TOKEN", "test-token")
    opener = webapi.urllib.request.build_opener()
    with patch("urllib.request.build_opener", return_value=opener), patch.object(opener, "open", return_value=io.BytesIO(b"")):
        assert webapi.rest("/scim/v2/Users/U1", method="DELETE") == {}


def test_configuration_identity_scoped(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_BOT", "true")
    monkeypatch.setenv("SLACK_MCP_CONFIGURATION_TOKEN", "config-test")
    class Response(io.BytesIO):
        headers = {}
    with patch("slack_mcp.webapi._open", return_value=Response(b'{"ok": true}')) as call:
        webapi.api("functions.distributions.permissions.list", identity="configuration")
        assert call.call_args.args[0].get_header("Authorization") == "Bearer config-test"
    with pytest.raises(PermissionError):
        webapi.api("users.list", identity="configuration")
    monkeypatch.delenv("SLACK_MCP_CONFIGURATION_TOKEN")
    with pytest.raises(RuntimeError, match="no Slack configuration token"):
        webapi.api("functions.distributions.permissions.list", identity="configuration")


def test_multipart_guard_before_file_read_and_bounded(monkeypatch, tmp_path):
    monkeypatch.setenv("SLACK_MCP_ENABLE_BOT", "true")
    monkeypatch.setenv("SLACK_MCP_BOT_TOKEN", "bot-test")
    path = tmp_path / "preview.png"
    path.write_bytes(b"image data")
    class Response(io.BytesIO):
        headers = {}
    with patch("slack_mcp.webapi._open", return_value=Response(b'{"ok": true}')) as call:
        webapi.api("files.remote.add", {"external_id": "x"}, identity="bot", encoding="multipart", files={"preview_image": path})
        req = call.call_args.args[0]
        assert b'image data' in req.data and 'multipart/form-data' in req.get_header("Content-type")
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    with patch("builtins.open") as opened, pytest.raises(PermissionError):
        webapi.api("files.remote.add", identity="bot", encoding="multipart", files={"preview_image": path})
    opened.assert_not_called()
    monkeypatch.delenv("SLACK_MCP_READ_ONLY")
    path.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="5 MiB"):
        webapi.api("files.remote.add", identity="bot", encoding="multipart", files={"preview_image": path})


@pytest.mark.parametrize("method", ["files.info", "files.remote.info", "canvases.getContent", "canvases.sections.lookup",
                                    "slackLists.items.list", "slackLists.items.info", "slackLists.items.comments.list",
                                    "slackLists.download.start", "slackLists.download.get"])
def test_object_reads_refused_without_verifiable_channel(monkeypatch, method):
    monkeypatch.setenv("SLACK_MCP_READ_CHANNELS", "C_ALLOWED")
    with patch("slack_mcp.webapi._open") as opener, pytest.raises(PermissionError, match="cannot verify the channel"):
        webapi.api(method, {"channel": "C_ALLOWED", "file": "F1"})
    opener.assert_not_called()


def test_allowed_channel_read_and_user_metadata(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_CHANNELS", "C_ALLOWED")
    guard.check("conversations.history", {"channel": "C_ALLOWED"})
    guard.check("users.info", {"user": "U1"})
    with pytest.raises(PermissionError):
        guard.check("conversations.history", {"channel": "C_OTHER"})
