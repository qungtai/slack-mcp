"""Slack app manifest with every user scope the tools need."""
DEFAULT_PORT = 3118

USER_SCOPES = [
    "search:read", "search:read.public", "search:read.private", "search:read.im", "search:read.mpim", "search:read.files", "search:read.users",
    "channels:read", "channels:history", "channels:write", "channels:write.topic",
    "groups:read", "groups:history", "groups:write", "groups:write.topic",
    "im:read", "im:history", "im:write", "im:write.topic",
    "mpim:read", "mpim:history", "mpim:write", "mpim:write.topic",
    "users:read", "users:read.email", "users:write", "users.profile:read", "users.profile:write", "usergroups:read", "usergroups:write",
    "team:read", "emoji:read", "links:read",
    "chat:write", "reactions:read", "reactions:write", "pins:read", "pins:write", "bookmarks:read", "bookmarks:write",
    "stars:read", "stars:write", "reminders:read", "reminders:write", "dnd:read", "dnd:write",
    "files:read", "files:write", "canvases:read", "canvases:write", "lists:read", "lists:write", "skills:read", "skills:write",
]


BOT_PRESETS = {
    "stream": ["chat:write"],
    "connect": ["conversations.connect:write", "conversations.connect:manage"],
    "code": ["chat:write", "code_channels:manage"],
    "unfurl": ["links:write"],
    "remote-files": ["remote_files:write"],
}


def user_scopes(preset="full"):
    if preset == "full":
        return list(USER_SCOPES)
    if preset == "read":
        return [scope for scope in USER_SCOPES if ":write" not in scope]
    raise ValueError("unknown user scope preset")


def build(port=DEFAULT_PORT, bot_presets=(), user_preset="full"):
    unknown = set(bot_presets) - set(BOT_PRESETS)
    if unknown:
        raise ValueError(f"unknown bot presets: {sorted(unknown)}")
    result = {
        "display_information": {"name": "Slack MCP", "description": "Slack tools for MCP clients, acting as the user who installs it",
                                "background_color": "#4e546b"},
        "oauth_config": {
            "redirect_urls": [f"http://localhost:{port}/callback"],
            "scopes": {"user": user_scopes(user_preset)},
            "pkce_enabled": True,
        },
        "settings": {
            "org_deploy_enabled": False,
            "socket_mode_enabled": False,
            "is_mcp_enabled": True,
            "token_rotation_enabled": False,
        },
    }

    if bot_presets:
        result["oauth_config"]["scopes"]["bot"] = sorted({scope for preset in bot_presets for scope in BOT_PRESETS[preset]})
    return result
