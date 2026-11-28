import json
import re
import urllib.parse
from unittest import mock

import pytest

from slack_mcp import auth, cli, manifest


def run(argv):
    return cli.main(argv)


def test_manifest_lists_every_scope_once_and_uses_the_port(capsys):
    with pytest.raises(SystemExit) as e:
        run(["manifest", "--port", "4000"])
    assert e.value.code == 0
    data = json.loads(capsys.readouterr().out)
    scopes = data["oauth_config"]["scopes"]["user"]
    assert len(scopes) == len(set(scopes)) and "chat:write" in scopes and "canvases:write" in scopes
    assert data["oauth_config"]["redirect_urls"] == ["http://localhost:4000/callback"]
    assert data["oauth_config"]["pkce_enabled"] is True
    assert data["display_information"]["name"] == "Slack MCP"


def test_manifest_has_no_ids_or_urls_beyond_the_redirect():
    text = json.dumps(manifest.build())
    assert not re.search(r"\b[ACDGTU][0-9A-Z]{8,}\b", text)
    assert text.count("http") == 1


def test_tools_listing_marks_flags(capsys):
    with pytest.raises(SystemExit):
        run(["tools"])
    out = capsys.readouterr().out
    assert re.search(r"^-D admin\s+slack_api_call$", out, re.M)


def test_tools_markdown_documents_parameters(capsys):
    with pytest.raises(SystemExit):
        run(["tools", "--markdown"])
    out = capsys.readouterr().out
    assert out.startswith("# Tools") and "### `slack_api_call`" in out and "- `method` (string, required): e.g. team.info" in out


def fake_request(headers=None, **resp):
    return mock.patch.object(cli, "request", return_value=({"ok": True, **resp}, headers or {"x-oauth-scopes": "chat:write,users:read"}))


def test_status_prints_identity_and_scopes_but_not_the_token(capsys, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN", "xoxp-secret")
    with fake_request(team="Northwind", team_id="T1", user="ada", user_id="U1"), pytest.raises(SystemExit):
        run(["auth", "status"])
    out = capsys.readouterr().out
    assert "Northwind" in out and "ada" in out and "chat:write, users:read" in out and "xoxp-secret" not in out


def test_doctor_reports_missing_scopes_and_fails(capsys, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN", "xoxp-secret")
    with fake_request(team="Northwind", user="ada"), mock.patch.object(cli, "_plot_renderer", return_value="stub"), pytest.raises(SystemExit) as e:
        run(["doctor"])
    out = capsys.readouterr().out
    assert e.value.code == 1 and "FAIL  token" in out and "lacks" in out and "info  guard: writes: unrestricted" in out
    assert "xoxp-secret" not in out


def test_doctor_passes_with_all_scopes(capsys, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN", "xoxp-secret")
    headers = {"x-oauth-scopes": ",".join(manifest.USER_SCOPES)}
    with fake_request(headers, team="Northwind", user="ada"), mock.patch.object(cli, "_plot_renderer", return_value="stub"), \
            mock.patch.object(cli.tools, "load", return_value=({"t": 1}, set(), set(), [])), pytest.raises(SystemExit) as e:
        run(["doctor"])
    assert e.value.code == 0
    assert "FAIL" not in capsys.readouterr().out


def test_login_builds_a_pkce_url_exchanges_the_code_and_stores_everything(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SLACK_MCP_CREDENTIALS_FILE", str(tmp_path / "credentials.json"))
    monkeypatch.setenv("SLACK_MCP_LOCK_PATH", str(tmp_path / "token.lock"))
    monkeypatch.setenv("SLACK_MCP_CLIENT_ID", "cid")
    monkeypatch.setenv("SLACK_MCP_CLIENT_SECRET", "sec")
    opened = []
    reply = mock.MagicMock()
    reply.__enter__.return_value = reply
    reply.read.return_value = json.dumps({"ok": True, "authed_user": {"access_token": "xoxp-new", "refresh_token": "r1", "expires_in": 43200,
                                                                     "scope": "chat:write,users:read"}}).encode()
    with mock.patch.object(cli.webbrowser, "open", side_effect=opened.append), mock.patch.object(cli, "_wait_for_code", return_value="the-code"), \
            mock.patch("urllib.request.urlopen", return_value=reply) as urlopen, pytest.raises(SystemExit) as e:
        run(["auth", "login", "--port", "4000"])
    assert e.value.code == 0
    query = urllib.parse.parse_qs(urllib.parse.urlparse(opened[0]).query)
    assert query["client_id"] == ["cid"] and query["code_challenge_method"] == ["S256"] and query["redirect_uri"] == ["http://localhost:4000/callback"]
    assert query["user_scope"] == [",".join(manifest.USER_SCOPES)]
    form = urllib.parse.parse_qs(urlopen.call_args.args[0].data.decode())
    assert form["code"] == ["the-code"] and form["client_secret"] == ["sec"] and len(form["code_verifier"][0]) > 43
    saved = json.load(open(tmp_path / "credentials.json"))
    assert saved["user_token"] == "xoxp-new" and saved["user_refresh_token"] == "r1" and saved["client_id"] == "cid" and saved["client_secret"] == "sec"
    assert "xoxp-new" not in capsys.readouterr().out
    assert auth.get_token() == "xoxp-new"


def test_login_failure_exits_with_a_message(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_CLIENT_ID", "cid")
    monkeypatch.setenv("SLACK_MCP_CLIENT_SECRET", "sec")
    with mock.patch.object(cli.webbrowser, "open"), mock.patch.object(cli, "_wait_for_code", side_effect=RuntimeError("no authorization code: timed out")), \
            pytest.raises(SystemExit) as e:
        run(["auth", "login"])
    assert "timed out" in str(e.value.code)
