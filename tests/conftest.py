import os

import pytest


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Tests never see the developer's real token, store or guard settings."""
    for name in [n for n in os.environ if n.startswith("SLACK_MCP_")]:
        monkeypatch.delenv(name)
