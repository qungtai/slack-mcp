import json
import sys
import types as pytypes

import anyio
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from slack_mcp import server, tools


def fake_module(name, tool_names, toolset="demo", read_only=(), destructive=()):
    mod = pytypes.ModuleType(f"slack_mcp.tools.{name}")
    mod.TOOLSET = toolset
    mod.TOOLS = {n: (lambda **kw: {"echo": kw}, f"{n} description", {"type": "object", "properties": {"x": {"type": "string"}}, "required": []})
                 for n in tool_names}
    mod.READ_ONLY, mod.DESTRUCTIVE = set(read_only), set(destructive)
    return mod


@pytest.fixture
def only_modules(monkeypatch):
    def install(**mods):
        monkeypatch.setattr(tools, "MODULES", tuple(mods))
        for name, mod in mods.items():
            monkeypatch.setitem(sys.modules, f"slack_mcp.tools.{name}", mod)
    return install


def test_load_merges_modules_and_flags(only_modules):
    only_modules(a=fake_module("a", ["t1"], read_only=["t1"]), b=fake_module("b", ["t2"], "other", destructive=["t2"]))
    registry, read_only, destructive, errors = tools.load()
    assert sorted(registry) == ["t1", "t2"] and registry["t2"][3] == "other"
    assert read_only == {"t1"} and destructive == {"t2"} and errors == []


def test_load_keeps_going_when_a_module_is_missing_or_broken(only_modules, monkeypatch):
    only_modules(a=fake_module("a", ["t1"]))
    monkeypatch.setattr(tools, "MODULES", ("a", "missing", "broken"))
    monkeypatch.setitem(sys.modules, "slack_mcp.tools.broken", None)
    registry, _, _, errors = tools.load()
    assert list(registry) == ["t1"]
    assert len(errors) == 2 and errors[0].startswith("tools.missing") and errors[1].startswith("tools.broken")


def test_duplicate_tool_names_are_reported_and_the_first_wins(only_modules):
    only_modules(a=fake_module("a", ["t1"]), b=fake_module("b", ["t1"]))
    registry, _, _, errors = tools.load()
    assert registry["t1"][1] == "t1 description"
    assert errors == ["tools.b: duplicate tool name t1"]


def test_toolset_filter_and_unknown_toolset(only_modules):
    only_modules(a=fake_module("a", ["t1"], "one"), b=fake_module("b", ["t2"], "two"))
    registry, _, _, errors = tools.load({"two", "nope"})
    assert list(registry) == ["t2"]
    assert errors == ["SLACK_MCP_TOOLSETS: unknown toolset nope"]


def test_real_modules_declare_the_contract():
    registry, read_only, destructive, _ = tools.load()
    assert "slack_api_call" in registry
    assert read_only <= set(registry) and destructive <= set(registry)


def run_session(coro):
    async def go():
        async with create_connected_server_and_client_session(server.server) as session:
            return await coro(session)
    return anyio.run(go)


@pytest.fixture
def local(monkeypatch):
    def echo(**kw):
        return {"echo": kw}

    def boom(**kw):
        raise KeyError("oops")

    def refused(**kw):
        raise PermissionError("chat.postMessage on C9 refused: the channel id is not listed. Change SLACK_MCP_WRITE_CHANNELS to allow it.")

    schema = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
    monkeypatch.setattr(server, "LOCAL", {"echo": (echo, "Echo.", schema, "demo"), "boom": (boom, "Fails.", schema, "demo"),
                                          "refused": (refused, "Refused.", schema, "demo")})
    monkeypatch.setattr(server, "READ_ONLY", {"echo"})
    monkeypatch.setattr(server, "DESTRUCTIVE", {"boom"})


def test_list_tools_carries_annotations(local):
    listed = run_session(lambda s: s.list_tools()).tools
    flags = {t.name: (t.annotations.readOnlyHint, t.annotations.destructiveHint) for t in listed}
    assert flags == {"echo": (True, False), "boom": (False, True), "refused": (False, False)}


def test_call_returns_json_text(local):
    out = run_session(lambda s: s.call_tool("echo", {"x": "héllo"}))
    assert not out.isError and json.loads(out.content[0].text) == {"echo": {"x": "héllo"}}


def test_errors_become_readable_tool_errors(local):
    out = run_session(lambda s: s.call_tool("boom", {"x": "1"}))
    assert out.isError and out.content[0].text == "KeyError: 'oops'"
    out = run_session(lambda s: s.call_tool("refused", {"x": "1"}))
    assert out.isError and "SLACK_MCP_WRITE_CHANNELS" in out.content[0].text


def test_missing_required_argument_is_a_tool_error(local):
    out = run_session(lambda s: s.call_tool("echo", {}))
    assert out.isError and "x" in out.content[0].text


def test_unknown_tool_is_a_tool_error(local):
    out = run_session(lambda s: s.call_tool("nope", {}))
    assert out.isError and "nope" in out.content[0].text


def remote_tool(name, read_only):
    from mcp import types
    return types.Tool(name=name, description=name, inputSchema={"type": "object"}, annotations=types.ToolAnnotations(readOnlyHint=read_only))


@pytest.fixture
def hosted(local, monkeypatch):
    from mcp import types
    monkeypatch.setenv("SLACK_MCP_HOSTED", "true")
    monkeypatch.setattr(server, "_remote", None)
    calls = []

    async def fake_remote(fn):
        class Session:
            async def list_tools(self):
                return types.ListToolsResult(tools=[remote_tool("echo", True), remote_tool("hosted_read", True), remote_tool("hosted_write", False)])

            async def call_tool(self, name, arguments):
                calls.append(name)
                return [types.TextContent(type="text", text="remote")]
        return await fn(Session())

    monkeypatch.setattr(server, "_with_remote", fake_remote)
    return calls


def test_hosted_adds_remote_tools_but_local_names_win(hosted):
    names = [t.name for t in run_session(lambda s: s.list_tools()).tools]
    assert names == ["echo", "boom", "refused", "hosted_read", "hosted_write"]
    out = run_session(lambda s: s.call_tool("hosted_write", {}))
    assert out.content[0].text == "remote" and hosted == ["hosted_write"]
    run_session(lambda s: s.call_tool("echo", {"x": "1"}))
    assert hosted == ["hosted_write"]


def test_restricted_server_only_exposes_read_only_hosted_tools(hosted, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    assert [t.name for t in run_session(lambda s: s.list_tools()).tools][3:] == ["hosted_read"]
    out = run_session(lambda s: s.call_tool("hosted_write", {}))
    assert out.isError and hosted == []


def test_hosted_is_off_by_default(local, monkeypatch):
    monkeypatch.delenv("SLACK_MCP_HOSTED", raising=False)
    assert [t.name for t in run_session(lambda s: s.list_tools()).tools] == ["echo", "boom", "refused"]
