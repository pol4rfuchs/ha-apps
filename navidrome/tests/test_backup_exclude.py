"""The data folder guard in the start script must follow backup_exclude in config.yaml."""

import re
import subprocess
from pathlib import Path, PurePosixPath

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


def _guard(path):
    script = f'. "{HELPER}"; nd_datafolder_excluded "$1"'
    return subprocess.run(["bash", "-c", script, "x", path], check=False).returncode == 0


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
        "/data/cache/plugins/wazero-v1.12.0-amd64-linux", "/data/a/../cache/images/aa/bb",
    ]
    for path in ok:
        assert not _guard(path), path
    for path in refused:
        assert _guard(path), path
    # same verdict as the Supervisor's matching for the paths below /data
    for path in ok + refused:
        if path.startswith("/data") and ".." not in path and "//" not in path and not path.endswith("/"):
            assert _guard(path) == _supervisor_would_exclude(path), path
