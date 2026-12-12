"""The data folder guard in the start script must follow backup_exclude in config.yaml."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

APP = Path(__file__).resolve().parents[1]
HELPER = APP / "rootfs" / "usr" / "lib" / "navidrome" / "backup_exclude.sh"
CONFIG = APP / "config.yaml"


def _config_patterns():
    """backup_exclude list of config.yaml (plain parse, the CI has no PyYAML installed)."""
    text = CONFIG.read_text(encoding="utf-8")
    block = re.search(r"^backup_exclude:\n((?:  - .*\n)+)", text, re.M)
    assert block, "backup_exclude missing in config.yaml"
    return [m.strip().strip("\"'") for m in re.findall(r"^  - (.*)$", block.group(1), re.M)]


def _helper_patterns():
    text = HELPER.read_text(encoding="utf-8")
    block = re.search(r"NAVIDROME_BACKUP_EXCLUDE=\(\n(.*?)\n\)", text, re.S)
    assert block, "NAVIDROME_BACKUP_EXCLUDE missing in backup_exclude.sh"
    return re.findall(r'"([^"]+)"', block.group(1))


def _guard(path, locale=None):
    script = f'. "{HELPER}"; nd_datafolder_excluded "$1"'
    env = None
    if locale is not None:
        env = {**os.environ, "LC_ALL": locale}
        env.pop("LANG", None)
    return subprocess.run(["bash", "-c", script, "x", path], check=False, env=env).returncode == 0


def _supervisor_would_exclude(path):
    """The Supervisor's rule: PurePath.match against the full path of every parent."""
    full = PurePosixPath("/data/addons/data/slug") / PurePosixPath(path).relative_to("/data")
    patterns = _config_patterns()
    return any(PurePosixPath(*full.parts[:i]).match(p) for p in patterns for i in range(5, len(full.parts) + 1))


def test_patterns_equal_config_yaml():
    assert _helper_patterns() == _config_patterns()


def test_guard_matches_supervisor_rule():
    ok = [
        "/data", "/data/", "/data/cache", "/data/cache/", "/data/cache/images",
        "/data/cache/transcoding", "/data/cache/plugins", "/data/cache/images/aa",
        "/data/cache/images/abc/de", "/data/music-db", "/media/cache/images/aa/bb",
    ]
    refused = [
        "/data/xyz/cache/images/aa/bb", "/data/cache/transcoding/ab/cd",
        "/data//cache/images/aa/bb/", "/data/cache/images/aa/bb/sub",
        "/data/cache/transcoding/ab/cd/x", "/data/a/../cache/images/aa/bb",
    ]
    for path in ok:
        assert not _guard(path), path
    for path in refused:
        assert _guard(path), path
    # same verdict as the Supervisor's matching for the paths below /data
    for path in ok + refused:
        if path.startswith("/data") and ".." not in path and "//" not in path and not path.endswith("/"):
            assert _guard(path) == _supervisor_would_exclude(path), path


def test_question_mark_matches_one_unicode_character_in_any_locale():
    # Python's Path.match treats "?" as one character; the guard must do the same whatever LC_ALL is.
    # Non-ASCII characters are written as escapes (the repo is English only).
    paths = [
        "/data/cache/images/\u00e4a/bb",  # 2-byte character
        "/data/cache/images/aa/\u20ac\u20ac",  # two 3-byte characters, "?" must not need 3 matches
        "/data/cache/transcoding/\U0001f600b/cd",  # 4-byte character
        "/data/cache/images/\u00e4\u00e4a/bb",  # three characters: no match
        "/data/\u00e4/cache/images/aa/bb",
        "/data/cache/images/aa",
    ]
    for path in paths:
        expected = _supervisor_would_exclude(path)
        for locale in ("C", "C.UTF-8", "POSIX"):
            assert _guard(path, locale) == expected, (path, locale)
    assert _guard(paths[0], "C") and not _guard(paths[3], "C")


def _normalized(path):
    script = f'. "{HELPER}"; nd_normalize_path "$1"; printf %s "$ND_NORMALIZED_PATH"'
    return subprocess.run(["bash", "-c", script, "x", path], check=True, capture_output=True, text=True).stdout


