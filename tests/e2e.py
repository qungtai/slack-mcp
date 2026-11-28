"""Run every tests/e2e_*.py live against one test channel and summarise.

Needs SLACK_MCP_E2E_CHANNEL (the channel id) and the same id in SLACK_MCP_WRITE_CHANNELS, so the guard keeps every write inside it.
Usage: python tests/e2e.py [module ...]
"""
import glob
import os
import subprocess
import sys

from slack_mcp.config import settings

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT_S = 1800


def refuse_unless_safe():
    channel = os.environ.get("SLACK_MCP_E2E_CHANNEL", "").strip()
    if not channel:
        sys.exit("refusing to run: set SLACK_MCP_E2E_CHANNEL to the id of a channel you can spam")
    if channel not in (settings.write_channels or ()):
        sys.exit(f"refusing to run: SLACK_MCP_WRITE_CHANNELS must list {channel} so the guard keeps writes inside it")


def main():
    refuse_unless_safe()
    available = sorted(os.path.basename(p)[len("e2e_"):-len(".py")] for p in glob.glob(os.path.join(HERE, "e2e_*.py")))
    totals, failed = {"PASS": 0, "FAIL": 0, "SKIP": 0}, []
    for mod in sys.argv[1:] or available:
        path = os.path.join(HERE, f"e2e_{mod}.py")
        if not os.path.exists(path):
            print(f"== {mod}: no e2e_{mod}.py")
            failed.append(mod)
            continue
        print(f"== {mod}", flush=True)
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", "-I", path, "--transient"], capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            failed.append(mod)
            print(f"  timed out after {TIMEOUT_S}s")
            continue
        for line in r.stdout.splitlines():
            print(f"  {line}")
            word = line.split(" ", 1)[0]
            if word in totals:
                totals[word] += 1
        if r.returncode:
            failed.append(mod)
            print(f"  exit {r.returncode}" + (f": {r.stderr.strip().splitlines()[-1]}" if r.stderr.strip() else ""))
    print(f"total pass={totals['PASS']} fail={totals['FAIL']} skip={totals['SKIP']}" + (f" failed modules: {failed}" if failed else ""))
    sys.exit(1 if failed or totals["FAIL"] else 0)


if __name__ == "__main__":
    main()
