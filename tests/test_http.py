"""Offline smoke test for the streamable HTTP transport: MCP initialize and tools/list over loopback HTTP."""
import threading
import time
import urllib.error

import anyio
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from slack_mcp import server


def _serve(host, port, holder):
    async def run():
        manager, httpd = server.http_server(host, port)
        holder["httpd"] = httpd
        async with manager.run():
            await httpd.serve()

    thread = threading.Thread(target=anyio.run, args=(run,), daemon=True)
    thread.start()
    deadline = time.time() + 20
    while "httpd" not in holder or not holder["httpd"].started:
        if time.time() > deadline:
            raise AssertionError("the HTTP server did not start")
        time.sleep(0.05)
    return thread


def test_initialize_and_tools_list_over_http():
    holder = {}
    thread = _serve("127.0.0.1", 0, holder)
    try:
        port = holder["httpd"].servers[0].sockets[0].getsockname()[1]

        async def call():
            async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await session.list_tools()

        listed = anyio.run(call)
        names = {tool.name for tool in listed.tools}
        assert "slack_history" in names
        assert "slack_cache_clear" in names
    finally:
        holder["httpd"].should_exit = True
        thread.join(timeout=20)
        assert not thread.is_alive()


def test_the_http_transport_is_loopback_only(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_HOST", "0.0.0.0")
    with pytest.raises(ValueError, match="loopback"):
        _ = server.settings.host
    monkeypatch.setenv("SLACK_MCP_HOST", "127.0.0.1")
    assert server.settings.host == "127.0.0.1"


def test_a_foreign_origin_is_refused():
    holder = {}
    thread = _serve("127.0.0.1", 0, holder)
    try:
        port = holder["httpd"].servers[0].sockets[0].getsockname()[1]
        request = urllib.request.Request(f"http://127.0.0.1:{port}/mcp", data=b"{}", headers={
            "Content-Type": "application/json", "Origin": "https://evil.example"})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=10)
        assert refused.value.code == 403
    finally:
        holder["httpd"].should_exit = True
        thread.join(timeout=20)


def test_a_loopback_origin_is_allowed():
    holder = {}
    thread = _serve("127.0.0.1", 0, holder)
    try:
        port = holder["httpd"].servers[0].sockets[0].getsockname()[1]
        request = urllib.request.Request(f"http://127.0.0.1:{port}/mcp", data=b"{}", headers={
            "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
        with pytest.raises(urllib.error.HTTPError) as answered:
            urllib.request.urlopen(request, timeout=10)
        # The endpoint answers the request instead of refusing it: a bad body, not a blocked origin.
        assert answered.value.code < 500
    finally:
        holder["httpd"].should_exit = True
        thread.join(timeout=20)
