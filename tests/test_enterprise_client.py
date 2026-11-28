from unittest.mock import patch

import pytest

from slack_mcp import guard
from slack_mcp.enterprise import client
from slack_mcp.enterprise.catalog import ADMIN


def test_catalog_and_guide_contracts(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_ENABLE_ENTERPRISE", "true")
    assert len(ADMIN) == 133 and len(client._GUIDE) == 21
    with pytest.raises(ValueError, match="missing"):
        client.enterprise_method("admin.legalHold.policies.activate", {})
    with pytest.raises(ValueError, match="credential"):
        client.enterprise_method("oversight.enterprise.info", {"token": "bad"})
    with pytest.raises(ValueError, match="unknown"):
        client.enterprise_method("oversight.enterprise.info", {"other": "bad"})
    with pytest.raises(ValueError, match="invalid value"):
        client.enterprise_method("oversight.users.list", {"limit": True})
    with pytest.raises(ValueError, match="missing"):
        client.enterprise_method("admin.analytics.getFile", {})
    with pytest.raises(ValueError, match="invalid value"):
        client.enterprise_method("admin.analytics.getFile", {"type": 7})
    with patch.object(client, "api", return_value={"ok": True}) as api:
        client.enterprise_method("oversight.user.conversations", {"user": "U1"})
        assert api.call_args.kwargs["identity"] == "enterprise"
        assert api.call_args.kwargs["encoding"] == "form"


def test_enterprise_writes_and_guard_are_fail_closed(monkeypatch):
    monkeypatch.delenv("SLACK_MCP_ALLOW_ENTERPRISE_WRITES", raising=False)
    assert guard.is_read("oversight.user.conversations")
    assert not guard.is_read("oversight.chat.delete")
    assert not guard.is_read("admin.fake.list")
    with pytest.raises(PermissionError):
        client.enterprise_method("oversight.chat.delete", {"channel": "C1", "ts": "1"})
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    guard.check("apps.connections.open")
    with pytest.raises(PermissionError):
        guard.check("chat.postMessage", {"channel": "C1"})


def test_scim_versions_discovery_and_audit_routes(monkeypatch):
    monkeypatch.delenv("SLACK_MCP_READ_CHANNELS", raising=False)
    with patch.object(client, "rest", return_value={}) as rest:
        client.audit(endpoint="schemas")
        assert rest.call_args.args[0] == "/audit/v1/schemas"
        client.scim_catalog("1", "ServiceProviderConfigs")
        assert rest.call_args.args[0] == "/scim/v1/ServiceProviderConfigs"
        client.scim("Users", "get", resource_id="U1", version="2")
        assert rest.call_args.args[0] == "/scim/v2/Users/U1"
    with pytest.raises(ValueError):
        client.scim_catalog("1", "ResourceTypes")
