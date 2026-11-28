"""Explicit account profile names and isolated credential locations."""
import os
import re


def validate_profile(name):
    if name and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise ValueError("SLACK_MCP_PROFILE must contain only letters, digits, underscores or hyphens")
    return name


def profile_path(path, name):
    if not name:
        return path
    base, ext = os.path.splitext(path)
    return f"{base}.{name}{ext}"


def _profile_name(name):
    if not isinstance(name, str) or not name:
        raise ValueError("an explicit profile name is required")
    return validate_profile(name)


def _registry_dir(base_path):
    return os.path.abspath(os.path.expanduser(base_path)) + ".profiles"


def create_profile(base_path, name):
    name = _profile_name(name)
    directory = _registry_dir(base_path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    marker = os.path.join(directory, name)
    try:
        with open(marker, "x", encoding="utf-8"):
            pass
    except FileExistsError:
        raise ValueError(f"profile {name!r} already exists") from None
    return {"name": name}


def list_profiles(base_path):
    directory = _registry_dir(base_path)
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return []
    return sorted(name for name in names if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name)
                  and os.path.isfile(os.path.join(directory, name)) and not os.path.islink(os.path.join(directory, name)))


def logout_profile(base_path, name, token_store="file"):
    name = _profile_name(name)
    if token_store != "file":
        raise ValueError("profile logout currently supports only file credential storage")
    if name not in list_profiles(base_path):
        raise ValueError(f"profile {name!r} does not exist")
    path = profile_path(os.path.abspath(os.path.expanduser(base_path)), name)
    try:
        os.unlink(path)
        removed = True
    except FileNotFoundError:
        removed = False
    return {"name": name, "credentials_removed": removed}
