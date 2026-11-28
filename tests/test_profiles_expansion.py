import pytest

from slack_mcp.profiles import create_profile, list_profiles, logout_profile, profile_path


def test_profile_lifecycle_only_deletes_selected_credentials(tmp_path):
    base = str(tmp_path / "credentials.json")
    create_profile(base, "one")
    create_profile(base, "two")
    first = tmp_path / "credentials.one.json"
    second = tmp_path / "credentials.two.json"
    first.write_text("test credential")
    second.write_text("other credential")
    assert list_profiles(base) == ["one", "two"]
    assert logout_profile(base, "one")["credentials_removed"]
    assert not first.exists() and second.exists()
    assert not logout_profile(base, "one")["credentials_removed"]
    assert profile_path(base, "two") == str(second)
    with pytest.raises(ValueError):
        logout_profile(base, "two", "keychain")
    assert second.exists()
    with pytest.raises(ValueError):
        create_profile(base, "../outside")
