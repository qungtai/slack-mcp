"""content tools: workspace files and Slackbot skills, plus the small helpers the canvas and list modules share."""
import time

from ..webapi import DETAILED, I, S, action_enum, api, schema
from .people import call

TOOLSET = "content"

# --- slack_files --------------------------------------------------------------

FILES = {
    "list": ("files.list", (), ("channel", "user", "types", "ts_from", "ts_to", "count", "page"), True),
    "info": ("files.info", ("file",), (), True),
    "delete": ("files.delete", ("file",), (), False),
}
_FILE_KEYS = ("id", "name", "title", "mimetype", "filetype", "size", "user", "created", "permalink", "is_public", "channels", "groups", "ims")


def _file(f):
    return {k: f[k] for k in _FILE_KEYS if f.get(k) not in (None, "", [])}


def slack_files(action, detailed=False, **args):
    out = call("slack_files", action, FILES, args)
    if detailed:
        return out
    if "files" in out:
        out["files"] = [_file(f) for f in out["files"]]
    if "file" in out:
        out["file"] = _file(out["file"])
    return out


def need_text(value, what):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be a non-empty string")
    return value


def file_permalink(file_id, attempts=5):
    """Permalink of a file, a canvas or a list; files.info can answer file_not_found for a few seconds after creation."""
    for attempt in range(attempts):
        try:
            return api("files.info", {"file": file_id}, get=True)["file"]["permalink"]
        except RuntimeError as e:
            if "file_not_found" not in str(e) or attempt == attempts - 1:
                raise
            time.sleep(1)


# --- slack_skills -------------------------------------------------------------

_SKILL_FIELDS = ("display_name", "instructions", "description", "category", "example_prompt", "mcp_servers")
SKILLS = {
    "list": ("slackbot.skills.list", (), ("filter", "category", "cursor", "limit"), False),
    "info": ("slackbot.skills.info", ("skill_id",), (), False),
    "create": ("slackbot.skills.create", ("display_name",), _SKILL_FIELDS[1:] + ("canvas_id",), False),
    "update": ("slackbot.skills.update", ("skill_id",), _SKILL_FIELDS, False),
    "delete": ("slackbot.skills.delete", ("skill_id",), (), False),
    "library_add": ("slackbot.skills.library.add", ("skill_id",), (), False),
    "library_remove": ("slackbot.skills.library.remove", ("skill_id",), (), False),
}


def slack_skills(action, **args):
    return call("slack_skills", action, SKILLS, args)


# --- registry -----------------------------------------------------------------

OBJ_LIST = {"type": "array", "items": {"type": "object"}}

TOOLS = {
    "slack_files": (slack_files,
                    "Files. list: filter by channel, user, types (images,pdfs,docs,snippets,canvases,lists... comma-separated), ts_from/ts_to unix seconds; "
                    "info: one file; delete: permanently removes a file the authenticated user owns. File fields are compacted; detailed=true returns the raw file objects.",
                    schema({"action": action_enum(*FILES), "file": {"type": "string", "description": "File ID (F...)"},
                            "channel": {"type": "string", "description": "Channel ID (C...)"}, "user": S, "types": S, "ts_from": S, "ts_to": S,
                            "count": I, "page": I, "detailed": DETAILED}, ["action"])),
    "slack_skills": (slack_skills,
                     "Slackbot skills. list (filter library|owned|catalog), info, create (display_name + markdown instructions or canvas_id), "
                     "update, delete, library_add/library_remove (enable or disable a skill for the authenticated user).",
                     schema({"action": action_enum(*SKILLS), "skill_id": {"type": "string", "description": "Skill ID"}, "display_name": S,
                             "instructions": {"type": "string", "description": "Markdown body of the skill"},
                             "canvas_id": {"type": "string", "description": "Canvas file ID (F...)"},
                             "description": {"type": "string", "description": "When Slackbot should use it, max 400 chars"},
                             "category": {"type": "string", "enum": ["communication", "customer_support", "data_and_analytics", "engineering",
                                                                      "product_management", "productivity", "professional_development",
                                                                      "project_management", "sales", "system", "team_management", "other"]},
                             "example_prompt": S, "mcp_servers": OBJ_LIST,
                             "filter": {"type": "string", "enum": ["library", "owned", "catalog"]}, "cursor": S, "limit": I}, ["action"])),
}
READ_ONLY = set()
DESTRUCTIVE = {"slack_files", "slack_skills"}
