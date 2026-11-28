"""Live checks for the server, auth and the guard through a real MCP stdio session, confined to SLACK_MCP_E2E_CHANNEL.
Usage: python tests/e2e_core.py [--transient]   (needs SLACK_MCP_E2E_CHANNEL, also listed in SLACK_MCP_WRITE_CHANNELS)"""
import json
import os
import subprocess
import sys
import tempfile

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from slack_mcp import auth

CHANNEL = os.environ.get("SLACK_MCP_E2E_CHANNEL", "")
OTHER_CHANNEL, OTHER_DM = "C0000000000", "D0000000000"
failed = []


def check(name, fn):
    try:
        result = fn()
    except Exception as e:
        failed.append(name)
        print(f"FAIL {name}: {type(e).__name__}: {e}")
        return None
    if isinstance(result, str):
        failed.append(name)
        print(f"FAIL {name}: {result}")
    else:
        print(f"PASS {name}")
    return result


def session(env_extra=None, calls=None):
    """Run calls(session) against a fresh server with the current environment plus env_extra."""
    async def go():
        env = {**os.environ, **(env_extra or {})}
        with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
            params = StdioServerParameters(command=sys.executable, args=["-m", "slack_mcp"], env=env)
            async with stdio_client(params, errlog=errlog) as (read, write):
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    return await calls(s)
    return anyio.run(go)


def call(env_extra, name, arguments):
    async def calls(s):
        return await s.call_tool(name, arguments)
    return session(env_extra, calls)


def refused(out, var):
    return True if out.isError and var in out.content[0].text else f"expected a {var} refusal, got isError={out.isError}: {out.content[0].text[:200]}"


def handshake():
    async def calls(s):
        return (await s.list_tools()).tools
    tools = session(None, calls)
    names = [t.name for t in tools]
    if len(names) != len(set(names)) or "slack_send_message" not in names:
        return f"unexpected tool list: {len(names)} tools"
    return True


def send_and_delete():
    sent = call(None, "slack_send_message", {"channel_id": CHANNEL, "message": "slack-mcp e2e_core: guard allows the listed channel"})
    if sent.isError:
        return sent.content[0].text
    ts = json.loads(sent.content[0].text)["ts"]
    deleted = call(None, "slack_delete_message", {"channel_id": CHANNEL, "ts": ts})
    return True if not deleted.isError else deleted.content[0].text


def toolset_filter():
    async def calls(s):
        return {t.name for t in (await s.list_tools()).tools}
    names = session({"SLACK_MCP_TOOLSETS": "search"}, calls)
    return True if names and all(n.startswith("slack_search_") for n in names) else f"toolset search exposed {sorted(names)}"


def read_only_server():
    sent = call({"SLACK_MCP_READ_ONLY": "true"}, "slack_send_message", {"channel_id": CHANNEL, "message": "must not post"})
    problem = refused(sent, "SLACK_MCP_READ_ONLY")
    if problem is not True:
        return problem
    info = call({"SLACK_MCP_READ_ONLY": "true"}, "slack_api_call", {"method": "auth.test", "http_get": True})
    return True if not info.isError else info.content[0].text


def api_call_read_and_denylist():
    ok = call(None, "slack_api_call", {"method": "auth.test", "http_get": True})
    if ok.isError or not json.loads(ok.content[0].text).get("user_id"):
        return ok.content[0].text
    denied = call(None, "slack_api_call", {"method": "admin.users.list"})
    return True if denied.isError and "refuses" in denied.content[0].text else "admin.users.list was not refused"


def read_only_validates_but_does_not_upload():
    valid = call({"SLACK_MCP_READ_ONLY": "true"}, "slack_validate_blocks", {"blocks": [{"type": "divider"}]})
    if valid.isError:
        return valid.content[0].text
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
        fh.write(b"not a real png")
    try:
        up = call({"SLACK_MCP_READ_ONLY": "true"}, "slack_upload_file", {"channel_id": CHANNEL, "path": fh.name})
    finally:
        os.unlink(fh.name)
    return refused(up, "SLACK_MCP_READ_ONLY")


def cli_status_hides_the_token():
    out = subprocess.run([sys.executable, "-m", "slack_mcp", "auth", "status"], capture_output=True, text=True, timeout=60)
    token = auth.get_token()
    if out.returncode or token in out.stdout + out.stderr:
        return f"exit {out.returncode}: {out.stderr.strip()[-200:]}"
    return True if "team:" in out.stdout and "scopes" in out.stdout else out.stdout[:200]


def main():
    if not CHANNEL:
        sys.exit("set SLACK_MCP_E2E_CHANNEL (also listed in SLACK_MCP_WRITE_CHANNELS)")
    if CHANNEL not in os.environ.get("SLACK_MCP_WRITE_CHANNELS", ""):
        sys.exit("SLACK_MCP_WRITE_CHANNELS must list SLACK_MCP_E2E_CHANNEL")
    check("stdio handshake lists unique tools", handshake)
    check("send and delete in the listed channel", send_and_delete)
    check("write to an unlisted channel is refused", lambda: refused(
        call(None, "slack_send_message", {"channel_id": OTHER_CHANNEL, "message": "must not post"}), "SLACK_MCP_WRITE_CHANNELS"))
    check("write to a DM is refused", lambda: refused(
        call(None, "slack_send_message", {"channel_id": OTHER_DM, "message": "must not post"}), "SLACK_MCP_ALLOW_DMS"))
    check("reaction on an unlisted channel is refused", lambda: refused(
        call(None, "slack_add_reaction", {"channel_id": OTHER_CHANNEL, "message_ts": "1.2", "emoji": "eyes"}), "SLACK_MCP_WRITE_CHANNELS"))
    check("mark read outside the list is refused (no-trace)", lambda: refused(
        call(None, "slack_mark_read", {"channel_id": OTHER_CHANNEL, "ts": "1.2"}), "SLACK_MCP_NO_TRACE"))
    check("slack_api_call goes through the guard", lambda: refused(
        call(None, "slack_api_call", {"method": "chat.postMessage", "params": {"channel": OTHER_CHANNEL, "text": "must not post"}}),
        "SLACK_MCP_WRITE_CHANNELS"))
    check("draft to an unlisted channel is refused", lambda: refused(
        call(None, "slack_send_message_draft", {"channel_id": OTHER_CHANNEL, "message": "must not save"}), "SLACK_MCP_WRITE_CHANNELS"))
    check("creating a channel is refused without ALLOW_CREATE", lambda: refused(
        call(None, "slack_create_conversation", {"channel_name": "slack-mcp-e2e-never"}), "SLACK_MCP_ALLOW_CREATE"))
    check("sharing a canvas with a user is refused without ALLOW_DMS", lambda: refused(
        call(None, "slack_canvas_admin", {"action": "access_set", "canvas_id": "F0000000000", "access_level": "read", "user_ids": ["U0000000000"]}),
        "SLACK_MCP_ALLOW_DMS"))
    check("a reminder for another user is refused without ALLOW_DMS", lambda: refused(
        call(None, "slack_api_call", {"method": "reminders.add", "params": {"text": "x", "time": "in 5 minutes", "user": "U0000000000"}}),
        "SLACK_MCP_ALLOW_DMS"))
    check("read-only server refuses writes and allows reads", read_only_server)
    check("read-only server validates blocks but refuses uploads", read_only_validates_but_does_not_upload)
    check("slack_api_call reads and keeps its denylist", api_call_read_and_denylist)
    check("SLACK_MCP_TOOLSETS filters the tool list", toolset_filter)
    check("auth status never prints the token", cli_status_hides_the_token)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
