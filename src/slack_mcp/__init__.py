"""Slack MCP server that acts as the authenticated user."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("slack-user-mcp")
except PackageNotFoundError:
    __version__ = "0.0.0"