def test_trailing_slash_data_folder_is_normalized():
    # 10-config.sh compares the normalized path with /data/cache; "/data/" must not look different
    assert _normalized("/data/") == "/data"
    assert _normalized("/data//cache/") == "/data/cache"
    assert _normalized("/data/./cache/../cache") == "/data/cache"
    assert _normalized("/") == "/"


def test_start_script_uses_normalized_path_for_cache_comparison():
    text = (APP / "rootfs" / "etc" / "cont-init.d" / "10-config.sh").read_text(encoding="utf-8")
    assert 'nd_normalize_path "${ND_DATAFOLDER}"' in text
    assert '"${ND_DATAFOLDER_NORM}/cache" != "${ND_CACHEFOLDER}"' in text


def test_user_plugin_named_wazero_is_not_excluded():
    # a user plugin in <cache>/plugins must stay in the backup, so no wazero pattern exists
    assert not any("wazero" in p or "plugins" in p for p in _config_patterns())
    assert not _guard("/data/cache/plugins/wazero-demo.ndp")
    assert not _supervisor_would_exclude("/data/cache/plugins/wazero-demo.ndp")


def _has_control_chars(value):
    script = f'. "{HELPER}"; nd_has_control_chars "$1"'
    return subprocess.run(["bash", "-c", script, "x", value], check=False).returncode == 0


def test_control_characters_in_data_folder_are_detected():
    for bad in ["/data/a\nb", "/data\n/cache/images/aa/bb", "/data/a\tb", "/data/a\rb", "/data/a\x01b", "\n"]:
        assert _has_control_chars(bad), repr(bad)
    for good in ["/data", "/data/music-db", "/data/with space", "/data/\u00fcn\u00ef"]:
        assert not _has_control_chars(good), repr(good)


def test_start_script_refuses_control_characters_before_the_path_checks():
    text = (APP / "rootfs" / "etc" / "cont-init.d" / "10-config.sh").read_text(encoding="utf-8")
    guard = text.index('nd_has_control_chars "${ND_DATAFOLDER}"')
    assert guard < text.index('nd_datafolder_excluded "${ND_DATAFOLDER}"')
    block = text[guard:text.index("fi", guard)]
    assert "bashio::log.fatal" in block and "exit 1" in block


def _raw_option_has_control_chars(tmp_path, value):
    options = tmp_path / "options.json"
    options.write_text(json.dumps({"ND_DATAFOLDER": value}), encoding="utf-8")
    script = f'. "{HELPER}"; nd_option_has_control_chars "$1" ND_DATAFOLDER'
    return subprocess.run(["bash", "-c", script, "x", str(options)], check=False).returncode == 0


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_trailing_newline_in_raw_option_is_detected(tmp_path):
    # "$(bashio::config ...)" strips a newline at the end, so only the raw value shows it
    assert _raw_option_has_control_chars(tmp_path, "/data/cache/images/aa/b\n")
    assert _raw_option_has_control_chars(tmp_path, "/data\n")
    assert _raw_option_has_control_chars(tmp_path, "/data/a\tb")
    for good in ["/data", "/data/music-db", "/data/\u00fcn\u00ef"]:
        assert not _raw_option_has_control_chars(tmp_path, good), repr(good)
    script = f'. "{HELPER}"; nd_option_has_control_chars "$1" ND_DATAFOLDER'
    missing = subprocess.run(["bash", "-c", script, "x", str(tmp_path / "none.json")], check=False)
    assert missing.returncode != 0


def test_start_script_checks_the_raw_option_and_limits_the_delete_hint():
    text = (APP / "rootfs" / "etc" / "cont-init.d" / "10-config.sh").read_text(encoding="utf-8")
    assert 'nd_option_has_control_chars "${JSONSOURCE}" ND_DATAFOLDER' in text
    hint = re.search(r'bashio::log\.info "The old cache folders[^\n]*', text)
    assert hint, "old cache hint missing"
    assert "/cache/images" in hint.group(0) and "/cache/transcoding" in hint.group(0)
    assert "plugins" in hint.group(0) and "Do not delete" in hint.group(0)
