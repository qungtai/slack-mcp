"""The README install block must match scripts/install_links.py, and each install link must decode to the server config."""
import base64
import importlib.util
import json
import re
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("install_links", ROOT / "scripts" / "install_links.py")
install_links = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_links)

SERVER = install_links.SERVER


def readme_block():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return text[text.index(install_links.START):text.index(install_links.END)]


class ReadmeTest(unittest.TestCase):
    def test_install_block_is_current(self):
        self.assertEqual(install_links.main(["--check"]), 0, "run python scripts/install_links.py")

    def test_check_flags_a_stale_block(self):
        stale = (ROOT / "README.md").read_text(encoding="utf-8").replace("claude mcp add", "claude mcp adds", 1)
        self.assertNotEqual(install_links.rewrite(stale), stale)

    def test_main_check_fails_then_the_rewrite_fixes_it(self):
        with tempfile.TemporaryDirectory() as d:
            readme = Path(d) / "README.md"
            readme.write_text((ROOT / "README.md").read_text(encoding="utf-8").replace("claude mcp add", "claude mcp adds", 1), encoding="utf-8")
            with mock.patch.object(install_links, "README", readme):
                self.assertEqual(install_links.main(["--check"]), 1)
                self.assertEqual(install_links.main([]), 0)
                self.assertEqual(install_links.main(["--check"]), 0)
            self.assertEqual(readme.read_text(encoding="utf-8"), (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_rewrite_is_idempotent(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(install_links.rewrite(install_links.rewrite(text)), text)

    def test_missing_markers_are_an_error(self):
        with self.assertRaises(SystemExit):
            install_links.rewrite("no markers here")

    def test_registry_ownership_marker(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"<!-- mcp-name: (\S+) -->", text), ["io.github.qungtai/slack-mcp"])
        self.assertEqual(json.loads((ROOT / "server.json").read_text(encoding="utf-8"))["name"], "io.github.qungtai/slack-mcp")


    def test_package_name_matches_the_packaging_files(self):
        pypi = [p for p in json.loads((ROOT / "server.json").read_text(encoding="utf-8"))["packages"] if p["registryType"] == "pypi"]
        self.assertEqual([p["identifier"] for p in pypi], [install_links.PACKAGE])
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, rf'(?m)^name = "{install_links.PACKAGE}"$')
        self.assertRegex(pyproject, rf'(?m)^{install_links.PACKAGE} = "slack_mcp\.cli:main"$')


class LinkTest(unittest.TestCase):
    def test_cursor_link_decodes_to_the_server_config(self):
        link = urllib.parse.urlparse(install_links.cursor_link())
        query = urllib.parse.parse_qs(link.query)
        self.assertEqual((link.scheme, link.netloc, link.path), ("https", "cursor.com", "/install-mcp"))
        self.assertEqual(query["name"], [install_links.NAME])
        self.assertEqual(json.loads(base64.b64decode(query["config"][0])), SERVER)

    def test_cursor_config_survives_special_characters(self):
        server = {"command": "uvx", "args": ["a?b/c+d"], "env": {"K": "~~~???>>>"}}
        query = urllib.parse.parse_qs(urllib.parse.urlparse(install_links.cursor_link(server)).query)
        self.assertEqual(json.loads(base64.b64decode(query["config"][0])), server)

    def test_vscode_link_decodes_to_the_server_config(self):
        link = urllib.parse.urlparse(install_links.vscode_link())
        self.assertEqual((link.scheme, link.netloc, link.path), ("https", "vscode.dev", "/redirect"))
        target = urllib.parse.parse_qs(link.query)["url"][0]
        prefix = "vscode:mcp/install?"
        self.assertTrue(target.startswith(prefix), target)
        self.assertEqual(json.loads(urllib.parse.unquote(target[len(prefix):])), {"name": install_links.NAME, **SERVER})

    def test_links_in_readme_are_the_generated_ones(self):
        block = readme_block()
        self.assertIn(f"]({install_links.cursor_link()})", block)
        self.assertIn(f"]({install_links.vscode_link()})", block)

    def test_badge_images_are_the_documented_ones(self):
        self.assertTrue(install_links.CURSOR_BUTTON.startswith("https://cursor.com/deeplink/mcp-install-"))
        self.assertIn(install_links.CURSOR_BUTTON, readme_block())


class SnippetTest(unittest.TestCase):
    def fences(self, lang):
        return re.findall(rf"```{lang}\n(.*?)\n```", readme_block(), re.S)

    def test_json_snippets_hold_the_server_config(self):
        docs = [json.loads(s) for s in self.fences("json")]
        self.assertEqual(len(docs), 3)  # Gemini CLI, Cursor, VS Code
        for doc in docs:
            (key, servers), = doc.items()
            self.assertIn(key, ("mcpServers", "servers"))
            entry = servers[install_links.NAME]
            self.assertEqual({k: v for k, v in entry.items() if k != "type"}, SERVER)

    @unittest.skipIf(sys.version_info < (3, 11), "tomllib needs Python 3.11")
    def test_codex_toml_holds_the_server_config(self):
        import tomllib
        (toml,) = self.fences("toml")
        self.assertEqual(tomllib.loads(toml), {"mcp_servers": {install_links.NAME: SERVER}})

    def test_code_add_mcp_json(self):
        payload = re.search(r"code --add-mcp '(.*)'", "\n".join(self.fences("sh"))).group(1)
        self.assertEqual(json.loads(payload), {"name": install_links.NAME, **SERVER})
        (ps,) = self.fences("powershell")
        self.assertEqual(json.loads(re.search(r'code --add-mcp "(.*)"', ps).group(1).replace('\\"', '"')), {"name": install_links.NAME, **SERVER})

    def test_cli_commands_carry_the_channel_placeholder(self):
        text = readme_block()
        env = f"SLACK_MCP_WRITE_CHANNELS={install_links.CHANNEL_PLACEHOLDER}"
        for command in ("claude mcp add slack -e", "codex mcp add slack --env", "gemini mcp add -s user -e"):
            self.assertRegex(text, re.escape(command) + r" " + re.escape(env))
        self.assertIn(f"-- uvx {install_links.PACKAGE}", text)


if __name__ == "__main__":
    unittest.main()
