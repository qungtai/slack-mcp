import pytest

from slack_mcp import tools
from slack_mcp.bot import client


def test_bot_is_opt_in():
    assert "slack_bot_stream" not in tools.load()[0]
    assert "slack_bot_stream" in tools.load({"bot"})[0]


def test_stream_lifecycle_and_failed_stop(monkeypatch):
    calls = []
    def api(method, payload, **kwargs):
        calls.append((method, payload, kwargs))
        if method == "chat.startStream":
            return {"ok": True, "ts": "123"}
        if method == "chat.stopStream" and len(calls) == 3:
            raise RuntimeError("retry")
        return {"ok": True}
    monkeypatch.setattr(client, "api", api)
    client._STREAMS.clear()
    client.stream("start", "C1", thread_ts="10")
    client.stream("append", "C1", ts="123", markdown_text="hi")
    with pytest.raises(RuntimeError):
        client.stream("stop", "C1", ts="123")
    client.stream("stop", "C1", ts="123")
    with pytest.raises(ValueError):
        client.stream("append", "C1", ts="123")
    assert all(c[2]["identity"] == "bot" for c in calls)


def test_connect_validates_and_uses_documented_transport(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    with pytest.raises(ValueError):
        client.connect("invite", {"channel": "C1"})
    with pytest.raises(ValueError):
        client.connect("approve", {"invite_id": "I1", "token": "x"})
    client.connect("permissions", {"channel": "C1", "target_team": "T1", "action": "upgrade"})
    assert calls[0][1]["encoding"] == "form"
    assert calls[0][1]["identity"] == "bot"


def test_stream_expiry_is_total_duration(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(client, "api", lambda method, payload, **kw: {"ok": True, "ts": "1"})
    client._STREAMS.clear()
    client.stream("start", "C1", thread_ts="2")
    now[0] = 699
    client.stream("append", "C1", ts="1")
    now[0] = 700
    with pytest.raises(ValueError, match="expired"):
        client.stream("stop", "C1", ts="1")


def test_session_and_code_validation(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    with pytest.raises(ValueError, match="status"):
        client.session("status", "C1", "bogus")
    client.session("status", "C1", "processing")
    with pytest.raises(ValueError):
        client.code_channel("remove_view", {"channel_id": "C1"})
    with pytest.raises(ValueError):
        client.code_channel("set_view", {"channel_id": "C1", "type": "html", "view_key": "v", "token": "x"})
    client.code_channel("list_views", {"channel_id": "C1"})
    assert calls[-1][0][0] == "agents.conversations.listViews"


def test_surface_trigger_validation(monkeypatch):
    from slack_mcp.bot import surfaces
    calls = []
    monkeypatch.setattr(surfaces, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    with pytest.raises(ValueError, match="exactly one"):
        surfaces.surface("modal_open", {"view": {}})
    with pytest.raises(ValueError, match="exactly one"):
        surfaces.surface("modal_open", {"view": {}, "trigger_id": "a", "interactivity_pointer": "b"})
    surfaces.surface("modal_open", {"view": {}, "trigger_id": "a"})
    assert calls[0][0][0] == "views.open"
    assert calls[0][1]["identity"] == "bot"


def test_manifest_bot_scopes_are_opt_in():
    from slack_mcp import manifest
    assert "bot" not in manifest.build()["oauth_config"]["scopes"]
    assert manifest.build(bot_presets=["stream"])["oauth_config"]["scopes"]["bot"] == ["chat:write"]
    with pytest.raises(ValueError):
        manifest.build(bot_presets=["unknown"])


def test_socket_ack_dedupe_and_filter(monkeypatch):
    import json

    from slack_mcp.bot import events
    sent = []
    messages = iter([
        {"envelope_id": "e1", "payload": {"event_id": "event1", "event": {"channel": "C1", "user": "U1"}}},
        {"envelope_id": "e1", "payload": {"event_id": "event1", "event": {"channel": "C1", "user": "U1"}}},
        {"envelope_id": "e2", "payload": {"event": {"channel": "C2"}}},
        {"envelope_id": "e3", "payload": {"event": {"channel": "C1", "user": "U2"}}},
    ])
    class Socket:
        def recv(self):
            return json.dumps(next(messages))
        def send(self, value):
            sent.append(json.loads(value))
        def close(self):
            pass
    monkeypatch.setattr(events, "api", lambda *a, **kw: {"url": "wss://example.slack.com/socket"})
    out = events.watch(["C1"], ["U1"], max_events=1, connector=lambda url, timeout: Socket())
    assert len(out["events"]) == 1
    assert sent == [{"envelope_id": "e1"}]


def test_socket_rejects_untrusted_url(monkeypatch):
    from slack_mcp.bot import events
    monkeypatch.setattr(events, "api", lambda *a, **kw: {"url": "wss://evil.example/socket"})
    with pytest.raises(ValueError, match="URL"):
        events.watch(["C1"], connector=lambda *a: None)


def test_socket_dedupes_events_and_acknowledges_retries(monkeypatch):
    import json

    from slack_mcp.bot import events
    sent = []
    items = iter([
        {"envelope_id": "a", "payload": {"event_id": "x", "event": {"channel": "C1"}}},
        {"envelope_id": "b", "payload": {"event_id": "x", "event": {"channel": "C1"}}},
        {"envelope_id": "c", "payload": {"event_id": "y", "event": {"channel": "C1"}}},
    ])
    class Socket:
        def recv(self): return json.dumps(next(items))
        def send(self, value): sent.append(json.loads(value))
        def close(self): pass
    monkeypatch.setattr(events, "api", lambda *a, **kw: {"url": "wss://example.slack.com/socket"})
    out = events.watch(["C1"], max_events=2, connector=lambda *a: Socket())
    assert [x["event_id"] for x in out["events"]] == ["x", "y"]
    assert len(sent) == 3


def test_remote_file_form_and_validation(monkeypatch):
    from slack_mcp.bot import surfaces
    calls = []
    monkeypatch.setattr(surfaces, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    with pytest.raises(ValueError):
        surfaces.remote_file("add", external_id="id")
    with pytest.raises(ValueError):
        surfaces.remote_file("remove", external_id="id", file_id="F1")
    surfaces.remote_file("add", external_id="id", external_url="https://example.com/file", title="File")
    assert calls[0][0][0] == "files.remote.add"
    assert calls[0][1] == {"encoding": "form", "identity": "bot"}


def test_workflow_permissions_and_form_export(monkeypatch):
    from slack_mcp.bot import workflows
    calls = []
    monkeypatch.setattr(workflows, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    with pytest.raises(ValueError):
        workflows.trigger_permissions("set", "Ft1", permission_type="invalid")
    with pytest.raises(ValueError):
        workflows.trigger_permissions("add", "Ft1")
    workflows.trigger_permissions("set", "Ft1", permission_type="everyone")
    with pytest.raises(ValueError):
        workflows.form_steps("export", "0")
    workflows.form_steps("export", "0", workflow_id="Wf1")
    assert calls[-1][0][0] == "functions.workflows.steps.responses.export"
    assert calls[-1][1]["identity"] == "bot"


def test_distribution_and_remote_multipart(monkeypatch):
    from slack_mcp.bot import surfaces, workflows
    calls = []
    monkeypatch.setattr(workflows, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    monkeypatch.setattr(surfaces, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True})
    with pytest.raises(ValueError):
        workflows.distribution_permissions("set", function_id="Fn1", permission_type="bad")
    workflows.distribution_permissions("list", function_id="Fn1")
    assert calls[-1][1]["identity"] == "configuration"
    surfaces.remote_file("add", external_id="e", external_url="https://example.com", title="x", preview_image="/tmp/image")
    assert calls[-1][1]["encoding"] == "multipart"
    assert calls[-1][1]["files"] == {"preview_image": "/tmp/image"}


def test_manifest_read_preset_removes_write_scopes():
    from slack_mcp import manifest
    scopes = manifest.build(user_preset="read")["oauth_config"]["scopes"]["user"]
    assert "channels:read" in scopes
    assert not any(":write" in scope for scope in scopes)
    assert "chat:write" in manifest.build()["oauth_config"]["scopes"]["user"]


def test_socket_output_budget_stops_and_reports_truncation(monkeypatch):
    import json

    from slack_mcp.bot import events
    sent = []
    class Socket:
        def __init__(self): self.n = 0
        def recv(self):
            self.n += 1
            return json.dumps({"envelope_id": str(self.n), "payload": {"event_id": str(self.n), "event": {"channel": "C1", "text": "x" * 140000}}})
        def send(self, value): sent.append(json.loads(value))
        def close(self): pass
    monkeypatch.setattr(events, "api", lambda *a, **kw: {"url": "wss://example.slack.com/socket"})
    result = events.watch(["C1"], max_events=10, connector=lambda *a: Socket())
    assert len(result["events"]) == 1
    assert result["truncated_reason"] == "output_byte_limit"
    assert len(json.dumps(result, ensure_ascii=False).encode("utf-8")) < 256_200
    assert len(sent) == 2


def test_stream_recipients_and_code_channel_top_level(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api", lambda *a, **kw: calls.append((a, kw)) or {"ok": True, "ts": "t"})
    client._STREAMS.clear()
    with pytest.raises(ValueError, match="together"):
        client.stream("start", "C1", recipient_user_id="U1")
    client.stream("start", "C1", thread_ts="1", recipient_user_id="U1", recipient_team_id="T1")
    assert calls[-1][0][1]["recipient_user_id"] == "U1"
    assert calls[-1][0][1]["recipient_team_id"] == "T1"
    client.stream("start", "C2")
    assert calls[-1][0][1]["thread_ts"] is None
    with pytest.raises(ValueError, match="only valid"):
        client.stream("append", "C1", ts="t", recipient_user_id="U1", recipient_team_id="T1")
