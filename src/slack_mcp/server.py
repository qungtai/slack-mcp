"""MCP stdio server: serves the local tool modules and, when SLACK_MCP_HOSTED=true, forwards the rest to Slack's hosted MCP server."""
import json
import sys

import anyio
from mcp import ClientSession, types
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import __version__, tools
from .auth import get_token
from .config import settings

REMOTE_URL = "https://mcp.slack.com/mcp"

server = Server("slack-mcp", version=__version__)
LOCAL, READ_ONLY, DESTRUCTIVE, ERRORS = tools.load(settings.toolsets)
_remote = None


def _annotations(name):
    return types.ToolAnnotations(readOnlyHint=name in READ_ONLY, destructiveHint=name in DESTRUCTIVE, openWorldHint=True)


def _local_tool(name):
    _, desc, schema, _ = LOCAL[name]
    return types.Tool(name=name, description=desc, inputSchema=schema, annotations=_annotations(name))


def _restricted():
    return settings.read_only or settings.write_channels is not None


async def _with_remote(fn):
    headers = {"Authorization": f"Bearer {await anyio.to_thread.run_sync(get_token)}"}
    async with streamablehttp_client(REMOTE_URL, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session)


async def _remote_tools():
    """Hosted tools without a local twin. The guard cannot see inside them, so a restricted server only exposes read-only ones."""
    global _remote
    if settings.read_channels is not None:
        return {}
    if _remote is None:
        try:
            listed = (await _with_remote(lambda s: s.list_tools())).tools
        except Exception as e:  # keep local tools usable when mcp.slack.com is unreachable
            print(f"slack-mcp: hosted tools unavailable: {e}", file=sys.stderr)
            return {}
        _remote = {t.name: t for t in listed if t.name not in LOCAL}
    return {name: tool for name, tool in _remote.items()
            if not _restricted() or (tool.annotations and tool.annotations.readOnlyHint)}


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    out = [_local_tool(n) for n in LOCAL]
    return out + list((await _remote_tools()).values()) if settings.hosted else out


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    if name in LOCAL:
        fn = LOCAL[name][0]
        try:
            result = await anyio.to_thread.run_sync(lambda: fn(**arguments))
        except Exception as e:
            raise RuntimeError(f"{type(e).__name__}: {e}") from e
        return [types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
    if settings.hosted and name in await _remote_tools():
        return await _with_remote(lambda s: s.call_tool(name, arguments))
    raise ValueError(f"unknown tool {name}")


async def serve():
    for line in ERRORS:
        print(f"slack-mcp: {line}", file=sys.stderr)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main():
    anyio.run(serve)
