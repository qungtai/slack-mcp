#!/usr/bin/env python3
"""Build the Claude Desktop bundle: <out>/slack-user-mcp-<version>.mcpb.

    python scripts/build_mcpb.py --out dist

The bundle is the package source plus mcpb/manifest.json (version filled in from pyproject.toml) and the icon. Its server type is "uv": Claude
Desktop runs `uv run --frozen --project <bundle> python -m slack_mcp`, so uv installs Python and the dependencies from the bundled
pyproject.toml. The archive is reproducible (sorted entries, fixed timestamps), then checked with the MCPB CLI and extracted again to confirm it
holds exactly what was packed. The bundle's sha256 is written into server.json so the registry entry points at the artifact just built. The last
line printed is `<sha256>  <filename>`, the format `sha256sum -c` reads.

Standard library only; validation needs Node (npx) unless --skip-validate is given.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MCPB_CLI = "@anthropic-ai/mcpb@2.1.2"
NAME = "slack-user-mcp"
TIMESTAMP = (2020, 2, 2, 0, 0, 0)  # fixed so the same sources always give the same archive
ROOT_FILES = ("pyproject.toml", "uv.lock", "README.md", "LICENSE")
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def project_version(root=ROOT):
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    project = re.search(r"^\[project\]\s*$(.*?)(?=^\[)", text, re.S | re.M)
    found = re.search(r'^version\s*=\s*"([^"]+)"', project.group(1) if project else "", re.M)
    if not found:
        raise SystemExit("could not read [project] version from pyproject.toml")
    return found.group(1)


def build_manifest(version, root=ROOT):
    manifest = json.loads((root / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = version
    return manifest


def bundle_files(root=ROOT):
    """(archive name, source path) for everything that ships, without the manifest: package source, project files, icon."""
    files = {name: root / name for name in ROOT_FILES}
    files["icon.png"] = root / "mcpb" / "icon.png"
    package = root / "src" / "slack_mcp"
    for path in package.rglob("*"):
        if path.is_file() and not SKIP_DIRS & set(path.parts) and path.suffix not in SKIP_SUFFIXES:
            files[path.relative_to(root).as_posix()] = path
    missing = [name for name, path in files.items() if not path.is_file()]
    if missing:
        raise SystemExit(f"missing files for the bundle: {', '.join(missing)}")
    return sorted(files.items())


def write_archive(target, manifest, files):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        entries = [("manifest.json", (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))]
        entries += [(name, path.read_bytes()) for name, path in files]
        for name, data in entries:
            info = zipfile.ZipInfo(name, TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data, compresslevel=9)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def update_server_json(digest, root=ROOT):
    """Write the built bundle's sha256 into server.json, replacing the placeholder."""
    path = root / "server.json"
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(r'("fileSha256": ")[0-9a-f]{64}(")', rf"\g<1>{digest}\g<2>", text)
    if count != 1:
        raise SystemExit("server.json must hold exactly one fileSha256 value")
    if updated != text:
        path.write_text(updated, encoding="utf-8", newline="\n")


def run_cli(*args):
    npx = shutil.which("npx")
    if not npx:
        raise SystemExit("npx not found: install Node.js to validate the bundle, or pass --skip-validate")
    proc = subprocess.run([npx, "-y", MCPB_CLI, *args], capture_output=True, text=True, encoding="utf-8", timeout=300)
    if proc.returncode:
        raise SystemExit(f"mcpb {args[0]} failed:\n{proc.stdout}{proc.stderr}")
    return proc.stdout


def validate(bundle, expected):
    """Extract the archive, check it holds what was packed, and run the MCPB validator on the manifest inside it."""
    with tempfile.TemporaryDirectory(prefix="mcpb-check-") as tmp:
        with zipfile.ZipFile(bundle) as z:
            if z.testzip():
                raise SystemExit(f"corrupt archive entry: {z.testzip()}")
            names = z.namelist()
            z.extractall(tmp)
        if names[0] != "manifest.json" or sorted(names[1:]) != [name for name, _ in expected]:
            raise SystemExit("archive entries differ from the planned file list")
        run_cli("validate", os.path.join(tmp, "manifest.json"))
    run_cli("info", str(bundle))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the Claude Desktop .mcpb bundle.")
    parser.add_argument("--out", required=True, help="directory for the .mcpb file")
    parser.add_argument("--skip-validate", action="store_true", help="skip the MCPB CLI checks (they need Node)")
    args = parser.parse_args(argv)
    version = project_version()
    files = bundle_files()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    bundle = out / f"{NAME}-{version}.mcpb"
    write_archive(bundle, build_manifest(version), files)
    if not args.skip_validate:
        validate(bundle, files)
    digest = sha256(bundle)
    update_server_json(digest)
    print(f"built {bundle} ({bundle.stat().st_size} bytes, {len(files) + 1} files)")
    print(f"{digest}  {bundle.name}")


if __name__ == "__main__":
    sys.exit(main())
