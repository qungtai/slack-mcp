from unittest.mock import patch

import pytest

from slack_mcp.tools import channels, diagnostics, files, messages, people, personal, plots, reading, workflows


def test_conversations_pagination():
    with patch.object(channels, "api", return_value={"channels": [{"id": "C1"}], "response_metadata": {"next_cursor": "next"}}) as call:
        assert channels.list_conversations(["im", "public_channel"], True, 25, "cursor", "T1")["next_cursor"] == "next"
        call.assert_called_once_with("conversations.list", {"types": "im,public_channel", "exclude_archived": True, "limit": 25, "cursor": "cursor", "team_id": "T1"}, get=True)
    with pytest.raises(ValueError):
        channels.list_conversations(["invalid"])


def test_bot_and_dnd():
    with patch.object(people, "api", return_value={"bot": {"id": "B1"}}):
        assert people.bot_info("B1")["id"] == "B1"
    with patch.object(personal, "api", return_value={"users": {"U1": {"dnd_enabled": True}}}) as call:
        assert personal.dnd_team_info(["U1"], "T1")["users"]["U1"]["dnd_enabled"]
        call.assert_called_once_with("dnd.teamInfo", {"users": "U1", "team_id": "T1"}, get=True)
    with pytest.raises(ValueError):
        personal.dnd_team_info([])


def test_bot_author_lookup_once_and_unknown():
    reading._BOT_CACHE.clear()
    with patch.object(reading, "get_token", return_value="fake-token"), patch.object(reading, "api", return_value={"bot": {"name": "helper"}}) as call:
        directory = reading.Directory()
        message = {"ts": "1", "bot_id": "B1", "text": "hello"}
        assert reading._message(message, directory, False)["user"] == "helper"
        assert reading._message(message, directory, False)["user"] == "helper"
        assert call.call_count == 1
    with patch.object(reading, "get_token", return_value="fake-token"), patch.object(reading, "api", side_effect=RuntimeError("bot_not_found")):
        assert reading.Directory().bot_name("B2") == "B2"


def test_diagnostics_and_workflow_contracts():
    with patch.object(diagnostics, "api", return_value={"ok": True}) as call:
        diagnostics.workspace_plan()
        call.assert_called_once_with("team.billing.info", encoding="form")
    with patch.object(workflows, "api", return_value={"ok": True}) as call:
        workflows.featured_workflows("remove", channel_id="C1", trigger_ids=["Ft1"])
        call.assert_called_once_with("workflows.featured.remove", {"channel_id": "C1", "trigger_ids": ["Ft1"]})
    with pytest.raises(ValueError):
        workflows.featured_workflows("set", channel_id="C1", trigger_ids=[])


def test_upload_and_plot_preflight(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"image")
    with patch.object(files, "preflight_write", side_effect=PermissionError("denied")), patch.object(files, "_send_bytes") as send:
        with pytest.raises(PermissionError):
            files.upload_to_channel("C1", str(path))
        send.assert_not_called()
    with patch.object(messages, "preflight_write", side_effect=PermissionError("denied")), patch.object(messages, "upload_unshared") as upload:
        with pytest.raises(PermissionError):
            messages.post_image("C1", str(path))
        upload.assert_not_called()
    with patch.object(plots, "preflight_write", side_effect=PermissionError("denied")), patch.object(plots, "render") as render:
        with pytest.raises(PermissionError):
            plots.post_plot("response_curve", "title", channel_id="C1", x=[0, 1], lines=[{"name": "a", "y": [-1, 2]}])
        render.assert_not_called()


