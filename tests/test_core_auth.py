import json
import os
import stat
import sys
import time
from unittest import mock

import pytest

from slack_mcp import auth


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "conf" / "credentials.json"
    monkeypatch.setenv("SLACK_MCP_CREDENTIALS_FILE", str(path))
    monkeypatch.setenv("SLACK_MCP_LOCK_PATH", str(tmp_path / "cache" / "token.lock"))
    return path


def seed(path, **values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values))


def refresh_reply(**fields):
    resp = mock.MagicMock()
    resp.__enter__.return_value = resp
    resp.read.return_value = json.dumps({"ok": True, **fields}).encode()
    return resp


def test_static_token_wins(store, monkeypatch):
    seed(store, user_token="from-store", user_token_expires_at="9999999999")
    monkeypatch.setenv("SLACK_MCP_TOKEN", "xoxp-env")
    assert auth.get_token() == "xoxp-env"
    assert auth.token_source() == "env"


def test_missing_token_says_how_to_fix_it(store):
    with pytest.raises(RuntimeError, match="slack-mcp auth login"):
        auth.get_token()


def test_fresh_token_is_returned_without_refresh(store):
    seed(store, user_token="xoxp-1", user_refresh_token="r1", user_token_expires_at=str(int(time.time()) + 3600))
    with mock.patch("urllib.request.urlopen") as urlopen:
        assert auth.get_token() == "xoxp-1"
    urlopen.assert_not_called()


def test_expiring_token_refreshes_and_writes_back_all_three_values(store, monkeypatch):
    seed(store, user_token="old", user_refresh_token="r1", user_token_expires_at=str(int(time.time()) + 60), client_id="cid", client_secret="sec")
    reply = {"ok": True, "authed_user": {}, "access_token": "new", "refresh_token": "r2", "expires_in": 43200}
    with mock.patch("urllib.request.urlopen", return_value=refresh_reply(**reply)) as urlopen:
        assert auth.get_token() == "new"
    form = urlopen.call_args.args[0].data.decode()
    assert "grant_type=refresh_token" in form and "refresh_token=r1" in form and "client_id=cid" in form and "client_secret=sec" in form
    saved = json.loads(store.read_text())
    assert saved["user_token"] == "new" and saved["user_refresh_token"] == "r2"
    assert abs(int(saved["user_token_expires_at"]) - (time.time() + 43200)) < 5
    assert saved["client_id"] == "cid" and saved["client_secret"] == "sec"


def test_refresh_reads_tokens_nested_under_authed_user(store):
    seed(store, user_token="old", user_refresh_token="r1", user_token_expires_at="1", client_id="c", client_secret="s")
    nested = {"authed_user": {"access_token": "new", "refresh_token": "r2", "expires_in": 100}}
    with mock.patch("urllib.request.urlopen", return_value=refresh_reply(**nested)):
        assert auth.get_token() == "new"
    assert json.loads(store.read_text())["user_refresh_token"] == "r2"


def test_failed_refresh_raises_without_touching_the_store(store):
    seed(store, user_token="old", user_refresh_token="r1", user_token_expires_at="1")
    resp = mock.MagicMock()
    resp.__enter__.return_value = resp
    resp.read.return_value = b'{"ok": false, "error": "invalid_refresh_token"}'
    with mock.patch("urllib.request.urlopen", return_value=resp):
        with pytest.raises(RuntimeError, match="invalid_refresh_token"):
            auth.get_token()
    assert json.loads(store.read_text())["user_token"] == "old"


def test_token_without_refresh_token_never_refreshes(store):
    seed(store, user_token="xoxp-1", user_token_expires_at="1")
    with mock.patch("urllib.request.urlopen") as urlopen:
        assert auth.get_token() == "xoxp-1"
    urlopen.assert_not_called()


def test_store_tokens_defaults_to_a_long_expiry_for_non_rotating_tokens(store):
    auth.store_tokens("xoxp-1")
    saved = json.loads(store.read_text())
    assert saved["user_token"] == "xoxp-1" and saved["user_refresh_token"] == ""
    assert int(saved["user_token_expires_at"]) > time.time() + 5 * 365 * 86400


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_credentials_file_is_private(store):
    auth.write("user_token", "xoxp-1")
    assert stat.S_IMODE(os.stat(store).st_mode) == 0o600


def test_env_client_credentials_override_the_store(store, monkeypatch):
    seed(store, client_id="stored", client_secret="stored-secret")
    assert auth.client_credentials() == ("stored", "stored-secret")
    monkeypatch.setenv("SLACK_MCP_CLIENT_ID", "env")
    assert auth.client_credentials() == ("env", "stored-secret")


def test_keychain_store_uses_the_configured_service(monkeypatch, tmp_path):
    monkeypatch.setenv("SLACK_MCP_TOKEN_STORE", "keychain")
    monkeypatch.setenv("SLACK_MCP_KEYCHAIN_SERVICE", "my-service")
    monkeypatch.setenv("SLACK_MCP_LOCK_PATH", str(tmp_path / "lock"))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(auth, "_lock", lambda _: None)
    with mock.patch("subprocess.run", side_effect=[mock.Mock(returncode=0, stdout='{"user_token": "tok"}'),
                                                  mock.Mock(returncode=0, stdout='{"user_token": "tok"}'), mock.Mock()]) as run:
        assert auth.read("user_token") == "tok"
        auth.write("user_token", "new")
    assert all("my-service" in c.args[0] for c in run.call_args_list)
    assert json.loads(run.call_args.args[0][-1])["user_token"] == "new"


def test_keychain_is_refused_off_macos(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN_STORE", "keychain")
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="only works on macOS"):
        auth.read("user_token")


def test_unknown_store_is_rejected(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_TOKEN_STORE", "vault")
    with pytest.raises(RuntimeError, match="keychain or file"):
        auth.read("user_token")


def test_concurrent_credential_write_preserves_token_bundle(store, monkeypatch):
    import threading

    seed(store, client_id="old")
    entered, release, started, finished = (threading.Event() for _ in range(4))
    real_read = auth._file_data
    first = True

    def delayed_read():
        nonlocal first
        data = real_read()
        if first:
            first = False
            entered.set()
            assert release.wait(5)
        return data

    monkeypatch.setattr(auth, "_file_data", delayed_read)
    errors = []

    def run(fn):
        try:
            fn()
        except Exception as exc:
            errors.append(exc)

    one = threading.Thread(target=run, args=(lambda: auth.store_tokens("new", "refresh", 3600),))
    def write_client():
        started.set()
        auth.write("client_id", "new-client")
        finished.set()

    two = threading.Thread(target=run, args=(write_client,))
    one.start()
    assert entered.wait(5)
    two.start()
    assert started.wait(5)
    assert not finished.wait(0.2)
    release.set()
    one.join(10)
    two.join(10)
    assert not one.is_alive() and not two.is_alive() and not errors
    saved = json.loads(store.read_text())
    assert saved["user_token"] == "new" and saved["user_refresh_token"] == "refresh"
    assert saved["client_id"] == "new-client"


def test_complete_login_bundle_and_relative_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SLACK_MCP_CREDENTIALS_FILE", "credentials.json")
    monkeypatch.setenv("SLACK_MCP_LOCK_PATH", "token.lock")
    auth.store_tokens("token", "refresh", 3600, client_id="client", client_secret="secret")
    saved = json.loads((tmp_path / "credentials.json").read_text())
    assert {key: saved[key] for key in ("user_token", "user_refresh_token", "client_id", "client_secret")} == {
        "user_token": "token", "user_refresh_token": "refresh", "client_id": "client", "client_secret": "secret"}
