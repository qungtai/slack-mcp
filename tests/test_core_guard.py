import pytest

from slack_mcp import guard
from slack_mcp.guard import check, is_read, targets

WRITES = [
    ("chat.postMessage", {"channel": "C2", "text": "x"}),
    ("chat.update", {"channel": "C2", "ts": "1.2"}),
    ("chat.delete", {"channel": "C2", "ts": "1.2"}),
    ("chat.postEphemeral", {"channel": "C2", "user": "U1"}),
    ("chat.scheduleMessage", {"channel": "C2", "post_at": 1}),
    ("chat.deleteScheduledMessage", {"channel": "C2", "scheduled_message_id": "Q1"}),
    ("chat.meMessage", {"channel": "C2", "text": "x"}),
    ("files.completeUploadExternal", {"channel_id": "C2", "files": []}),
    ("canvases.create", {"channel_ids": ["C2"]}),
    ("conversations.canvases.create", {"channel_id": "C2"}),
    ("canvases.access.set", {"canvas_id": "F1", "channel_ids": ["C1", "C2"]}),
    ("conversations.archive", {"channel": "C2"}),
    ("conversations.kick", {"channel": "C2", "user": "U1"}),
    ("conversations.setTopic", {"channel": "C2", "topic": "x"}),
    ("reactions.add", {"channel": "C2", "timestamp": "1.2", "name": "x"}),
    ("pins.add", {"channel": "C2", "timestamp": "1.2"}),
    ("bookmarks.add", {"channel_id": "C2", "title": "x"}),
    ("slackLists.access.set", {"list_id": "F1", "channel_ids": "C2"}),
]


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")


@pytest.mark.parametrize("method,payload", WRITES)
def test_write_to_unlisted_channel_is_refused(listed, method, payload):
    with pytest.raises(PermissionError, match="SLACK_MCP_WRITE_CHANNELS"):
        check(method, payload)


@pytest.mark.parametrize("method,payload", WRITES)
def test_write_to_listed_channel_passes(listed, method, payload):
    check(method, {k: ["C1"] if isinstance(v, list) and k == "channel_ids" else "C1" if k.startswith("channel") else v for k, v in payload.items()})


def test_everything_is_open_without_a_list():
    check("chat.postMessage", {"channel": "C9"})
    check("chat.postMessage", {"channel": "D9"})


def test_comma_string_and_list_targets():
    assert sorted(targets({"channels": "C1, C2", "channel_ids": ["C3"], "channel": "C4"})) == ["C1", "C2", "C3", "C4"]


def test_one_unlisted_target_in_a_list_is_enough_to_refuse(listed):
    with pytest.raises(PermissionError, match="C2"):
        check("canvases.access.set", {"channel_ids": ["C1", "C2"]})


@pytest.mark.parametrize("target", ["D123", "U123", "W123"])
def test_dm_and_user_targets_are_refused_unless_allowed(listed, monkeypatch, target):
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_DMS"):
        check("chat.postMessage", {"channel": target})
    monkeypatch.setenv("SLACK_MCP_ALLOW_DMS", "true")
    check("chat.postMessage", {"channel": target})


def test_listed_dm_is_allowed(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "D123")
    check("chat.postMessage", {"channel": "D123"})


def test_opening_a_dm_needs_allow_dms(listed, monkeypatch):
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_DMS"):
        check("conversations.open", {"users": "U1"})
    monkeypatch.setenv("SLACK_MCP_ALLOW_DMS", "true")
    check("conversations.open", {"users": "U1"})


def test_writes_without_a_channel_target_pass(listed):
    check("files.getUploadURLExternal", {"filename": "a.png"})
    check("files.completeUploadExternal", {"files": [{"id": "F1"}]})
    check("users.profile.set", {"profile": {}})


