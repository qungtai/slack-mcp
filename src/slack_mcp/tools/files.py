"""files tools: upload and download, plus the upload helpers other modules share. Contract: TOOLS = {name: (fn, description, input_schema)}."""
import os
import urllib.parse
import urllib.request

from ..auth import get_token
from ..config import settings
from ..guard import preflight_write
from ..webapi import CH, TS, S, action_enum, api, schema

TOOLSET = "files"
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _local_file(path):
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    return path


def _send_bytes(path, alt_text=None, snippet_type=None):
    """Push the file to Slack's presigned upload URL and return the new file id; the upload still has to be completed."""
    if os.path.getsize(path) > MAX_UPLOAD_BYTES:
        raise ValueError(f"file is larger than {MAX_UPLOAD_BYTES} bytes")
    if alt_text is not None and (not isinstance(alt_text, str) or len(alt_text) > 1000):
        raise ValueError("alt_text must be a string of at most 1000 characters")
    payload = {"filename": os.path.basename(path), "length": os.path.getsize(path)}
    if alt_text is not None:
        payload["alt_txt"] = alt_text
    if snippet_type is not None:
        payload["snippet_type"] = snippet_type
    up = api("files.getUploadURLExternal", payload, encoding="form")
    with open(path, "rb") as f:
        urllib.request.urlopen(urllib.request.Request(up["upload_url"], data=f.read(), method="POST"), timeout=300).read()
    return up["file_id"]


def upload_unshared(path, title=None):
    """Upload a local file without sharing it anywhere (for image blocks, canvases and lists); returns {file_id, permalink}."""
    path = _local_file(path)
    file_id = _send_bytes(path)
    api("files.completeUploadExternal", {"files": [{"id": file_id, "title": title or os.path.basename(path)}]})
    try:
        permalink = api("files.info", {"file": file_id}, get=True)["file"]["permalink"]
    except Exception as error:
        try:
            api("files.delete", {"file": file_id})
        except Exception as cleanup_error:
            error.cleanup_error = cleanup_error
        raise
    return {"file_id": file_id, "permalink": permalink}


def upload_to_channel(channel_id, path, title=None, initial_comment=None, thread_ts=None, alt_text=None, snippet_type=None):
    path = _local_file(path)
    preflight_write(channel_id, "files.completeUploadExternal")
    file_id = _send_bytes(path, alt_text, snippet_type)
    payload = {"files": [{"id": file_id, "title": title or os.path.basename(path)}], "channel_id": channel_id,
               "initial_comment": initial_comment, "thread_ts": thread_ts}
    api("files.completeUploadExternal", payload)
    return {"file_id": file_id, "channel_id": channel_id}


def upload_files(channel_id, paths, initial_comment=None, thread_ts=None):
    if not isinstance(paths, list) or not paths or any(not isinstance(path, str) or not path for path in paths):
        raise ValueError("paths must be a non-empty array of file paths")
    local_paths = [_local_file(path) for path in paths]
    for path in local_paths:
        if os.path.getsize(path) > MAX_UPLOAD_BYTES:
            raise ValueError(f"file is larger than {MAX_UPLOAD_BYTES} bytes: {path}")
    preflight_write(channel_id, "files.completeUploadExternal")
    files = []
    try:
        for path in local_paths:
            files.append({"id": _send_bytes(path), "title": os.path.basename(path)})
    except Exception as error:
        raise RuntimeError(f"batch upload failed before completion; uploaded file IDs: {[f['id'] for f in files]}: {error}") from error
    try:
        api("files.completeUploadExternal", {"files": files, "channel_id": channel_id,
                                              "initial_comment": initial_comment, "thread_ts": thread_ts})
    except Exception as error:
        raise RuntimeError(f"batch completion failed; uploaded file IDs: {[f['id'] for f in files]}; completion may have succeeded: {error}") from error
    return {"channel_id": channel_id, "files": files}