def test_edge_cases_and_pagination():
    from slack_mcp.tools import canvases, lists

    with pytest.raises(ValueError, match="too wide"):
        canvases.canvas_table(["h"] * 200, [["v"] * 200])
    with pytest.raises(ValueError, match="unique"):
        lists._choices(["Same", "Same"], "Priority")
    with pytest.raises(ValueError):
        lists._number("nan", "value")
    assert not messages._is_number(float("inf"))
    with patch.object(messages, "api", return_value={"scheduled_messages": [], "response_metadata": {"next_cursor": "next"}}) as call:
        assert messages.list_scheduled_messages(cursor="first")["next_cursor"] == "next"
        assert call.call_args.args[1]["cursor"] == "first"
    with patch.object(personal, "api", side_effect=[{"profile": {"status_text": "working", "status_emoji": ":wave:", "status_expiration": 0}}, {"ok": True}]) as call:
        personal._set_status("new", None, None, None)
        assert call.call_args.args[1]["profile"]["status_emoji"] == ":wave:"
    with patch.object(lists, "api"), patch.object(lists, "file_permalink", return_value="url"):
        assert lists.slack_update_list("F1", description="")["updated"] == ["description"]


def test_remote_files_and_public_link():
    from slack_mcp.tools import files

    with patch.object(files, "api", return_value={"files": [], "response_metadata": {"next_cursor": "next"}}) as call:
        assert files.remote_files("list", cursor="first")["next_cursor"] == "next"
        assert call.call_args.kwargs["encoding"] == "form"
    with patch.object(files, "preflight_write", side_effect=PermissionError("denied")), patch.object(files, "api") as call:
        with pytest.raises(PermissionError):
            files.remote_files("share", file_id="F1", channels=["C1"])
        call.assert_not_called()
    with patch.object(files, "api", return_value={"file": {"permalink_public": "https://example.test"}}) as call:
        assert files.public_file_link("share", "F1")["file"]["permalink_public"]
        call.assert_called_once_with("files.sharedPublicURL", {"file": "F1"}, encoding="form")


def test_third_party_call_contract():
    with patch.object(personal, "api", return_value={"ok": True, "call": {"id": "R1"}}) as call:
        assert personal.third_party_call("add", external_unique_id="external", join_url="https://example.test")["call"]["id"] == "R1"
        assert call.call_args.args[0] == "calls.add"
        personal.third_party_call("participants_remove", id="R1", users=[{"slack_id": "U1"}])
        assert call.call_args.args[0] == "calls.participants.remove"
    with pytest.raises(ValueError):
        personal.third_party_call("add", join_url="https://example.test")


def test_message_controls_and_conflicts():
    with patch.object(messages, "api", return_value={"channel": "C1", "ts": "1"}) as call:
        messages.send_message("C1", "fallback", unfurl_media=False, mrkdwn=False, attachments=[])
        assert call.call_args.args[1]["unfurl_media"] is False
        assert call.call_args.args[1]["attachments"] == []
        messages.send_message("C1", markdown_text="**hello**")
        assert call.call_args.args[1]["markdown_text"] == "**hello**"
    with pytest.raises(ValueError):
        messages.send_message("C1", "fallback", markdown_text="hello")


def test_capability_report_distinguishes_grants():
    with patch.object(diagnostics, "request", return_value=({"team_id": "T1", "user_id": "U1"}, {"x-oauth-scopes": "users:read, chat:write"})), \
            patch.object(diagnostics, "search_capabilities", return_value={"enabled": True}):
        report = diagnostics.capability_report()
    assert report["observed_user_scopes"] == ["chat:write", "users:read"]
    assert "users:read" in report["requested_user_scopes"]
    with patch.object(diagnostics, "request", return_value=({}, {})), patch.object(diagnostics, "search_capabilities", side_effect=RuntimeError("missing_scope")):
        report = diagnostics.capability_report()
    assert report["observed_user_scopes"] is None
    assert "missing_scope" in report["search"]["error"]


