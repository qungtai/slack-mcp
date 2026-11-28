"""Start `python -m slack_mcp` over stdio, run initialize + tools/list and print every tool with its R/D flags.

Fails when a tool module did not load (the server reports it on stderr) or two tools share a name.
Usage: python tests/list_tools.py
"""
import os
import sys
import tempfile

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    env = {**os.environ, "SLACK_MCP_TOKEN": "xoxp-handshake-only"}
    for name in [n for n in env if n.startswith("SLACK_MCP_") and n != "SLACK_MCP_TOKEN"]:
        del env[name]
    with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
        params = StdioServerParameters(command=sys.executable, args=["-m", "slack_mcp"], env=env)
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
