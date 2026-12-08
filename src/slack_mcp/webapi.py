"""Slack Web API helper shared by every tool module. Every call goes through the guard first."""
import base64
import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import guard
from .auth import get_token


class SlackError(RuntimeError):
    """A Slack API failure with its original response and warning metadata."""
    def __init__(self, method, response):
        self.method = method
        self.response = response
        self.code = response.get("error")
        self.needed = response.get("needed")
        self.response_metadata = response.get("response_metadata", {})
        self.warnings = response.get("response_metadata", {}).get("warnings", [])
        detail = response.get("response_metadata", {}).get("messages") or response.get("errors") or ""
        needed = f" (needed: {response['needed']})" if response.get("needed") else ""
        super().__init__(f"slack {method} failed: {self.code}{needed} {detail}".rstrip())


def _identity_token(identity, method):
    from .config import settings
    if identity == "user":
        return get_token()
    if identity == "configuration":
        if method not in {"functions.distributions.permissions.add", "functions.distributions.permissions.list",
                          "functions.distributions.permissions.remove", "functions.distributions.permissions.set"}:
            raise PermissionError("configuration identity is restricted to distribution permissions")
        if not settings.enable_bot:
            raise PermissionError("configuration identity requires SLACK_MCP_ENABLE_BOT=true")
        token = settings.configuration_token
    elif identity == "app":
        if method != "apps.connections.open":
            raise PermissionError("app identity is restricted to apps.connections.open")
        if not settings.enable_bot:
            raise PermissionError("app identity requires SLACK_MCP_ENABLE_BOT=true")
        token = settings.app_token
    elif identity == "bot":
        if not settings.enable_bot:
            raise PermissionError("bot identity requires SLACK_MCP_ENABLE_BOT=true")
        token = settings.bot_token
    elif identity == "enterprise":
        if not settings.enable_enterprise:
            raise PermissionError("enterprise identity requires SLACK_MCP_ENABLE_ENTERPRISE=true")
        if not guard.is_read(method) and not settings.allow_enterprise_writes:
            raise PermissionError("enterprise writes require SLACK_MCP_ALLOW_ENTERPRISE_WRITES=true")
        token = settings.enterprise_token
    else:
        raise ValueError(f"unknown Slack identity: {identity!r}")
    if not token:
        raise RuntimeError(f"no Slack {identity} token configured")
    return token


