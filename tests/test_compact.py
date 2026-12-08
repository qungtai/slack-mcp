"""Offline tests for slack_mcp/compact.py: field allowlists, new dicts, and the size cut on message lists."""
import json

from slack_mcp import compact

MESSAGE = {
    "ts": "1793160863.754639", "user": "U1", "text": "hello", "type": "message", "subtype": None,
    "thread_ts": "1793160000.000000", "reply_count": 2, "reply_users_count": 1,
    "client_msg_id": "abc-123", "team": "T1", "bot_id": "B1",
    "bot_profile": {"id": "B1", "name": "deploys", "app_id": "A1", "icons": {f"image_{size}": "u" for size in (36, 48, 72, 192, 512)}},
    "blocks": [{"type": "rich_text", "elements": [{"type": "text", "text": "hello"}]} for _ in range(10)],
    "metadata": {"event_type": "message", "event_payload": {"x": "y" * 500}},
    "reactions": [{"name": "eyes", "count": 3, "users": ["U1", "U2", "U3"]}],
    "files": [{"id": "F1", "name": "plan.pdf", "mimetype": "application/pdf", "size": 10, "url_private": "u", "thumb_360": "t"}],
    "attachments": [{"author_name": "Ann", "text": "hi", "fallback": "hi", "color": "36a64f", "service_name": "github",
                     "files": [{"id": "F2", "name": "a.txt", "thumb_360": "t"}]}],
}


def test_message_keeps_the_useful_fields_and_drops_the_bulk():
    out = compact.message(MESSAGE)
    assert set(out) == {"ts", "user", "text", "type", "thread_ts", "reply_count", "reply_users_count", "reactions", "files", "attachments", "bot_id"}
    assert "blocks" not in out and "bot_profile" not in out and "metadata" not in out


def test_nested_shapes_are_stripped_too():
    out = compact.message(MESSAGE)
    assert out["reactions"] == [{"name": "eyes", "count": 3}]
    assert set(out["files"][0]) == {"id", "name", "mimetype", "size", "url_private"}
    assert set(out["attachments"][0]) == {"author_name", "text", "files"}
    assert set(out["attachments"][0]["files"][0]) == {"id", "name"}


def test_strippers_return_new_dicts_and_never_mutate_the_input():
    before = json.dumps(MESSAGE, sort_keys=True)
    out = compact.message(MESSAGE)
    out["text"] = "changed"
    out["reactions"][0]["count"] = 99
    out["files"][0]["name"] = "other"
    assert json.dumps(MESSAGE, sort_keys=True) == before
    assert MESSAGE["text"] == "hello"
    assert MESSAGE["reactions"][0]["count"] == 3


def test_channel_and_user_shapes():
    channel = {"id": "C1", "name": "ops", "is_private": True, "num_members": 12, "topic": {"value": "t", "creator": "U1"},
               "purpose": {"value": "p"}, "created": 100, "icon": {"image_34": "u"}}
    out = compact.channel(channel)
    assert set(out) == {"id", "name", "is_private", "num_members", "topic", "purpose", "created"}
    assert out["topic"] == {"value": "t"}
    user = {"id": "U1", "name": "ada", "real_name": "Ada", "profile": {"email": "a@b.io", "title": "Eng", "image_512": "u", "image_48": "u"}}
    assert compact.user(user) == {"id": "U1", "name": "ada", "real_name": "Ada", "email": "a@b.io", "title": "Eng"}


def test_list_items_drop_the_markup_copy_of_a_cell():
    item = {"id": "Rec1", "fields": [{"column_id": "Ct", "text": "Ship it", "rich_text": [{"type": "rich_text", "elements": [{"text": "Ship it"}]}],
                                     "select": ["todo"], "empty": None}]}
    out = compact.list_item(item)
    assert out["fields"][0] == {"column_id": "Ct", "text": "Ship it", "select": ["todo"]}
    assert item["fields"][0]["rich_text"]


def test_message_lists_shrink_by_more_than_half():
    messages = [dict(MESSAGE, ts=f"179316086{i}.000000") for i in range(20)]
    raw = len(json.dumps(messages))
    compact_size = len(json.dumps(compact.messages(messages)))
    assert compact_size < raw * 0.4, f"{compact_size} is not under 40% of {raw}"


def test_non_dict_entries_pass_through():
    assert compact.messages([None, "x"]) == [None, "x"]
    assert compact.channels([]) == []
