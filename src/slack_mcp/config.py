"""Every setting comes from an environment variable; read at use time so tests and wrappers can change them."""
import os

TRUE = {"1", "true", "yes", "on"}


def _flag(name, default):
    raw = os.environ.get(name, "").strip().lower()
    return default if not raw else raw in TRUE


def _csv(name):
    return frozenset(v.strip() for v in os.environ.get(name, "").replace(";", ",").split(",") if v.strip())


def _path(name, default):
    return os.path.expanduser(os.environ.get(name) or default)


class Settings:
    @property
    def token(self):
        return os.environ.get("SLACK_MCP_TOKEN", "").strip()

    @property
    def token_store(self):
        return os.environ.get("SLACK_MCP_TOKEN_STORE", "file").strip().lower()

    @property
    def keychain_service(self):
        return os.environ.get("SLACK_MCP_KEYCHAIN_SERVICE") or "slack-mcp"

    @property
    def credentials_file(self):
        return _path("SLACK_MCP_CREDENTIALS_FILE", "~/.config/slack-mcp/credentials.json")

    @property
    def lock_path(self):
        return _path("SLACK_MCP_LOCK_PATH", "~/.cache/slack-mcp/token.lock")

    @property
    def client_id(self):
        return os.environ.get("SLACK_MCP_CLIENT_ID", "").strip()

    @property
    def client_secret(self):
        return os.environ.get("SLACK_MCP_CLIENT_SECRET", "").strip()

    @property
    def write_channels(self):
        """None means unrestricted; a set (possibly with ids) limits every write that targets a channel."""
        return _csv("SLACK_MCP_WRITE_CHANNELS") or None

    @property
    def read_channels(self):
        return _csv("SLACK_MCP_READ_CHANNELS") or None

    @property
    def allow_dms(self):
        return _flag("SLACK_MCP_ALLOW_DMS", False)

    @property
    def allow_create(self):
        return _flag("SLACK_MCP_ALLOW_CREATE", False)

    @property
    def read_only(self):
        return _flag("SLACK_MCP_READ_ONLY", False)

    @property
    def no_trace(self):
        return _flag("SLACK_MCP_NO_TRACE", True)

    @property
    def toolsets(self):
        return _csv("SLACK_MCP_TOOLSETS") or None

    @property
    def hosted(self):
        return _flag("SLACK_MCP_HOSTED", False)

    @property
    def download_dir(self):
        return _path("SLACK_MCP_DOWNLOAD_DIR", "~/Downloads/slack-mcp")


settings = Settings()
