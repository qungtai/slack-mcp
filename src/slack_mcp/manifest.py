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


def build(port=DEFAULT_PORT):
    return {
        "display_information": {"name": "Slack MCP", "description": "Slack tools for MCP clients, acting as the user who installs it",
                                "background_color": "#4e546b"},
        "oauth_config": {
            "redirect_urls": [f"http://localhost:{port}/callback"],
            "scopes": {"user": USER_SCOPES},
            "pkce_enabled": True,
        },
        "settings": {
            "org_deploy_enabled": False,
            "socket_mode_enabled": False,
            "is_mcp_enabled": True,
            "token_rotation_enabled": False,
        },
    }
