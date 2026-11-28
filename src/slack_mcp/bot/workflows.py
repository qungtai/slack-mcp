"""Workflow app permission and form-step operations."""
from ..config import settings
from ..webapi import api


def trigger_permissions(action, trigger_id, permission_type=None, user_ids=None, channel_ids=None, team_ids=None, org_ids=None):
    if action not in ("list", "add", "remove", "set"):
        raise ValueError("invalid action")
    if not isinstance(trigger_id, str) or not trigger_id:
        raise ValueError("trigger_id is required")
    groups = {"user_ids": user_ids, "channel_ids": channel_ids, "team_ids": team_ids, "org_ids": org_ids}
    for name, value in groups.items():
        if value is not None and (not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value)):
            raise ValueError(f"{name} must be an array of IDs")
    if action == "list" and (permission_type is not None or any(v is not None for v in groups.values())):
        raise ValueError("list takes no permission changes")
    if action == "set":
        if permission_type not in ("everyone", "app_collaborators", "named_entities"):
            raise ValueError("invalid permission_type")
    elif permission_type is not None:
        raise ValueError("permission_type is only valid for set")
    if action in ("add", "remove") and not any(groups.values()):
        raise ValueError("add and remove need at least one entity")
    if (settings.read_channels is not None if action == "list" else settings.write_channels is not None):
        raise PermissionError("trigger permissions cannot be checked against channel allowlists")
    result = api("workflows.triggers.permissions." + action, {"trigger_id": trigger_id, "permission_type": permission_type, **groups}, identity="bot")
    return {k: v for k, v in result.items() if k != "ok"}


def form_steps(action, identifier, workflow_id=None, workflow=None, workflow_app_id=None):
    if action not in ("list", "export") or not isinstance(identifier, str) or not identifier:
        raise ValueError("valid action and identifier are required")
    if bool(workflow_id) == bool(workflow):
        raise ValueError("provide exactly one workflow_id or workflow reference")
    if workflow_app_id and not workflow:
        raise ValueError("workflow_app_id requires a workflow reference")
    if action == "export" and (settings.write_channels is not None or settings.read_only):
        raise PermissionError("form export sends a Slack system DM and is blocked by restricted write policy")
    if action == "list" and settings.read_channels is not None:
        raise PermissionError("workflow steps cannot be checked against channel allowlist")
    method = "functions.workflows.steps.list" if action == "list" else "functions.workflows.steps.responses.export"
    key = "function_id" if action == "list" else "step_id"
    result = api(method, {key: identifier, "workflow_id": workflow_id, "workflow": workflow, "workflow_app_id": workflow_app_id}, identity="bot")
    return {k: v for k, v in result.items() if k != "ok"}


def distribution_permissions(action, function_id=None, function_callback_id=None, function_app_id=None, permission_type=None,
                             user_ids=None, team_ids=None, org_ids=None):
    if action not in ("list", "add", "remove", "set"):
        raise ValueError("invalid action")
    if bool(function_id) == bool(function_callback_id and function_app_id):
        raise ValueError("provide function_id or function_callback_id with function_app_id")
    if function_id and (function_callback_id or function_app_id):
        raise ValueError("function selectors cannot be combined")
    groups = {"user_ids": user_ids, "team_ids": team_ids, "org_ids": org_ids}
    for name, value in groups.items():
        if value is not None and (not isinstance(value, list) or len(value) > 50 or any(not isinstance(v, str) or not v for v in value)):
            raise ValueError(f"{name} must be an array of up to 50 IDs")
    if action == "list" and (permission_type is not None or any(v is not None for v in groups.values())):
        raise ValueError("list takes no permission changes")
    if action in ("add", "remove") and (not user_ids or team_ids is not None or org_ids is not None or permission_type is not None):
        raise ValueError("add/remove require user_ids only")
    if action == "set" and permission_type not in ("everyone", "app_collaborators", "named_entities", "system"):
        raise ValueError("invalid permission_type")
    if (settings.read_channels is not None if action == "list" else settings.write_channels is not None):
        raise PermissionError("function permissions cannot be checked against channel allowlists")
    payload = {"function_id": function_id, "function_callback_id": function_callback_id, "function_app_id": function_app_id,
               "permission_type": permission_type, **groups}
    result = api("functions.distributions.permissions." + action, payload, identity="configuration")
    return {k: v for k, v in result.items() if k != "ok"}
