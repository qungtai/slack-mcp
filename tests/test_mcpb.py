"""Offline tests for the Claude Desktop bundle: mcpb/manifest.json, mcpb/icon.png and scripts/build_mcpb.py. The MCPB CLI (Node) is not needed."""
import hashlib
import importlib.util
import json
import re
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_mcpb", ROOT / "scripts" / "build_mcpb.py")
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)

MANIFEST = json.loads((ROOT / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
ENV = MANIFEST["server"]["mcp_config"]["env"]
SECRET_VARS = {"SLACK_MCP_TOKEN", "SLACK_MCP_CLIENT_SECRET"}
REFERENCE = re.compile(r"\$\{user_config\.(\w+)\}")


def user_config_key(env_value):
    found = REFERENCE.fullmatch(env_value)
    return found.group(1) if found else None


def resolve_like_the_reference_host(manifest, user_values, dirname="/ext"):
    """mcp_config after getMcpConfigForManifest: manifest defaults overlaid with user values; a key with neither is left as literal text."""
    merged = {k: f["default"] for k, f in manifest.get("user_config", {}).items() if "default" in f}
    merged.update(user_values)
    variables = {"__dirname": dirname, **{f"user_config.{k}": ("true" if v is True else "false" if v is False else str(v)) for k, v in merged.items()}}

    def replace(text):
        for key, value in variables.items():
            text = text.replace("${" + key + "}", value)
        return text

    config = manifest["server"]["mcp_config"]
    return {"command": config["command"], "args": [replace(a) for a in config["args"]], "env": {k: replace(v) for k, v in config.get("env", {}).items()}}


def built_archive(tmp, **kw):
    target = Path(tmp) / "bundle.mcpb"
    build.write_archive(target, build.build_manifest(build.project_version()), build.bundle_files(**kw))
    return target


class ManifestTest(unittest.TestCase):
    def test_version_comes_from_pyproject(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        declared = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M).group(1)
        self.assertEqual(build.project_version(), declared)
        self.assertEqual(build.build_manifest(declared)["version"], declared)
        self.assertEqual({k: v for k, v in build.build_manifest("9.9.9").items() if k != "version"},
                         {k: v for k, v in MANIFEST.items() if k != "version"})

    def test_runs_as_a_frozen_uv_project(self):
        server = MANIFEST["server"]
        self.assertEqual((MANIFEST["manifest_version"], server["type"], server["mcp_config"]["command"]), ("0.4", "uv", "uv"))
        args = server["mcp_config"]["args"]
        self.assertIn("${__dirname}", args)
        self.assertIn("--frozen", args)
        self.assertNotIn("--extra", args)
        self.assertIn("uv.lock", build.ROOT_FILES)
        self.assertEqual(args[-2:], ["-m", "slack_mcp"])
        self.assertTrue((ROOT / server["entry_point"]).is_file())

    def test_every_user_config_key_is_wired_to_a_variable_config_reads(self):
        config_py = (ROOT / "src" / "slack_mcp" / "config.py").read_text(encoding="utf-8")
        read_by_config = set(re.findall(r'"(SLACK_MCP_[A-Z_]+)"', config_py))
        keys = set(MANIFEST["user_config"])
        self.assertEqual({user_config_key(v) for v in ENV.values()}, keys)
        self.assertEqual(len(ENV), len(keys))
        for var, value in ENV.items():
            self.assertIn(var, read_by_config, f"{var} is not read by config.py")
            self.assertIn(user_config_key(value), keys)

    def test_every_variable_used_in_mcp_config_has_a_default_or_is_required(self):
        """The reference host (mcpb src/shared/config.ts) leaves ${user_config.KEY} as literal text when KEY has no default and the user set nothing."""
        used = set(REFERENCE.findall(json.dumps(MANIFEST["server"]["mcp_config"])))
        self.assertEqual(used, set(MANIFEST["user_config"]))
        for key in used:
            field = MANIFEST["user_config"][key]
            self.assertTrue("default" in field or field.get("required"), f"{key} would reach the server as the literal text ${{user_config.{key}}}")
            if "default" in field and field["type"] in ("string", "directory"):
                self.assertEqual(field["default"], "", f"{key}: an unset optional text field must default to the empty string")

    def test_reference_substitution_with_no_user_values_leaves_no_placeholder(self):
        env = resolve_like_the_reference_host(MANIFEST, {})["env"]
        self.assertEqual(env, {"SLACK_MCP_TOKEN": "", "SLACK_MCP_WRITE_CHANNELS": "", "SLACK_MCP_READ_CHANNELS": "", "SLACK_MCP_READ_ONLY": "false",
                               "SLACK_MCP_ALLOW_DMS": "false", "SLACK_MCP_TOOLSETS": "", "SLACK_MCP_DOWNLOAD_DIR": ""})
        no_default = json.loads(json.dumps(MANIFEST))
        del no_default["user_config"]["token"]["default"]
        self.assertEqual(resolve_like_the_reference_host(no_default, {})["env"]["SLACK_MCP_TOKEN"], "${user_config.token}")

    def test_user_values_override_defaults_in_the_reference_substitution(self):
        env = resolve_like_the_reference_host(MANIFEST, {"write_channels": "C1,C2", "read_only": True})["env"]
        self.assertEqual((env["SLACK_MCP_WRITE_CHANNELS"], env["SLACK_MCP_READ_ONLY"]), ("C1,C2", "true"))

    def test_secrets_are_sensitive_and_nothing_ships_a_default_secret(self):
        for var, value in ENV.items():
            field = MANIFEST["user_config"][user_config_key(value)]
            self.assertEqual(bool(field.get("sensitive")), var in SECRET_VARS, var)
            if var in SECRET_VARS:
                self.assertEqual(field["default"], "", "a secret may only default to empty")
        self.assertIn("SLACK_MCP_TOKEN", ENV)

    def test_the_bundle_is_safe_by_default_and_types_match_the_settings(self):
        fields = {var: MANIFEST["user_config"][user_config_key(value)] for var, value in ENV.items()}
        for var in ("SLACK_MCP_READ_ONLY", "SLACK_MCP_ALLOW_DMS"):
            self.assertEqual((fields[var]["type"], fields[var]["default"]), ("boolean", False))
        for field in fields.values():
            self.assertFalse(field.get("required"), "every field is optional: the saved login works without any of them")
            self.assertTrue(field["title"] and field["description"])
        self.assertEqual(fields["SLACK_MCP_DOWNLOAD_DIR"]["type"], "directory")

    def test_text_follows_the_house_style(self):
        strings = []

        def walk(node):
            if isinstance(node, str):
                strings.append(node)
            elif isinstance(node, dict):
                [walk(v) for v in node.values()]
            elif isinstance(node, list):
                [walk(v) for v in node]

        walk(MANIFEST)
        for text in strings:
            self.assertNotIn("—", text)
            self.assertNotRegex(text, r"(?i)peter|seeda|lequangtai|global rescue")
        self.assertIn("auth login", MANIFEST["long_description"])
        self.assertIn("credentials file", MANIFEST["long_description"])

    def test_names_match_the_decided_distribution(self):
        self.assertEqual(MANIFEST["name"], "slack-user-mcp")
        self.assertTrue(MANIFEST["repository"]["url"].startswith("https://github.com/qungtai/slack-mcp"))
        self.assertTrue(MANIFEST["privacy_policies"])


class IconTest(unittest.TestCase):
    def test_icon_is_512_square_rgba_png(self):
        data = (ROOT / "mcpb" / "icon.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height, depth, color_type = struct.unpack(">IIBB", data[16:26])
        self.assertEqual((width, height, depth, color_type), (512, 512, 8, 6))

    def test_corners_are_transparent(self):
        import zlib

        data = (ROOT / "mcpb" / "icon.png").read_bytes()
        pos, idat = 8, b""
        while pos < len(data):
            length, kind = struct.unpack(">I4s", data[pos:pos + 8])
            if kind == b"IDAT":
                idat += data[pos + 8:pos + 8 + length]
            pos += 12 + length
        raw = zlib.decompress(idat)
        # the first pixel has no neighbour to be filtered against, so these four bytes are its RGBA after the filter byte
        self.assertEqual(raw[1:5][3], 0)


class FileListTest(unittest.TestCase):
    NAMES = [name for name, _ in build.bundle_files()]

    def test_contains_the_package_and_what_uv_needs_to_build_it(self):
        for name in ("pyproject.toml", "README.md", "LICENSE", "icon.png", "src/slack_mcp/__init__.py", "src/slack_mcp/__main__.py",
                     "src/slack_mcp/cli.py", "src/slack_mcp/render_plot.py", "src/slack_mcp/tools/plots.py", "src/slack_mcp/tools/search.py"):
            self.assertIn(name, self.NAMES)

    def test_every_tool_module_ships(self):
        on_disk = {p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "slack_mcp").rglob("*.py")}
        self.assertLessEqual(on_disk, set(self.NAMES))

    def test_excludes_tests_docs_scripts_and_caches(self):
        for name in self.NAMES:
            self.assertFalse(name.startswith(("tests/", "docs/", "scripts/", ".github/", "mcpb/", ".venv/", "dist/")), name)
            self.assertNotIn("__pycache__", name)
            self.assertFalse(name.endswith((".pyc", ".pyo", ".json")), name)
        self.assertTrue(all(name == "pyproject.toml" or name in ("README.md", "LICENSE", "icon.png", "uv.lock") or name.startswith("src/slack_mcp/")
                            for name in self.NAMES))

    def test_caches_are_skipped_even_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mcpb").mkdir()
            (root / "mcpb" / "icon.png").write_bytes(b"x")
            for name in build.ROOT_FILES:
                (root / name).write_text("x")
            package = root / "src" / "slack_mcp"
            (package / "__pycache__").mkdir(parents=True)
            (package / "tools").mkdir()
            for name in ("__init__.py", "__pycache__/x.cpython-312.pyc", "stray.pyc", "tools/a.py"):
                (package / name).write_text("x")
            names = [name for name, _ in build.bundle_files(root)]
        self.assertEqual(names, sorted(["LICENSE", "README.md", "icon.png", "pyproject.toml", "src/slack_mcp/__init__.py", "src/slack_mcp/tools/a.py", "uv.lock"]))

    def test_a_missing_file_is_reported_not_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "src" / "slack_mcp").mkdir(parents=True)
            with self.assertRaisesRegex(SystemExit, "missing files"):
                build.bundle_files(Path(tmp))


class ArchiveTest(unittest.TestCase):
    def test_archive_is_well_formed_and_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = built_archive(tmp)
            digest = hashlib.sha256(first.read_bytes()).hexdigest()
            self.assertEqual(hashlib.sha256(built_archive(tmp).read_bytes()).hexdigest(), digest)
            with zipfile.ZipFile(first) as z:
                self.assertIsNone(z.testzip())
                names = z.namelist()
                self.assertEqual(names[0], "manifest.json")
                self.assertEqual(names[1:], sorted(names[1:]))
                self.assertTrue(all(not n.startswith("/") and ".." not in n.split("/") and "\\" not in n for n in names))
                self.assertEqual(json.loads(z.read("manifest.json"))["version"], build.project_version())
                self.assertEqual(z.read("src/slack_mcp/__init__.py"), (ROOT / "src" / "slack_mcp" / "__init__.py").read_bytes())

    def test_sha256_helper_matches_hashlib(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = built_archive(tmp)
            self.assertEqual(build.sha256(path), hashlib.sha256(path.read_bytes()).hexdigest())


class CommandLineTest(unittest.TestCase):
    def test_last_line_is_sha256_then_filename(self):
        import contextlib
        import io

        path = build.ROOT / "server.json"
        original = path.read_text(encoding="utf-8")
        try:
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
                build.main(["--out", tmp, "--skip-validate"])
                bundle = Path(tmp) / f"slack-user-mcp-{build.project_version()}.mcpb"
                self.assertTrue(bundle.is_file())
                last = out.getvalue().strip().splitlines()[-1]
                self.assertEqual(last, f"{hashlib.sha256(bundle.read_bytes()).hexdigest()}  {bundle.name}")
                self.assertRegex(last, r"^[0-9a-f]{64}  slack-user-mcp-\S+\.mcpb$")
        finally:
            path.write_text(original, encoding="utf-8", newline="\n")

    def test_validation_needs_node_and_says_so(self):
        from unittest import mock

        with mock.patch.object(build.shutil, "which", return_value=None), self.assertRaisesRegex(SystemExit, "npx not found"):
            build.run_cli("validate", "x")

    def test_cli_version_is_pinned(self):
        self.assertRegex(build.MCPB_CLI, r"^@anthropic-ai/mcpb@\d+\.\d+\.\d+$")


class ServerJsonHashTest(unittest.TestCase):
    def test_the_build_writes_the_real_bundle_hash_into_server_json(self):
        import contextlib
        import io

        path = build.ROOT / "server.json"
        original = path.read_text(encoding="utf-8")
        try:
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
                build.main(["--out", tmp, "--skip-validate"])
                bundle = Path(tmp) / f"slack-user-mcp-{build.project_version()}.mcpb"
                digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
            server = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(server["packages"][1]["fileSha256"], digest)
            self.assertNotEqual(digest, "0" * 64)
        finally:
            path.write_text(original, encoding="utf-8", newline="\n")

    def test_update_server_json_replaces_the_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "server.json").write_text('{"packages": [{"fileSha256": "' + "0" * 64 + '"}]}', encoding="utf-8")
            build.update_server_json("a" * 64, root)
            updated = (root / "server.json").read_text(encoding="utf-8")
            self.assertIn("a" * 64, updated)
            self.assertNotIn("0" * 64, updated)

    def test_a_server_json_without_a_hash_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "server.json").write_text('{"packages": []}', encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "fileSha256"):
                build.update_server_json("a" * 64, root)


if __name__ == "__main__":
    unittest.main()
