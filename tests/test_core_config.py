import pytest

from slack_mcp.config import settings


def test_defaults():
    assert settings.write_channels is None and settings.read_channels is None and settings.toolsets is None
    assert settings.read_only is False and settings.allow_dms is False and settings.hosted is False
    assert settings.no_trace is True
    assert settings.token_store == "file" and settings.keychain_service == "slack-mcp"
    assert settings.credentials_file.endswith("credentials.json") and "~" not in settings.credentials_file


def test_lists_ignore_blanks_and_accept_semicolons(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", " C1, ,C2;C3 ")
    monkeypatch.setenv("SLACK_MCP_TOOLSETS", "messages,files")
    assert settings.write_channels == {"C1", "C2", "C3"}
    assert settings.toolsets == {"messages", "files"}


def test_blank_list_means_unrestricted(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_WRITE_CHANNELS", " , ")
    assert settings.write_channels is None


@pytest.mark.parametrize("raw,expected", [("true", True), ("1", True), ("YES", True), ("on", True), ("false", False), ("0", False)])
def test_flags(monkeypatch, raw, expected):
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", raw)
    assert settings.read_only is expected


def test_no_trace_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_NO_TRACE", "false")
    assert settings.no_trace is False


def test_paths_expand_the_home_directory(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_LOCK_PATH", "~/x/lock")
    assert settings.lock_path.endswith("/x/lock") or settings.lock_path.endswith("\\x\\lock")
    assert "~" not in settings.lock_path


def test_download_dir_default_and_override(monkeypatch):
    assert settings.download_dir.replace("\\", "/").endswith("/Downloads/slack-mcp")
    monkeypatch.setenv("SLACK_MCP_DOWNLOAD_DIR", "~/elsewhere")
    assert settings.download_dir.replace("\\", "/").endswith("/elsewhere") and "~" not in settings.download_dir


def test_allow_create_defaults_off(monkeypatch):
    assert settings.allow_create is False
    monkeypatch.setenv("SLACK_MCP_ALLOW_CREATE", "true")
    assert settings.allow_create is True


def test_invalid_flag(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_READ_ONLY", "nope")
    with pytest.raises(ValueError, match="SLACK_MCP_READ_ONLY"):
        _ = settings.read_only
