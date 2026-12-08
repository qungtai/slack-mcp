"""MCP server: serves the local tool modules over stdio or streamable HTTP and, when SLACK_MCP_HOSTED=true, forwards the rest to Slack's hosted MCP server."""
import json
import sys

import anyio
from mcp import ClientSession, types
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import __version__, tools
from .auth import get_token
from .config import LOOPBACK_HOSTS, settings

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


def http_server(host, port):
    """The session manager and uvicorn server for the streamable HTTP transport (loopback only, no authentication)."""
    import uvicorn
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.transport_security import TransportSecuritySettings
    manager = StreamableHTTPSessionManager(
        app=server, json_response=True, stateless=True,
        # Only loopback hosts and origins may reach the endpoint: a page on another origin cannot post to it.
        security_settings=TransportSecuritySettings(
            allowed_hosts=[f"{name}:*" for name in LOOPBACK_HOSTS],
            allowed_origins=[f"http://{name}:*" for name in LOOPBACK_HOSTS],
        ),
    )

    async def app(scope, receive, send):
        # uvicorn only detects ASGI 3 from a plain function, not from the manager's bound method.
        await manager.handle_request(scope, receive, send)

    config = uvicorn.Config(app, host=host, port=port, log_level="error")
    return manager, uvicorn.Server(config)


async def serve_http():
    for line in ERRORS:
        print(f"slack-mcp: {line}", file=sys.stderr)
    host, port = settings.host, settings.port
    print(f"slack-mcp: serving MCP over HTTP on http://{host}:{port}/mcp (loopback only, no authentication)", file=sys.stderr)
    manager, httpd = http_server(host, port)
    async with manager.run():
        await httpd.serve()


def main():
    anyio.run(serve)


def main_http():
    anyio.run(serve_http)
