"""Explicit application surfaces for a separately authorized bot."""
from ..config import settings
from ..webapi import api

_SURFACES = {
    "modal_open": ("views.open", {"view"}, {"view", "trigger_id", "interactivity_pointer"}),
    "modal_push": ("views.push", {"view"}, {"view", "trigger_id", "interactivity_pointer"}),
    "modal_update": ("views.update", {"view"}, {"view", "view_id", "external_id", "hash"}),
    "home_publish": ("views.publish", {"user_id", "view"}, {"user_id", "view", "hash", "interactivity_pointer"}),
    "unfurl": ("chat.unfurl", {"channel", "ts", "unfurls"}, {"channel", "ts", "unfurls", "user_auth_message", "user_auth_required", "user_auth_url", "user_auth_blocks", "unfurl_id", "source"}),
    "entity_comments": ("entity.presentComments", {"trigger_id"}, {"comments", "trigger_id", "cursor", "can_post_comment", "delete_action_id", "user_auth_required", "user_auth_url", "error"}),
    "entity_details": ("entity.presentDetails", {"trigger_id"}, {"trigger_id", "metadata", "user_auth_required", "user_auth_url", "error"}),
    "entity_ack": ("entity.acknowledgeCommentAction", {"trigger_id"}, {"trigger_id", "comment", "error"}),
}


def surface(operation, parameters):
    if operation not in _SURFACES or not isinstance(parameters, dict):
        raise ValueError("invalid surface operation or parameters")
    method, required, allowed = _SURFACES[operation]
    if set(parameters) - allowed or any(parameters.get(k) is None for k in required):
        raise ValueError("missing required or unsupported parameters")
    if operation in ("modal_open", "modal_push") and bool(parameters.get("trigger_id")) == bool(parameters.get("interactivity_pointer")):
        raise ValueError("provide exactly one trigger_id or interactivity_pointer")
    if operation == "modal_update" and bool(parameters.get("view_id")) == bool(parameters.get("external_id")):
        raise ValueError("provide exactly one view_id or external_id")
    if "view" in required and not isinstance(parameters["view"], dict):
        raise ValueError("view must be an object")
    if settings.write_channels is not None and operation != "unfurl":
        raise PermissionError("surface destination cannot be verified under SLACK_MCP_WRITE_CHANNELS")
    return {k: v for k, v in api(method, parameters, identity="bot").items() if k != "ok"}


def remote_file(operation, external_id=None, external_url=None, title=None, file_id=None, filetype=None,
                preview_image=None, indexable_file_contents=None):
    if operation not in ("add", "update", "remove"):
        raise ValueError("operation must be add, update or remove")
    if operation == "add":
        for key, value in (("external_id", external_id), ("external_url", external_url), ("title", title)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} must be a non-empty string")
        if file_id is not None:
            raise ValueError("add does not take file_id")
    elif bool(external_id) == bool(file_id):
        raise ValueError("provide exactly one external_id or file_id")
    if operation == "remove" and any(value is not None for value in (external_url, title, filetype, preview_image, indexable_file_contents)):
        raise ValueError("remove does not accept metadata")
    if settings.write_channels is not None:
        raise PermissionError("remote file registration cannot be checked against channel allowlist")
    payload = {"external_id": external_id, "external_url": external_url, "title": title, "file": file_id, "filetype": filetype}
    files = {k: v for k, v in {"preview_image": preview_image, "indexable_file_contents": indexable_file_contents}.items() if v is not None}
    kwargs = {"encoding": "multipart", "identity": "bot", "files": files} if files else {"encoding": "form", "identity": "bot"}
    return {k: v for k, v in api("files.remote." + operation, payload, **kwargs).items() if k != "ok"}