def fetch_private(url, max_bytes=None):
    """Download a Slack-hosted file (url_private*) with the token; raises ValueError past max_bytes."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in {"files.slack.com", "files-pri.slack.com"}:
        raise ValueError("private file URL must be on an approved Slack host")
    max_bytes = MAX_DOWNLOAD_BYTES if max_bytes is None else min(max_bytes, MAX_DOWNLOAD_BYTES)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {get_token()}"})
    data = bytearray()
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=300) as r:
        while True:
            chunk = r.read(min(64 * 1024, max_bytes + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > max_bytes:
                raise ValueError(f"file is larger than {max_bytes} bytes")
    return bytes(data)


def download_file(file_id, dest_dir=None):
    info = api("files.info", {"file": file_id}, get=True)["file"]
    url = info.get("url_private_download") or info.get("url_private")
    if not url:
        raise RuntimeError(f"file {file_id} has no downloadable content")
    dest_dir = os.path.expanduser(dest_dir or settings.download_dir)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, f"{file_id}_{os.path.basename(info.get('name') or file_id)}")
    data = fetch_private(url)
    with open(dest, "wb") as out:
        out.write(data)
    return {"path": dest, "name": info.get("name"), "mimetype": info.get("mimetype"), "size": os.path.getsize(dest)}


def public_file_link(action, file_id):
    if action not in ("share", "revoke"):
        raise ValueError("action must be share or revoke")
    if not isinstance(file_id, str) or not file_id.strip():
        raise ValueError("file_id is required")
    method = "files.sharedPublicURL" if action == "share" else "files.revokePublicURL"
    result = api(method, {"file": file_id}, encoding="form")
    return {"file": result.get("file", {}), "action": action}


def remote_files(action, file_id=None, external_id=None, channels=None, channel=None, cursor=None, limit=100):
    if action not in ("info", "list", "share"):
        raise ValueError("action must be info, list or share")
    if action == "list":
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer 1-1000")
        result = api("files.remote.list", {"channel": channel, "cursor": cursor, "limit": limit}, encoding="form")
        return {"files": result.get("files", []), "next_cursor": result.get("response_metadata", {}).get("next_cursor", "")}
    if not file_id and not external_id:
        raise ValueError("file_id or external_id is required")
    payload = {"file": file_id, "external_id": external_id}
    if action == "share":
        if not isinstance(channels, list) or not channels or any(not isinstance(c, str) or not c.strip() or "," in c for c in channels):
            raise ValueError("channels must contain channel IDs")
        for channel_id in channels:
            preflight_write(channel_id, "files.remote.share")
        payload["channels"] = ",".join(channels)
    return {k: v for k, v in api(f"files.remote.{action}", payload, encoding="form").items() if k != "ok"}


TOOLS = {
    "slack_upload_files": (upload_files, "Upload a batch of local files to one channel in one completion request. Each file is limited to 50 MiB.",
                           schema({"channel_id": CH, "paths": {"type": "array", "items": S}, "initial_comment": S, "thread_ts": TS},
                                  ["channel_id", "paths"])),
    "slack_public_file_link": (public_file_link, "Create or revoke a public file URL. Creating one exposes the file publicly; this is different from a Slack permalink.",
                               schema({"action": action_enum("share", "revoke"), "file_id": S}, ["action", "file_id"])),
    "slack_remote_files": (remote_files, "Read or share already registered remote files. Requires optional remote_files:read or remote_files:share scopes. External URLs are not downloaded.",
                           schema({"action": action_enum("info", "list", "share"), "file_id": S, "external_id": S, "channels": {"type": "array", "items": S},
                                   "channel": CH, "cursor": S, "limit": {"type": "integer"}}, ["action"])),
    "slack_upload_file": (upload_to_channel, "Upload a local file or image (absolute path) as the authenticated user, optionally in a thread with a comment.",
                          schema({"channel_id": CH, "path": S, "title": S, "initial_comment": S, "thread_ts": TS, "alt_text": S, "snippet_type": S}, ["channel_id", "path"])),
    "slack_download_file": (download_file, "Download a Slack file (F...) to dest_dir (default: the SLACK_MCP_DOWNLOAD_DIR setting) and return the local path.",
                            schema({"file_id": S, "dest_dir": S}, ["file_id"])),
}
READ_ONLY = set()
DESTRUCTIVE = {"slack_public_file_link", "slack_remote_files"}
