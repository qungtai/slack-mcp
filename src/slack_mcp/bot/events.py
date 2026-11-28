"""Bounded Socket Mode event collection with acknowledgement and deduplication."""
import json
import time
from urllib.parse import urlsplit

from ..config import settings
from ..webapi import api

_MAX_OUTPUT_BYTES = 256_000


def _connect(url, timeout):
    try:
        import websocket
    except ImportError as exc:
        raise RuntimeError("install slack-user-mcp[socket] to use Socket Mode") from exc
    class Connection:
        def __init__(self):
            self.socket = websocket.create_connection(url, timeout=timeout, enable_multithread=False, redirect_limit=0)

        def recv(self):
            try:
                return self.socket.recv()
            except websocket.WebSocketTimeoutException as exc:
                raise TimeoutError("Socket Mode receive timed out") from exc

        def settimeout(self, value):
            self.socket.settimeout(value)

        def send(self, value):
            self.socket.send(value)

        def close(self):
            self.socket.close()

    return Connection()


def watch(channel_ids, user_ids=None, seconds=15, max_events=20, connector=None):
    if not isinstance(channel_ids, list) or not channel_ids or any(not isinstance(x, str) or not x for x in channel_ids):
        raise ValueError("channel_ids must be a non-empty list of channel IDs")
    if user_ids is not None and (not isinstance(user_ids, list) or any(not isinstance(x, str) or not x for x in user_ids)):
        raise ValueError("user_ids must be a list of user IDs")
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not 1 <= seconds <= 60:
        raise ValueError("seconds must be 1-60")
    if isinstance(max_events, bool) or not isinstance(max_events, int) or not 1 <= max_events <= 100:
        raise ValueError("max_events must be 1-100")
    if settings.read_channels is not None and not set(channel_ids) <= settings.read_channels:
        raise PermissionError("channel_ids must be in SLACK_MCP_READ_CHANNELS")
    deadline, results, seen = time.monotonic() + seconds, [], set()
    connector = connector or _connect
    reconnects, output_bytes, truncated_reason = 0, 0, None
    while time.monotonic() < deadline and len(results) < max_events and reconnects < 3 and truncated_reason is None:
        response = api("apps.connections.open", {}, identity="app", timeout=max(0.1, deadline - time.monotonic()))
        url = response.get("url", "")
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "wss" or not host.endswith(".slack.com") or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError("invalid Socket Mode URL")
        sock = connector(url, max(0.1, deadline - time.monotonic()))
        try:
            while time.monotonic() < deadline and len(results) < max_events:
                try:
                    if hasattr(sock, "settimeout"):
                        sock.settimeout(max(0.1, deadline - time.monotonic()))
                    raw = sock.recv()
                except (TimeoutError, OSError):
                    break
                if not raw:
                    break
                if len(raw) > 1_000_000:
                    raise ValueError("Socket Mode envelope exceeds size limit")
                envelope = json.loads(raw)
                if not isinstance(envelope, dict):
                    raise ValueError("Socket Mode envelope must be an object")
                envelope_id = envelope.get("envelope_id")
                if envelope_id:
                    sock.send(json.dumps({"envelope_id": envelope_id}))
                    if envelope_id in seen:
                        continue
                    if len(seen) >= 10000:
                        break
                    seen.add(envelope_id)
                payload = envelope.get("payload") or {}
                if not isinstance(payload, dict):
                    raise ValueError("invalid Socket Mode payload")
                event = payload.get("event") or {}
                if not isinstance(event, dict):
                    raise ValueError("invalid Socket Mode payload")
                event_id = payload.get("event_id")
                event_key = ("event", event_id)
                if event_id and event_key in seen:
                    continue
                if event_id:
                    seen.add(event_key)
                if envelope.get("type") == "interactive":
                    channel = (payload.get("channel") or {}).get("id")
                    user = (payload.get("user") or {}).get("id")
                    item = {"interaction": payload}
                else:
                    channel, user = event.get("channel"), event.get("user")
                    item = {"event_id": event_id, "event": event}
                if channel in channel_ids and (not user_ids or user in user_ids):
                    size = len(json.dumps(item, ensure_ascii=False).encode("utf-8")) + 2
                    if output_bytes + size > _MAX_OUTPUT_BYTES:
                        truncated_reason = "output_byte_limit"
                        break
                    output_bytes += size
                    results.append(item)
                if envelope.get("type") == "disconnect":
                    break
        finally:
            sock.close()
        reconnects += 1
    return {"events": results, "reconnects": max(0, reconnects - 1), "truncated_reason": truncated_reason}
