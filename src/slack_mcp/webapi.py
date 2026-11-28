"""Slack Web API helper shared by every tool module. Every call goes through the guard first."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import guard
from .auth import get_token


def request(method, payload=None, get=False):
    """Guarded call returning (parsed response, response headers). GET sends payload as a query string, POST as JSON. Retries once on HTTP 429."""
    payload = {k: v for k, v in (payload or {}).items() if v is not None}
    guard.check(method, payload)
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {get_token()}"}
        url = f"https://slack.com/api/{method}"
        if get:
            query = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in payload.items()}
            req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(query)}", headers=headers)
        else:
            headers["Content-Type"] = "application/json; charset=utf-8"
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                resp, resp_headers = json.load(r), r.headers
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 1))
    if not resp.get("ok"):
        detail = resp.get("response_metadata", {}).get("messages") or resp.get("errors") or ""
        needed = f" (needed: {resp['needed']})" if resp.get("needed") else ""
        raise RuntimeError(f"slack {method} failed: {resp.get('error')}{needed} {detail}".rstrip())
    return resp, resp_headers


def api(method, payload=None, get=False):
    return request(method, payload, get)[0]


def paginate(method, key, payload=None, get=True, limit=None):
    """Follow response_metadata.next_cursor and concatenate resp[key]; stop after limit items when given."""
    payload, items = dict(payload or {}), []
    while True:
        resp = api(method, payload, get=get)
        items += resp.get(key, [])
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor or (limit and len(items) >= limit):
            return items[:limit] if limit else items
        payload["cursor"] = cursor


def schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


S, B, I = {"type": "string"}, {"type": "boolean"}, {"type": "integer"}
N = {"type": ["string", "number"]}
CH = {"type": "string", "description": "Channel, DM (D...) or user ID (U...)"}
TS = {"type": "string", "description": "Message timestamp, e.g. 1793160863.754639"}
BLOCKS = {"type": "array", "items": {"type": "object"}, "description": "Block Kit blocks; message text becomes the notification fallback"}


def action_enum(*actions):
    return {"type": "string", "enum": list(actions)}
