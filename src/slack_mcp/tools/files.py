"""files tools: upload and download, plus the upload helpers other modules share. Contract: TOOLS = {name: (fn, description, input_schema)}."""
import os
import urllib.request

from ..auth import get_token
from ..config import settings
from ..webapi import CH, TS, S, api, schema

TOOLSET = "files"


def _local_file(path):
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    return path


def _send_bytes(path):
    """Push the file to Slack's presigned upload URL and return the new file id; the upload still has to be completed."""
    up = api("files.getUploadURLExternal", {"filename": os.path.basename(path), "length": os.path.getsize(path)}, get=True)
    with open(path, "rb") as f:
        urllib.request.urlopen(urllib.request.Request(up["upload_url"], data=f.read(), method="POST"), timeout=300).read()
    return up["file_id"]


def upload_unshared(path, title=None):
    """Upload a local file without sharing it anywhere (for image blocks, canvases and lists); returns {file_id, permalink}."""
    path = _local_file(path)
    file_id = _send_bytes(path)
    api("files.completeUploadExternal", {"files": [{"id": file_id, "title": title or os.path.basename(path)}]})
    return {"file_id": file_id, "permalink": api("files.info", {"file": file_id}, get=True)["file"]["permalink"]}


def upload_to_channel(channel_id, path, title=None, initial_comment=None, thread_ts=None):
    path = _local_file(path)
    file_id = _send_bytes(path)
    payload = {"files": [{"id": file_id, "title": title or os.path.basename(path)}], "channel_id": channel_id,
               "initial_comment": initial_comment, "thread_ts": thread_ts}
    api("files.completeUploadExternal", payload)
    return {"file_id": file_id, "channel_id": channel_id}


def fetch_private(url, max_bytes=None):
    """Download a Slack-hosted file (url_private*) with the token; raises ValueError past max_bytes."""
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {get_token()}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read(max_bytes + 1) if max_bytes else r.read()
    if max_bytes and len(data) > max_bytes:
        raise ValueError(f"file is larger than {max_bytes} bytes")
    return data


def download_file(file_id, dest_dir=None):
    info = api("files.info", {"file": file_id}, get=True)["file"]
    url = info.get("url_private_download") or info.get("url_private")
    if not url:
        raise RuntimeError(f"file {file_id} has no downloadable content")
    dest_dir = os.path.expanduser(dest_dir or settings.download_dir)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, f"{file_id}_{os.path.basename(info.get('name') or file_id)}")
    with open(dest, "wb") as out:
        out.write(fetch_private(url))
    return {"path": dest, "name": info.get("name"), "mimetype": info.get("mimetype"), "size": os.path.getsize(dest)}


TOOLS = {
    "slack_upload_file": (upload_to_channel, "Upload a local file or image (absolute path) as the authenticated user, optionally in a thread with a comment.",
                          schema({"channel_id": CH, "path": S, "title": S, "initial_comment": S, "thread_ts": TS}, ["channel_id", "path"])),
    "slack_download_file": (download_file, "Download a Slack file (F...) to dest_dir (default: the SLACK_MCP_DOWNLOAD_DIR setting) and return the local path.",
                            schema({"file_id": S, "dest_dir": S}, ["file_id"])),
}
READ_ONLY = set()
DESTRUCTIVE = set()
