"""Every setting comes from an environment variable; read at use time so tests and wrappers can change them."""
import os

from .profiles import profile_path, validate_profile

TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off"}
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _flag(name, default):
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in TRUE:
        return True
    if raw in FALSE:
        return False
    raise ValueError(f"{name} must be a boolean (true/false, yes/no, on/off, or 1/0)")


def _csv(name):
    return frozenset(v.strip() for v in os.environ.get(name, "").replace(";", ",").split(",") if v.strip())


def _path(name, default):
    return os.path.expanduser(os.environ.get(name) or default)


class Settings:
    @property
    def profile(self):
        return validate_profile(os.environ.get("SLACK_MCP_PROFILE", "").strip())

    @property
    def token(self):
        return os.environ.get("SLACK_MCP_TOKEN", "").strip()

    @property
    def bot_token(self):
        return os.environ.get("SLACK_MCP_BOT_TOKEN", "").strip()

    @property
    def app_token(self):
        return os.environ.get("SLACK_MCP_APP_TOKEN", "").strip()

    @property
    def configuration_token(self):
        return os.environ.get("SLACK_MCP_CONFIGURATION_TOKEN", "").strip()

    @property
    def enterprise_token(self):
        return os.environ.get("SLACK_MCP_ENTERPRISE_TOKEN", "").strip()

    @property
    def session_token(self):
        return os.environ.get("SLACK_MCP_SESSION_TOKEN", "").strip()

    @property
    def session_cookie(self):
        return os.environ.get("SLACK_MCP_SESSION_COOKIE", "").strip()

    @property
    def enable_bot(self):
        return _flag("SLACK_MCP_ENABLE_BOT", False)

    @property
    def enable_enterprise(self):
        return _flag("SLACK_MCP_ENABLE_ENTERPRISE", False)

    @property
    def allow_enterprise_writes(self):
        return _flag("SLACK_MCP_ALLOW_ENTERPRISE_WRITES", False)

    @property
    def allow_public_links(self):
        return _flag("SLACK_MCP_ALLOW_PUBLIC_LINKS", False)

    @property
    def token_store(self):
        return os.environ.get("SLACK_MCP_TOKEN_STORE", "file").strip().lower()

    @property
    def keychain_service(self):
        service = os.environ.get("SLACK_MCP_KEYCHAIN_SERVICE") or "slack-mcp"
        return f"{service}.{self.profile}" if self.profile else service

    @property
    def credentials_file(self):
        return profile_path(_path("SLACK_MCP_CREDENTIALS_FILE", "~/.config/slack-mcp/credentials.json"), self.profile)

    @property
    def lock_path(self):
        return profile_path(_path("SLACK_MCP_LOCK_PATH", "~/.cache/slack-mcp/token.lock"), self.profile)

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
    def cache_ttl(self):
        """None means the per-method defaults; 0 disables the response cache; a positive value overrides both tiers."""
        raw = os.environ.get("SLACK_MCP_CACHE_TTL", "").strip()
        if not raw:
            return None
        try:
            value = int(raw)
        except ValueError:
            raise ValueError("SLACK_MCP_CACHE_TTL must be a whole number of seconds (0 disables the response cache)") from None
        if value < 0:
            raise ValueError("SLACK_MCP_CACHE_TTL must be a whole number of seconds (0 disables the response cache)")
        return value

    @property
    def transport(self):
        value = os.environ.get("SLACK_MCP_TRANSPORT", "").strip().lower() or "stdio"
        if value not in ("stdio", "http"):
            raise ValueError("SLACK_MCP_TRANSPORT must be stdio or http")
        return value

    @property
    def host(self):
        value = os.environ.get("SLACK_MCP_HOST", "").strip() or "127.0.0.1"
        if value not in LOOPBACK_HOSTS:
            raise ValueError("SLACK_MCP_HOST must be loopback (127.0.0.1, localhost or ::1); the HTTP transport has no authentication")
        return value

    @property
    def port(self):
        raw = os.environ.get("SLACK_MCP_PORT", "").strip()
        if not raw:
            return 8765
        try:
            value = int(raw)
        except ValueError:
            raise ValueError("SLACK_MCP_PORT must be a port number 1-65535") from None
        if not 1 <= value <= 65535:
            raise ValueError("SLACK_MCP_PORT must be a port number 1-65535")
        return value

    @property
    def download_dir(self):
        return _path("SLACK_MCP_DOWNLOAD_DIR", "~/Downloads/slack-mcp")


settings = Settings()
