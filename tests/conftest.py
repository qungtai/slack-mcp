import os

import pytest


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Tests never see the developer's real token, store or guard settings."""
    for name in [n for n in os.environ if n.startswith("SLACK_MCP_")]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    """The response cache writes to a throwaway directory, never the developer's real one."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
