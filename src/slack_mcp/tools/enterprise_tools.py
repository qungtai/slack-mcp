"""Explicitly enabled enterprise tools."""
from ..enterprise.client import audit, enterprise_method, scim, scim_catalog
from ..webapi import S, action_enum, schema

TOOLSET = "enterprise"
TOOLS = {
    "slack_enterprise_audit": (audit, "Read one page of organization Audit Logs. Requires enterprise installation and auditlogs:read; preserve the returned cursor for continuation.", schema({"limit": {"type": "integer"}, "cursor": S, "oldest": S, "latest": S, "action": S, "endpoint": action_enum("logs", "schemas", "actions")})),
    "slack_enterprise_scim": (scim, "Read or manage SCIM 2.0 Users or Groups. Requires separately authorized enterprise identity and relevant SCIM scopes. Writes additionally require explicit enterprise write enablement.", schema({"resource": action_enum("Users", "Groups"), "operation": action_enum("list", "get", "create", "replace", "patch", "delete"), "resource_id": S, "data": {"type": "object"}, "count": {"type": "integer"}, "start_index": {"type": "integer"}, "filter_expression": S, "version": action_enum("1", "2")}, ["resource", "operation"])),
    "slack_enterprise_scim_catalog": (scim_catalog, "Read version-specific SCIM discovery metadata.", schema({"version": action_enum("1", "2"), "resource": S}, ["version", "resource"])),
    "slack_enterprise_method": (enterprise_method, "Call a documented Admin, Legal Holds, or Oversight method using the enterprise identity. Parameter names, required fields, and documented types are checked; Slack validates cross-field rules. Enterprise writes require explicit enablement.", schema({"method": S, "params": {"type": "object"}}, ["method"])),
}
READ_ONLY = {"slack_enterprise_audit", "slack_enterprise_scim_catalog"}
DESTRUCTIVE = {"slack_enterprise_scim", "slack_enterprise_method"}