def test_read_only_refuses_every_write(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    for method, payload in WRITES:
        with pytest.raises(PermissionError, match="SLACK_MCP_READ_ONLY"):
            check(method, payload)
    check("conversations.history", {"channel": "C1"})
    check("search.messages", {"query": "x"})


def test_read_allowlist(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_CHANNELS", "C1")
    check("conversations.history", {"channel": "C1"})
    with pytest.raises(PermissionError, match="SLACK_MCP_READ_CHANNELS"):
        check("conversations.history", {"channel": "C2"})
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_DMS"):
        check("conversations.replies", {"channel": "D1", "ts": "1.2"})
    check("users.list")
    check("chat.postMessage", {"channel": "C2"})


@pytest.mark.parametrize("method", ["conversations.mark", "conversations.join"])
def test_no_trace_refuses_mark_and_join_outside_the_write_list(monkeypatch, method):
    with pytest.raises(PermissionError, match="SLACK_MCP_NO_TRACE"):
        check(method, {"channel": "C1"})
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", "C1")
    check(method, {"channel": "C1"})
    with pytest.raises(PermissionError, match="SLACK_MCP_NO_TRACE"):
        check(method, {"channel": "C2"})
    monkeypatch.setenv("SLACK_MCP_NO_TRACE", "false")
    monkeypatch.delenv("SLACK_MCP_WRITE_CHANNELS")
    check(method, {"channel": "C2"})


@pytest.mark.parametrize("method", [
    "conversations.history", "conversations.replies", "conversations.info", "conversations.list", "conversations.members", "users.list",
    "users.info", "users.getPresence", "users.lookupByEmail", "users.conversations", "chat.getPermalink", "chat.scheduledMessages.list",
    "reactions.get", "reactions.list", "pins.list", "bookmarks.list", "files.list", "files.info", "search.messages", "search.all",
    "assistant.search.context", "auth.test", "team.info", "emoji.list", "canvases.sections.lookup", "slackLists.items.list",
    "slackLists.items.info", "slackLists.download.get", "slackLists.download.start", "usergroups.list", "usergroups.users.list",
    "reminders.list", "stars.list", "dnd.info", "dnd.teamInfo", "users.profile.get", "slackbot.skills.list",
])
def test_read_methods(method):
    assert is_read(method)


@pytest.mark.parametrize("method", [
    "chat.postMessage", "chat.update", "chat.delete", "chat.meMessage", "conversations.mark", "conversations.join", "conversations.open",
    "conversations.create", "reactions.add", "reactions.remove", "pins.add", "files.delete", "files.completeUploadExternal", "canvases.create",
    "canvases.access.set", "slackLists.items.create", "users.profile.set", "reminders.add", "slackbot.skills.create", "totally.unknownMethod",
])
def test_write_methods(method):
    assert not is_read(method)



DRAFT = {"client_msg_id": "x", "destinations": [{"channel_id": "C2", "thread_ts": "1.2"}], "blocks": []}


def test_drafts_are_checked_through_nested_destinations(listed):
    assert targets(DRAFT) == ["C2"]
    with pytest.raises(PermissionError, match="SLACK_MCP_WRITE_CHANNELS"):
        check("drafts.create", DRAFT)
    check("drafts.create", {**DRAFT, "destinations": [{"channel_id": "C1"}]})


def test_draft_to_a_user_needs_allow_dms(listed, monkeypatch):
    payload = {"destinations": [{"user_id": "U9"}]}
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_DMS"):
        check("drafts.create", payload)
    monkeypatch.setenv("SLACK_MCP_ALLOW_DMS", "true")
    check("drafts.create", payload)


@pytest.mark.parametrize("method", ["drafts.create", "drafts.update", "drafts.delete"])
def test_a_draft_call_without_a_destination_is_refused(listed, method):
    with pytest.raises(PermissionError, match="destination"):
        check(method, {"draft_id": "Dr1"})


def test_one_unlisted_draft_destination_is_enough_to_refuse(listed):
    with pytest.raises(PermissionError, match="C2"):
        check("drafts.create", {"destinations": [{"channel_id": "C1"}, {"channel_id": "C2"}]})


def test_drafts_are_refused_in_read_only_mode(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    with pytest.raises(PermissionError, match="SLACK_MCP_READ_ONLY"):
        check("drafts.create", DRAFT)


def test_blocks_validate_is_a_read(monkeypatch):
    assert is_read("blocks.validate")
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    check("blocks.validate", {"blocks": []})


def test_read_only_refuses_the_upload_url_call(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "true")
    assert not is_read("files.getUploadURLExternal")
    with pytest.raises(PermissionError, match="SLACK_MCP_READ_ONLY"):
        check("files.getUploadURLExternal", {"filename": "a.png", "length": 3})


@pytest.mark.parametrize("method", ["conversations.create", "usergroups.create"])
def test_creating_needs_allow_create_while_a_write_list_is_set(listed, monkeypatch, method):
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_CREATE"):
        check(method, {"name": "new"})
    monkeypatch.setenv("SLACK_MCP_ALLOW_CREATE", "true")
    check(method, {"name": "new"})


def test_creating_is_open_without_a_write_list():
    check("conversations.create", {"name": "new"})
    check("usergroups.create", {"name": "new"})


@pytest.mark.parametrize("method,payload", [
    ("canvases.access.set", {"canvas_id": "F1", "access_level": "read", "user_ids": ["U9"]}),
    ("canvases.access.delete", {"canvas_id": "F1", "user_ids": ["U9"]}),
    ("slackLists.access.set", {"list_id": "F1", "access_level": "read", "user_ids": ["U9"]}),
    ("conversations.invite", {"channel": "C1", "users": "U9,U8"}),
    ("usergroups.users.update", {"usergroup": "S1", "users": "U9"}),
])
def test_writes_about_other_people_need_allow_dms(listed, monkeypatch, method, payload):
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_DMS"):
        check(method, payload)
    monkeypatch.setenv("SLACK_MCP_ALLOW_DMS", "true")
    check(method, payload)


def test_reminders_for_other_people_need_allow_dms(listed, monkeypatch):
    monkeypatch.setattr(guard, "_owner_id", lambda: "U1")
    check("reminders.add", {"text": "x", "time": "in 5 minutes"})
    check("reminders.add", {"text": "x", "time": "in 5 minutes", "user": "U1"})
    with pytest.raises(PermissionError, match="SLACK_MCP_ALLOW_DMS"):
        check("reminders.add", {"text": "x", "time": "in 5 minutes", "user": "U2"})


def test_the_owner_lookup_is_not_made_for_reminders_without_a_user(listed, monkeypatch):
    monkeypatch.setattr(guard, "_owner_id", lambda: pytest.fail("auth.test called"))
    check("reminders.add", {"text": "x", "time": "in 5 minutes"})


@pytest.mark.parametrize("method,payload", [
    ("users.profile.set", {"profile": {"status_text": "x"}}),
    ("users.setPresence", {"presence": "away"}),
    ("stars.add", {"file": "F1"}),
    ("reminders.complete", {"reminder": "Rm1"}),
    ("canvases.create", {"title": "x"}),
    ("slackLists.create", {"name": "x"}),
    ("canvases.access.set", {"canvas_id": "F1", "access_level": "read"}),
])
def test_writes_about_the_token_owner_stay_allowed(listed, method, payload):
    check(method, payload)


def test_people_rules_are_off_without_a_write_list():
    check("canvases.access.set", {"canvas_id": "F1", "access_level": "read", "user_ids": ["U9"]})
    check("conversations.invite", {"channel": "C1", "users": "U9"})
