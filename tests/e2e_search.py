"""Live checks for tools/search.py. Searches are reads; the only write is one marker message in the E2E channel (deleted at the end, --transient or not)
so channel-scoped search has something to find.

Needs SLACK_MCP_E2E_CHANNEL, also listed in SLACK_MCP_WRITE_CHANNELS. Usage: python tests/e2e_search.py [--transient]
Prints PASS name / FAIL name: reason / SKIP name: reason, exits 1 on any FAIL."""
import os
import sys
import time
import uuid

from slack_mcp.config import settings
from slack_mcp.tools import search
from slack_mcp.webapi import api

CHANNEL = os.environ.get("SLACK_MCP_E2E_CHANNEL", "").strip()
INDEX_WAIT_S = 90
BROAD = "after:2020-01-01"  # matches every message and file, so the checks below do not depend on any particular word
failed = []


class Skip(Exception):
    pass


def check(name, fn):
    try:
        fn()
    except Skip as e:
        print(f"SKIP {name}: {e}")
    except RuntimeError as e:
        if "missing_scope" in str(e):
            print(f"SKIP {name}: {e}")
        else:
            failed.append(name)
            print(f"FAIL {name}: {e}")
    except Exception as e:  # noqa: BLE001 - report any failure as a FAIL line
        failed.append(name)
        print(f"FAIL {name}: {type(e).__name__}: {e}")
    else:
        print(f"PASS {name}")


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


def channel_info(channel_id):
    return api("conversations.info", {"channel": channel_id}, get=True)["channel"]


def is_public(info):
    return not (info.get("is_private") or info.get("is_im") or info.get("is_mpim") or info.get("is_group"))


def wait_for(find):
    """Poll until the search index has the marker message."""
    deadline = time.time() + INDEX_WAIT_S
    while True:
        hit = find()
        if hit or time.time() > deadline:
            return hit
        time.sleep(5)


