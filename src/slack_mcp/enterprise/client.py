"""Bounded Audit Logs and SCIM 2.0 operations."""
import re

from ..config import settings
from ..webapi import api, rest
from .catalog import ADMIN

_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def audit(limit=100, cursor=None, oldest=None, latest=None, action=None, endpoint="logs"):
    if endpoint not in ("logs", "schemas", "actions"):
        raise ValueError("unsupported Audit Logs endpoint")
    if endpoint != "logs":
        return rest(f"/audit/v1/{endpoint}", method="GET")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    if settings.read_channels is not None:
        raise PermissionError("organization audit logs cannot be filtered by channel allowlist")
    payload = {"limit": limit}
    for name, value in (("cursor", cursor), ("oldest", oldest), ("latest", latest), ("action", action)):
        if value is not None:
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty string")
            payload[name] = value
    return rest("/audit/v1/logs", payload, method="GET")


def scim(resource, operation, resource_id=None, data=None, count=100, start_index=1, filter_expression=None, version="2"):
    if version not in ("1", "2"):
        raise ValueError("SCIM version must be 1 or 2")
    if resource not in ("Users", "Groups") or operation not in ("list", "get", "create", "replace", "patch", "delete"):
        raise ValueError("unsupported SCIM resource or operation")
    if operation in ("get", "replace", "patch", "delete"):
        if not isinstance(resource_id, str) or not _ID.fullmatch(resource_id):
            raise ValueError("resource_id must be a valid ID")
    elif resource_id is not None:
        raise ValueError("resource_id is not valid for this operation")
    if settings.read_channels is not None and operation in ("list", "get"):
        raise PermissionError("SCIM resources cannot be filtered by channel allowlist")
    if settings.write_channels is not None and operation not in ("list", "get"):
        raise PermissionError("SCIM writes cannot be checked against channel allowlist")
    path = f"/scim/v{version}/{resource}" + (f"/{resource_id}" if resource_id else "")
    methods = {"list": "GET", "get": "GET", "create": "POST", "replace": "PUT", "patch": "PATCH", "delete": "DELETE"}
    if operation == "list":
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1000:
            raise ValueError("count must be 1-1000")
        if isinstance(start_index, bool) or not isinstance(start_index, int) or start_index < 1:
            raise ValueError("start_index must be a positive integer")
        payload = {"count": count, "startIndex": start_index}
        if filter_expression is not None:
            if not isinstance(filter_expression, str) or not filter_expression:
                raise ValueError("filter_expression must be a non-empty string")
            payload["filter"] = filter_expression
    elif operation in ("create", "replace", "patch"):
        if not isinstance(data, dict) or not data:
            raise ValueError("data must be a non-empty SCIM object")
        payload = data
    else:
        if data is not None:
            raise ValueError("data is not used by this operation")
        payload = None
    return rest(path, payload, method=methods[operation])


def scim_catalog(version, resource):
    resources = {"1": {"ServiceProviderConfigs", "Schemas/Users", "Schemas/Groups"},
                 "2": {"ServiceProviderConfig", "ResourceTypes", "Schemas", "Schemas/Users", "Schemas/Groups"}}
    if version not in resources or resource not in resources[version]:
        raise ValueError("unsupported SCIM catalog resource")
    if settings.read_channels is not None:
        raise PermissionError("SCIM resources cannot be filtered by channel allowlist")
    return rest(f"/scim/v{version}/{resource}", method="GET")


# (required, optional, is_read), from the Legal Holds and Oversight guides.
_GUIDE = {
    "admin.legalHold.policies.activate": ("policy_id", "", False),
    "admin.legalHold.policies.create": ("name", "description policy_start_date policy_end_date restrictions", False),
    "admin.legalHold.policies.info": ("policy_id", "", True),
    "admin.legalHold.policies.list": ("", "cursor limit status", True),
    "admin.legalHold.policies.release": ("policy_id", "", False),
    "admin.legalHold.policies.set": ("policy_id", "name description", False),
    "admin.legalHold.entities.add": ("policy_id entities", "", False),
    "admin.legalHold.entities.list": ("policy_id", "cursor limit include_deleted", True),
    "admin.legalHold.entities.remove": ("policy_id ids", "", False),
    "oversight.enterprise.info": ("", "cursor limit", True),
    "oversight.users.list": ("", "include_deleted limit cursor", True),
    "oversight.user.info": ("", "user email", True),
    "oversight.user.conversations": ("user", "include_historical limit only_im only_mpim only_private only_public", True),
    "oversight.conversations.list": ("", "limit cursor only_ext_shared only_im only_mpim only_private only_public team", True),
    "oversight.conversations.info": ("channel", "team", True),
    "oversight.conversations.members": ("channel", "team include_member_left limit cursor", True),
    "oversight.chat.info": ("channel ts", "team", True),
    "oversight.chat.delete": ("channel ts", "team", False),
    "oversight.chat.tombstone": ("channel ts", "team content", False),
    "oversight.chat.restore": ("channel ts", "team", False),
    "oversight.chat.update": ("channel ts text", "team", False),
}


def enterprise_method(method, params=None):
    if not isinstance(params, (dict, type(None))):
        raise ValueError("params must be an object")
    params = params or {}
    if set(params) & {"token", "client_secret", "refresh_token"}:
        raise ValueError("credential overrides are not allowed")
    if method in _GUIDE:
        required, optional, read = _GUIDE[method]
        allowed = set((required + " " + optional).split())
        missing = [key for key in required.split() if key not in params or params[key] in (None, "")]
        spec = {"read": read, "get": False, "form": True}
        for key, value in params.items():
            if key in {"include_deleted", "include_historical", "only_im", "only_mpim", "only_private", "only_public", "only_ext_shared", "include_member_left"}:
                valid = isinstance(value, bool)
            elif key in {"limit", "policy_start_date", "policy_end_date"}:
                valid = isinstance(value, int) and not isinstance(value, bool)
            elif key in {"entities", "ids", "restrictions"}:
                valid = isinstance(value, (list, str)) and bool(value)
            else:
                valid = isinstance(value, str) and bool(value)
            if not valid:
                raise ValueError(f"invalid value for {key}")
    elif method in ADMIN:
        spec = ADMIN[method]
        allowed = set(spec["params"])
        missing = [key for key, arg in spec["arguments"].items() if arg["required"] and (key not in params or params[key] in (None, ""))]
        types = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}
        for key, value in params.items():
            expected = types.get(spec["arguments"].get(key, {}).get("type"))
            if expected and (not isinstance(value, expected) or (expected is int and isinstance(value, bool))):
                raise ValueError(f"invalid value for {key}")
    else:
        raise ValueError("method is not in the enterprise catalog")
    if missing or set(params) - allowed:
        raise ValueError(f"invalid parameters: missing {missing}, unknown {sorted(set(params) - allowed)}")
    if settings.read_channels is not None and spec["read"]:
        raise PermissionError("organization reads cannot be filtered by channel allowlist")
    if settings.write_channels is not None and not spec["read"]:
        raise PermissionError("enterprise writes cannot be checked against channel allowlist")
    if not spec["read"] and not settings.allow_enterprise_writes:
        raise PermissionError("enterprise writes require SLACK_MCP_ALLOW_ENTERPRISE_WRITES=true")
    return api(method, params, get=spec["get"], encoding="form" if spec["form"] else "json", identity="enterprise")
