"""Start `python -m slack_mcp` over stdio, run initialize + tools/list and print every tool with its R/D flags.

Fails when a tool module did not load (the server reports it on stderr) or two tools share a name.
Usage: python tests/list_tools.py [command ...]
Without a command it starts this checkout with `python -m slack_mcp`; pass one (for example `uvx --from dist/<wheel> slack-user-mcp`) to test an installed build.
The environment is cleared of every SLACK_MCP_* variable except the handshake token, so the server sees a clean default surface.
The two session variables are the exception: when both are set they are passed through, which is how the optional session toolset gets checked.
"""
import os
import sys
import tempfile

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

KEPT = {"SLACK_MCP_TOKEN", "SLACK_MCP_SESSION_TOKEN", "SLACK_MCP_SESSION_COOKIE"}


async def main():
    env = {**os.environ, "SLACK_MCP_TOKEN": "xoxp-handshake-only"}
    for name in [n for n in env if n.startswith("SLACK_MCP_") and n not in KEPT]:
        del env[name]
    with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
        command = sys.argv[1:] or [sys.executable, "-m", "slack_mcp"]
        params = StdioServerParameters(command=command[0], args=command[1:], env=env)
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
        errlog.seek(0)
        stderr = errlog.read()
    names = [t.name for t in tools]
    problems = [line for line in stderr.splitlines() if line.startswith("slack-mcp:")]
    problems += [f"duplicate tool name {n}" for n in sorted({n for n in names if names.count(n) > 1})]
    for t in sorted(tools, key=lambda t: t.name):
        a = t.annotations
        print(("R" if a and a.readOnlyHint else "-") + ("D" if a and a.destructiveHint else "-"), t.name)
    print(f"total {len(tools)}", file=sys.stderr)
    if problems:
        sys.exit("\n".join(problems))


anyio.run(main)