def test_bot_cache_isolated_by_token_and_expires():
    reading._BOT_CACHE.clear()
    with patch.object(reading, "get_token", side_effect=["fake-a", "fake-a", "fake-b", "fake-a"]), \
            patch.object(reading.time, "monotonic", side_effect=[0, 1, 2, 301]), \
            patch.object(reading, "api", side_effect=[{"bot": {"name": "one"}}, {"bot": {"name": "two"}}, {"bot": {"name": "three"}}]) as call:
        assert [reading.Directory().bot_name("B1") for _ in range(4)] == ["one", "one", "two", "three"]
        assert call.call_count == 3


def test_resolution_ambiguity_and_exact_permalink():
    with patch.object(reading, "paginate", return_value=[{"id": "U1", "name": "sam"}, {"id": "U2", "name": "sam"}]):
        with pytest.raises(ValueError, match="matched 2"):
            reading.resolve_entity("user", "sam")
    with patch.object(reading, "api", return_value={"messages": [{"ts": "1712345678.123456", "text": "hi"}]}) as call:
        assert reading.read_permalink("https://team.slack.com/archives/C1/p1712345678123456")["message"]["text"] == "hi"
        assert call.call_args.args[1]["channel"] == "C1"
    with pytest.raises(ValueError):
        reading.read_permalink("https://evil.example/archives/C1/p1712345678123456")


def test_user_identity_cache_isolated():
    reading._USER_CACHE.clear()
    with patch.object(reading, "get_token", side_effect=["fake-a", "fake-a", "fake-b"]), \
            patch.object(reading, "api", side_effect=[{"user": {"name": "one"}}, {"user": {"name": "two"}}]) as call:
        assert [reading.Directory().name("U1") for _ in range(3)] == ["one", "one", "two"]
        assert call.call_count == 2


def test_batch_checks_every_file_before_upload(tmp_path):
    first = tmp_path / "first.txt"
    first.write_text("x")
    with patch.object(files, "_send_bytes") as send:
        with pytest.raises(FileNotFoundError):
            files.upload_files("C1", [str(first), str(tmp_path / "missing")])
        send.assert_not_called()
    with patch.object(files, "preflight_write", side_effect=PermissionError("denied")), patch.object(files, "_send_bytes") as send:
        with pytest.raises(PermissionError):
            files.upload_files("C1", [str(first)])
        send.assert_not_called()


def test_batch_completion_once_and_partial_failure(tmp_path):
    paths = [tmp_path / "a", tmp_path / "b"]
    for path in paths:
        path.write_text("x")
    with patch.object(files, "preflight_write"), patch.object(files, "_send_bytes", side_effect=["F1", "F2"]), \
            patch.object(files, "api", return_value={"ok": True}) as call:
        assert len(files.upload_files("C1", [str(p) for p in paths])["files"]) == 2
        assert call.call_count == 1
        assert call.call_args.args[0] == "files.completeUploadExternal"
    with patch.object(files, "preflight_write"), patch.object(files, "_send_bytes", side_effect=["F1", RuntimeError("upload failed")]), \
            patch.object(files, "api") as call:
        with pytest.raises(RuntimeError, match="F1"):
            files.upload_files("C1", [str(p) for p in paths])
        call.assert_not_called()


def test_canvas_cleanup_before_creation_and_partial_after(tmp_path):
    from slack_mcp.tools import canvases

    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    with patch.object(canvases, "upload_unshared", return_value={"file_id": "F1", "permalink": "https://example.test/f"}), \
            patch.object(canvases, "api", side_effect=[RuntimeError("create failed"), {"ok": True}]) as call:
        with pytest.raises(RuntimeError, match="create failed"):
            canvases.slack_canvas_report("title", [{"images": [str(image)]}])
        assert call.call_args_list[-1].args == ("files.delete", {"file": "F1"})
    with patch.object(canvases, "preflight_write"), patch.object(canvases, "api", return_value={"canvas_id": "F2"}), \
            patch.object(canvases, "file_permalink", side_effect=RuntimeError("lookup failed")):
        with pytest.raises(RuntimeError, match="canvas F2 was created"):
            canvases.slack_canvas_report("title", [{"markdown": "body"}], channel_id="C1")