def request(method, payload=None, get=False, *, encoding="json", identity="user", timeout=60, files=None):
    """Guarded call returning (response, headers), with bounded retry on rate limits and read failures."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 60:
        raise ValueError("timeout must be greater than zero and at most 60 seconds")
    if encoding not in ("json", "form", "multipart"):
        raise ValueError("encoding must be 'json', 'form', or 'multipart'")
    if encoding == "multipart":
        if get or identity != "bot" or method not in ("files.remote.add", "files.remote.update"):
            raise ValueError("multipart is limited to bot remote-file add/update")
        if not isinstance(files, dict) or not files or set(files) - {"preview_image", "indexable_file_contents"}:
            raise ValueError("invalid multipart file fields")
    elif files is not None:
        raise ValueError("files require multipart encoding")
    payload = {k: v for k, v in (payload or {}).items() if v is not None}
    guard.check(method, payload)
    token = _identity_token(identity, method)
    multipart = _multipart(payload, files) if encoding == "multipart" else None
    for attempt in range(2):
        headers = {"Authorization": f"Bearer {token}"}
        url = f"https://slack.com/api/{method}"
        values = {k: json.dumps(v) if isinstance(v, (list, dict, bool)) else v for k, v in payload.items()}
        if get:
            req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(values)}", headers=headers)
        elif encoding == "multipart":
            data, content_type = multipart
            headers["Content-Type"] = content_type
            req = urllib.request.Request(url, data=data, headers=headers)
        elif encoding == "form":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            req = urllib.request.Request(url, data=urllib.parse.urlencode(values).encode(), headers=headers)
        else:
            headers["Content-Type"] = "application/json; charset=utf-8"
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
        try:
            with _open(req, timeout=timeout) as r:
                resp_headers = r.headers
                content_type = resp_headers.get("Content-Type", "").lower()
                if method == "admin.analytics.getFile" and "gzip" in content_type:
                    data = r.read(5 * 1024 * 1024 + 1)
                    if len(data) > 5 * 1024 * 1024:
                        raise ValueError("analytics file exceeds the 5 MiB output limit")
                    resp = {"ok": True, "content_type": content_type, "data_base64": base64.b64encode(data).decode()}
                else:
                    resp = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if attempt or (e.code != 429 and not (500 <= e.code < 600 and guard.is_read(method))):
                raise
            try:
                delay = max(0, min(float(e.headers.get("Retry-After") or 1), 30))
            except ValueError:
                delay = 1
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError):
            if attempt or not guard.is_read(method):
                raise
    if not resp.get("ok"):
        raise SlackError(method, resp)
    return resp, resp_headers


def api(method, payload=None, get=False, *, encoding="json", identity="user", timeout=60, files=None):
    """The response body of request(). Reads are served from the local response cache when fresh; the guard runs either way."""
    if not guard.is_read(method):
        return request(method, payload, get, encoding=encoding, identity=identity, timeout=timeout, files=files)[0]
    from . import cache
    payload = {k: v for k, v in (payload or {}).items() if v is not None}
    guard.check(method, payload)
    token = _identity_token(identity, method)
    hit = cache.get(token, method, payload)
    if hit is not None:
        return hit
    resp = request(method, payload, get, encoding=encoding, identity=identity, timeout=timeout, files=files)[0]
    cache.put(token, method, payload, resp)
    return resp


def paginate(method, key, payload=None, get=True, limit=None, *, encoding="json", identity="user"):
    """Follow cursor pagination, or page pagination for files.list."""
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
        raise ValueError("limit must be a non-negative integer or None")
    if limit == 0:
        return []
    payload, items = dict(payload or {}), []
    while True:
        if encoding == "json" and identity == "user":
            resp = api(method, payload, get=get)
        else:
            resp = api(method, payload, get=get, encoding=encoding, identity=identity)
        items += resp.get(key, [])
        if limit is not None and len(items) >= limit:
            return items[:limit]
        if method.lower() == "files.list":
            paging = resp.get("paging") or {}
            page = int(paging.get("page", payload.get("page", 1)))
            if page >= int(paging.get("pages", page)):
                return items
            payload["page"] = page + 1
        else:
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                return items
            payload["cursor"] = cursor




def _multipart(payload, files):
    boundary = "slack-mcp-" + uuid.uuid4().hex
    parts = []
    for key, value in payload.items():
        if not isinstance(key, str) or not key.replace("_", "").isalnum():
            raise ValueError("invalid multipart field name")
        value = json.dumps(value) if isinstance(value, (list, dict, bool)) else str(value)
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    for field, path in files.items():
        if not isinstance(path, (str, os.PathLike)):
            raise ValueError("multipart file paths must be strings")
        with open(path, "rb") as fh:
            data = fh.read(5 * 1024 * 1024 + 1)
        if len(data) > 5 * 1024 * 1024:
            raise ValueError("multipart file exceeds the 5 MiB limit")
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="upload"\r\nContent-Type: {content_type}\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"

def _open(req, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PermissionError("Slack REST redirects are not allowed")


def rest(path, payload=None, *, identity="enterprise", method="GET"):
    """Call a fixed Slack enterprise REST surface without following redirects."""
    if identity != "enterprise":
        raise ValueError("Slack enterprise REST requires enterprise identity")
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise ValueError("unsupported REST method")
    parsed = urllib.parse.urlsplit(path)
    if (parsed.scheme or parsed.netloc or parsed.fragment or not
            (parsed.path.startswith("/audit/v1/") or parsed.path.startswith("/scim/v2/") or parsed.path.startswith("/scim/v1/")) or
            any(part in (".", "..") for part in urllib.parse.unquote(parsed.path).split("/"))):
        raise ValueError("unsupported Slack REST path")
    guard.check("enterprise.info" if method == "GET" else "enterprise.update", payload)
    token = _identity_token(identity, "enterprise.info" if method == "GET" else "enterprise.update")
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if payload is not None:
        if method == "GET":
            query = urllib.parse.urlencode(payload)
            path += ("&" if parsed.query else "?") + query
        else:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request("https://api.slack.com" + path, data=data, headers=headers, method=method)
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=60) as response:
        body = response.read()
        return json.loads(body) if body else {}

def schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


S, B, I = {"type": "string"}, {"type": "boolean"}, {"type": "integer"}
N = {"type": ["string", "number"]}
DETAILED = {**B, "description": "Return the full payload instead of the compact default"}
CH = {"type": "string", "description": "Channel, DM (D...) or user ID (U...)"}
TS = {"type": "string", "description": "Message timestamp, e.g. 1793160863.754639"}
BLOCKS = {"type": "array", "items": {"type": "object"}, "description": "Block Kit blocks; message text becomes the notification fallback"}


def action_enum(*actions):
    return {"type": "string", "enum": list(actions)}
