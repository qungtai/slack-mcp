import pytest

from slack_mcp.tools.admin import slack_api_call


def test_personal_raw_refuses_oversight():
    with pytest.raises(PermissionError):
        slack_api_call("oversight.chat.info", {"channel": "C1", "ts": "1"})


@pytest.mark.parametrize("method", ["search.messages", "search.all", "assistant.search.context"])
def test_raw_search_refused_before_api(monkeypatch, method):
    from unittest.mock import patch
    monkeypatch.setenv("SLACK_MCP_READ_CHANNELS", "C_ALLOWED")
    with patch("slack_mcp.tools.admin.api") as api, pytest.raises(PermissionError, match="dedicated search"):
        slack_api_call(method, {"query": "test"})
    api.assert_not_called()
