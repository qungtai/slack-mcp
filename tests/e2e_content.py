"""Live E2E for content.py: the files tool and Slackbot skills. The test file goes to the E2E channel and is deleted again.

Usage: python3 -I tests/e2e_content.py [--transient]   (nothing here is a showcase, so --transient changes nothing)
Prints PASS name / FAIL name: reason / SKIP name: reason, exits 1 on any FAIL.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live_ws as live  # noqa: E402
from live_ws import CHANNEL, ME, Skip, check, expect, made  # noqa: E402

from slack_mcp.tools import content, files  # noqa: E402

TAG = "slack-mcp e2e"


def upload(name):
    with tempfile.TemporaryDirectory(prefix="e2e-files-") as tmp:
        path = os.path.join(tmp, name)
        with open(path, "w") as f:
            f.write(f"{TAG} file\n")
        return made("file", files.upload_to_channel(CHANNEL, path, initial_comment=f"{TAG}: slack_files test upload (deleted right after)")["file_id"])


def slack_files():
    fid = upload("slack-mcp-e2e.txt")
    info = content.slack_files("info", file=fid)["file"]
    past = content.slack_files("list", channel=CHANNEL, ts_to="1000000000")["files"]
    shape = content.slack_files("list", channel=CHANNEL, user=ME, types="all", count=3)["files"]
    now, indexed = int(time.time()), False
    for _ in range(20):  # files.list lags behind uploads by up to ~20s, sometimes more
        listed = content.slack_files("list", channel=CHANNEL, user=ME, ts_from=str(now - 600), ts_to=str(now + 60), count=20)["files"]
        if any(f["id"] == fid for f in listed):
            indexed = True
            break
        time.sleep(2)
    if not indexed:
        print(f"     note: {fid} not in files.list after 40s (index lag); info and filters verified")
    content.slack_files("delete", file=fid)
    try:
        content.slack_files("info", file=fid)
    except RuntimeError:
        gone = True
    else:
        gone = False
    return expect(info["id"] == fid and info["name"] == "slack-mcp-e2e.txt" and past == [] and isinstance(shape, list) and gone, (info, past, gone))


def skills():
    try:
        content.slack_skills("list", limit=1)
    except RuntimeError as e:
        if "restricted_action" in str(e):
            raise Skip(f"workspace policy blocks Slackbot skills for this account ({e})") from e
        raise
    for flt in ("library", "owned", "catalog"):
        out = content.slack_skills("list", filter=flt, limit=5)
        if "skills" not in out:
            return f"{flt} listing has no skills key: {out}"
    created = content.slack_skills("create", display_name=TAG, instructions="# Test skill\nReply with OK.",
                                   description="slack-mcp e2e test skill", category="other")
    sid = (created.get("skill") or {}).get("id") or created.get("skill_id")
    if not sid:
        return f"create returned no skill id: {created}"
    try:
        info = content.slack_skills("info", skill_id=sid)
        content.slack_skills("update", skill_id=sid, description="slack-mcp e2e updated")
        content.slack_skills("library_add", skill_id=sid)
        content.slack_skills("library_remove", skill_id=sid)
        owned = content.slack_skills("list", filter="owned")["skills"]
    finally:
        content.slack_skills("delete", skill_id=sid)
    return expect(info and any(s.get("id") == sid for s in owned), "created skill not in the owned list")


def main():
    check("files", slack_files)
    check("skills", skills)
    live.finish()


if __name__ == "__main__":
    main()
