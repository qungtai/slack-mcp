"""Channel workflow discovery and featuring, not workflow execution or authoring."""
from ..webapi import S, action_enum, api, schema

TOOLSET = "workflows"


def _ids(value, label, maximum):
    if not isinstance(value, list) or not 1 <= len(value) <= maximum or any(not isinstance(v, str) or not v.strip() for v in value):
        raise ValueError(f"{label} must contain 1-{maximum} non-empty IDs")
    if len(set(value)) != len(value):
        raise ValueError(f"{label} must not contain duplicates")
    return value


def featured_workflows(action, channel_id=None, channel_ids=None, trigger_ids=None):
    if action not in ("list", "add", "remove", "set"):
        raise ValueError("action must be list, add, remove or set")
    if action == "list":
        if trigger_ids is not None or (channel_id and channel_ids is not None):
            raise ValueError("list takes channel_id or channel_ids, without trigger_ids")
        channels = _ids(channel_ids if channel_ids is not None else [channel_id], "channel_ids", 100)
        resp = api("workflows.featured.list", {"channel_ids": channels})
    else:
        if not isinstance(channel_id, str) or not channel_id.strip() or channel_ids is not None:
            raise ValueError(f"{action} needs channel_id, not channel_ids")
        triggers = _ids(trigger_ids, "trigger_ids", 15)
        resp = api(f"workflows.featured.{action}", {"channel_id": channel_id, "trigger_ids": triggers})
    return {k: v for k, v in resp.items() if k != "ok"}


IDS = {"type": "array", "items": S}
TOOLS = {
    "slack_featured_workflows": (featured_workflows,
        "Discover or manage the link-trigger workflows featured in a channel. list takes channel_ids (max 100) or channel_id. "
        "add/remove/set take channel_id and trigger_ids (max 15). set replaces the whole featured list. "
        "Requires bookmarks:read/write and Slack workflow management permissions. Does not run or create workflows.",
        schema({"action": action_enum("list", "add", "remove", "set"), "channel_id": S, "channel_ids": IDS, "trigger_ids": IDS}, ["action"])),
}
READ_ONLY = set()
DESTRUCTIVE = {"slack_featured_workflows"}