def main():
    if not CHANNEL or CHANNEL not in (settings.write_channels or ()):
        sys.exit("refusing to run: set SLACK_MCP_E2E_CHANNEL and list it in SLACK_MCP_WRITE_CHANNELS")
    info = channel_info(CHANNEL)
    me = api("auth.test", get=True)["user_id"]
    marker = f"slackmcpe2e{uuid.uuid4().hex[:10]}"
    posted = api("chat.postMessage", {"channel": CHANNEL, "text": f"search e2e marker {marker} (deleted at the end of the run)"})["ts"]
    try:
        def public_hits_are_public():
            out = search.slack_search_public(filters=BROAD, limit=20, response_format="concise")
            if not out["messages"]:
                raise Skip("no public messages matched")
            for cid in {m["channel_id"] for m in out["messages"]}:
                expect(is_public(channel_info(cid)), f"{cid} is not a public channel")
            print(f"     {len(out['messages'])} hits in {len({m['channel_id'] for m in out['messages']})} public channels")

        def public_search_never_reaches_the_private_test_channel():
            if is_public(info):
                raise Skip("the E2E channel is public")
            out = search.slack_search_public(filters=f"in:<#{CHANNEL}>", limit=20)
            expect(not out["messages"], f"{len(out['messages'])} hits from a private channel")

        def public_files_are_shared_in_public_channels():
            out = search.slack_search_public(filters=BROAD, content_types="files", limit=5)
            if not out["files"]:
                raise Skip("no public files matched")
            for f in out["files"]:
                shared = api("files.info", {"file": f["file_id"]}, get=True)["file"]
                expect(shared.get("channels") and not shared.get("groups") and not shared.get("ims"), f"{f['file_id']} is not a public-channel file")

        def private_search_finds_the_marker():
            def find():
                out = search.slack_search_public_and_private(keywords=[marker], filters=f"in:<#{CHANNEL}>", channel_types="public_channel,private_channel",
                                                             sort="timestamp")
                return next((m for m in out["messages"] if marker in m["text"]), None)

            hit = wait_for(find)
            if not hit:
                raise Skip(f"marker not indexed within {INDEX_WAIT_S}s")
            expect(hit["channel_id"] == CHANNEL and hit["ts"] == posted and hit["user_id"] == me and hit["permalink"], hit)
            expect(hit["time"].endswith("UTC"), hit)

        def filter_only_search_stays_in_the_channel():
            out = search.slack_search_public_and_private(filters=f"in:<#{CHANNEL}>", channel_types="public_channel,private_channel", limit=5)
            if not out["messages"]:
                raise Skip("nothing indexed in the E2E channel yet")
            expect({m["channel_id"] for m in out["messages"]} == {CHANNEL}, {m["channel_id"] for m in out["messages"]})

        def sort_by_timestamp_is_newest_first():
            out = search.slack_search_public_and_private(filters=f"in:<#{CHANNEL}>", channel_types="public_channel,private_channel", sort="timestamp", limit=10)
            stamps = [float(m["ts"]) for m in out["messages"]]
            if len(stamps) < 2:
                raise Skip("fewer than two messages indexed")
            expect(stamps == sorted(stamps, reverse=True), stamps)

        def cursor_pages_do_not_overlap():
            first = search.slack_search_public(filters=BROAD, limit=3, response_format="concise")
            if not first.get("next_cursor"):
                raise Skip("only one page of results")
            second = search.slack_search_public(filters=BROAD, limit=3, cursor=first["next_cursor"], response_format="concise")
            expect(len(first["messages"]) <= 3 and second["messages"], (len(first["messages"]), len(second["messages"])))
            expect(not {m["ts"] for m in first["messages"]} & {m["ts"] for m in second["messages"]}, "pages overlap")

        def only_my_channels_filters_to_membership():
            mine = {c["id"] for c in api("users.conversations", {"types": "public_channel", "limit": 1000}, get=True)["channels"]}
            out = search.slack_search_public(filters=BROAD, only_my_channels=True, limit=20, response_format="concise")
            if not out["messages"]:
                raise Skip("no hits in the user's own public channels")
            expect({m["channel_id"] for m in out["messages"]} <= mine, "a hit outside the user's channels")

        def context_and_concise_shapes():
            out = search.slack_search_public(filters=BROAD, limit=5)
            if not out["messages"]:
                raise Skip("no public messages matched")
            concise = search.slack_search_public(filters=BROAD, limit=5, response_format="concise")["messages"]
            expect(all("context" not in m and "replies" not in m for m in concise), "concise carries detail")

        def channel_search_finds_the_test_channel():
            out = search.slack_search_channels(keywords=[info["name"]], channel_types="public_channel,private_channel")
            expect(CHANNEL in {c["id"] for c in out["channels"]}, f"{CHANNEL} not in {[c['id'] for c in out['channels']]}")

        def channel_search_public_default_excludes_private():
            if is_public(info):
                raise Skip("the E2E channel is public")
            out = search.slack_search_channels(keywords=[info["name"]])
            expect(CHANNEL not in {c["id"] for c in out["channels"]}, "private channel found by a public search")

        def user_search_finds_me():
            name = api("users.info", {"user": me}, get=True)["user"].get("real_name") or ""
            first = name.split()[0] if name else None
            if not first:
                raise Skip("the user has no real name")
            out = search.slack_search_users(keywords=[first])
            expect(me in {u["id"] for u in out["users"]}, [u["id"] for u in out["users"]])

        def emoji_search_matches_a_real_name():
            names = list(api("emoji.list", get=True)["emoji"])
            if not names:
                raise Skip("no custom emoji")
            out = search.slack_search_emojis(f"{names[0].upper()}, no-such-emoji-zz")
            expect(names[0] in {e["name"] for e in out["emoji"]}, out)
            expect(all("url" in e or "alias_for" in e for e in out["emoji"]), out)

        def classic_search_still_works():
            out = search.slack_search_messages(f"in:#{info['name']}", sort="timestamp", count=3)
            expect("messages" in out and "total" in out["messages"], out)

        def input_errors_are_readable():
            for call, text in ((lambda: search.slack_search_public(), "keywords, filters or natural_language_query"),
                               (lambda: search.slack_search_public(keywords=["a"], limit=99), "limit"),
                               (lambda: search.slack_search_emojis(""), "query")):
                try:
                    call()
                except ValueError as e:
                    expect(text in str(e), e)
                else:
                    raise AssertionError(f"accepted bad input ({text})")

        for name, fn in [("public.hits are public", public_hits_are_public),
                         ("public.never reaches the private test channel", public_search_never_reaches_the_private_test_channel),
                         ("public.files are in public channels", public_files_are_shared_in_public_channels),
                         ("public_and_private.finds the marker", private_search_finds_the_marker),
                         ("public_and_private.filter only", filter_only_search_stays_in_the_channel),
                         ("sort.timestamp newest first", sort_by_timestamp_is_newest_first),
                         ("cursor.pages do not overlap", cursor_pages_do_not_overlap),
                         ("only_my_channels", only_my_channels_filters_to_membership),
                         ("response_format", context_and_concise_shapes),
                         ("channels.finds the test channel", channel_search_finds_the_test_channel),
                         ("channels.public default excludes private", channel_search_public_default_excludes_private),
                         ("users.finds me", user_search_finds_me),
                         ("emojis", emoji_search_matches_a_real_name),
                         ("slack_search_messages", classic_search_still_works),
                         ("input errors", input_errors_are_readable)]:
            check(name, fn)
    finally:
        api("chat.delete", {"channel": CHANNEL, "ts": posted})
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
