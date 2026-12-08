"""Tool module registry. A module exports TOOLSET, TOOLS = {name: (fn, description, input_schema)}, READ_ONLY and DESTRUCTIVE."""
import importlib

from ..session import configured as session_configured

MODULES = ("messages", "personal", "channels", "files", "reading", "people", "search", "content", "canvases", "lists", "plots", "admin", "diagnostics", "workflows", "bot_tools", "enterprise_tools", "session_tools")


def load(toolsets=None):
    """Import every module in MODULES and merge their tools.

    Returns (tools, read_only, destructive, errors). tools maps name to (fn, description, schema, toolset).
    A module that fails to import, a duplicate tool name or an unknown toolset adds a line to errors; the rest still load.
    The session toolset loads only when both browser-session values are configured; SLACK_MCP_TOOLSETS can still exclude it.
    """
    tools, read_only, destructive, errors, seen = {}, set(), set(), [], set()
    for name in MODULES:
        try:
            mod = importlib.import_module(f"{__name__}.{name}")
        except Exception as e:
            errors.append(f"tools.{name}: {type(e).__name__}: {e}")
            continue
        seen.add(mod.TOOLSET)
        if mod.TOOLSET == "session" and not session_configured():
            continue
        if (toolsets is None and mod.TOOLSET in {"bot", "enterprise"}) or (toolsets is not None and mod.TOOLSET not in toolsets):
            continue
        for tool, (fn, desc, schema) in mod.TOOLS.items():
            if tool in tools:
                errors.append(f"tools.{name}: duplicate tool name {tool}")
                continue
            tools[tool] = (fn, desc, schema, mod.TOOLSET)
        read_only |= set(mod.READ_ONLY)
        destructive |= set(mod.DESTRUCTIVE)
    errors += [f"SLACK_MCP_TOOLSETS: unknown toolset {t}" for t in sorted((toolsets or set()) - seen)]
    return tools, read_only, destructive, errors
