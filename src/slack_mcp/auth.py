"""Slack token source: a static SLACK_MCP_TOKEN, or a credential store (keychain or file) refreshed when close to expiry.

Rotating tokens last 12 h. Refresh takes a file lock, then writes the new token, refresh token and expiry back to
the store, so several programs can share one login.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from .config import settings

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

TOKEN_URL = "https://slack.com/api/oauth.v2.user.access"
REFRESH_MARGIN_S = 15 * 60
KEYS = ("user_token", "user_refresh_token", "user_token_expires_at", "client_id", "client_secret")
NO_EXPIRY_S = 10 * 365 * 86400


def _kc_read(account):
    if sys.platform != "darwin":
        raise RuntimeError("SLACK_MCP_TOKEN_STORE=keychain only works on macOS; use file")
    r = subprocess.run(["security", "find-generic-password", "-s", settings.keychain_service, "-a", account, "-w"],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _kc_write(account, value):
    subprocess.run(["security", "add-generic-password", "-U", "-s", settings.keychain_service, "-a", account, "-w", value],
                   check=True, capture_output=True)


def _file_data():
    try:
        with open(settings.credentials_file, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def _file_write_bundle(values):
    """Atomic: write a private temp file next to the target, then replace."""
    path = settings.credentials_file
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".credentials-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({**_file_data(), **values}, fh, indent=2)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def read(account):
    if settings.token_store == "keychain":
        if account in KEYS:
            bundle = _kc_read("user_token_bundle")
            if bundle:
                values = json.loads(bundle)
                if account in values:
                    return str(values[account])
        return _kc_read(account)
    if settings.token_store == "file":
        return str(_file_data().get(account, ""))
    raise RuntimeError(f"SLACK_MCP_TOKEN_STORE must be keychain or file, got {settings.token_store!r}")


def write(account, value):
    if account in KEYS:
        store_credentials({account: value})
    elif settings.token_store == "keychain":
        _kc_write(account, value)
    elif settings.token_store == "file":
        os.makedirs(os.path.dirname(settings.lock_path) or ".", exist_ok=True)
        with open(settings.lock_path, "w") as lock:
            _lock(lock)
            _file_write_bundle({account: value})
    else:
        raise RuntimeError(f"SLACK_MCP_TOKEN_STORE must be keychain or file, got {settings.token_store!r}")


def _store_tokens_unlocked(token, refresh_token=None, expires_in=0, *, client_id=None, client_secret=None):
    values = {
        "user_token": token,
        "user_refresh_token": refresh_token or "",
        "user_token_expires_at": str(int(time.time()) + (int(expires_in or 0) or NO_EXPIRY_S)),
    }
    if client_id is not None:
        values["client_id"] = client_id
    if client_secret is not None:
        values["client_secret"] = client_secret
    _store_credentials_unlocked(values)


def _store_credentials_unlocked(values):
    if settings.token_store == "file":
        _file_write_bundle(values)
    elif settings.token_store == "keychain":
        existing = _kc_read("user_token_bundle")
        _kc_write("user_token_bundle", json.dumps({**(json.loads(existing) if existing else {}), **values}))
    else:
        raise RuntimeError(f"SLACK_MCP_TOKEN_STORE must be keychain or file, got {settings.token_store!r}")


def store_credentials(values):
    if not isinstance(values, dict) or not set(values) <= set(KEYS):
        raise ValueError("invalid credential fields")
    os.makedirs(os.path.dirname(settings.lock_path) or ".", exist_ok=True)
    with open(settings.lock_path, "w") as lock:
        _lock(lock)
        _store_credentials_unlocked(values)


def store_tokens(token, refresh_token=None, expires_in=0, *, client_id=None, client_secret=None):
    os.makedirs(os.path.dirname(settings.lock_path) or ".", exist_ok=True)
    with open(settings.lock_path, "w") as lock:
        _lock(lock)
        _store_tokens_unlocked(token, refresh_token, expires_in, client_id=client_id, client_secret=client_secret)


def client_credentials():
    return (settings.client_id or read("client_id"), settings.client_secret or read("client_secret"))


def _lock(fh):
    if sys.platform != "win32":
        fcntl.flock(fh, fcntl.LOCK_EX)
        return
    deadline = time.time() + 120
    while True:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(0.5)


def _refresh_token():
    client_id, client_secret = client_credentials()
    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": read("user_refresh_token"),
        "client_id": client_id,
        "client_secret": client_secret,
    }).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=30) as r:
        resp = json.load(r)
    if not resp.get("ok"):
        raise RuntimeError(f"slack token refresh failed: {resp.get('error')}")
    au = resp.get("authed_user", {})
    token = resp.get("access_token") or au.get("access_token")
    if not token:
        raise RuntimeError("slack token refresh returned no access token")
    _store_tokens_unlocked(token, resp.get("refresh_token") or au.get("refresh_token"),
                 resp.get("expires_in") or au.get("expires_in"))
    return token


def token_source():
    """'env' for SLACK_MCP_TOKEN, else the store name."""
    return "env" if settings.token else settings.token_store


def get_token():
    if settings.token:
        return settings.token
    os.makedirs(os.path.dirname(settings.lock_path) or ".", exist_ok=True)
    with open(settings.lock_path, "w") as lock:
        _lock(lock)
        token = read("user_token")
        if not token:
            raise RuntimeError("no Slack token found: set SLACK_MCP_TOKEN or run `slack-mcp auth login`")
        expires_at = int(read("user_token_expires_at") or 0)
        if expires_at - time.time() < REFRESH_MARGIN_S and read("user_refresh_token"):
            token = _refresh_token()
    return token
