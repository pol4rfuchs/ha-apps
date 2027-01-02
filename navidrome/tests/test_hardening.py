"""Wrapper-only security regressions; no container, root or production paths."""
import json
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
INIT = APP / "rootfs/etc/cont-init.d/10-config.sh"
HELPER = APP / "rootfs/usr/lib/navidrome/backup_exclude.sh"


class WrapperSecurity(unittest.TestCase):
    @unittest.skipUnless(shutil.which("jq"), "jq required")
    def test_links_and_atomic_private_env(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("data", "run", "config", "media/music", "share/With Space",
                         "share/collision", "share/directory"):
                (root / name).mkdir(parents=True)
            victim = root / "victim"
            victim.write_text("unchanged")
            envfile = root / "run/navidrome.env"
            envfile.symlink_to(victim)
            collision = root / "media/music/collision"
            collision.write_text("do not overwrite")
            directory = root / "media/music/directory"
            directory.mkdir()
            opts = {
                "ND_MUSICFOLDER": str(root / "media/music"),
                "ND_DATAFOLDER": str(root / "data"),
                "ND_EXTRA_MUSIC_FOLDERS": ", ".join(
                    str(root / "share" / name) for name in
                    ("With Space", "collision", "directory")
                ),
                "ND_PORT": 9999,
                "ND_CACHEFOLDER": "/wrong",
                "ND_ADDRESS": "127.0.0.1",
                "ND_TESTVALUE": "$(touch " + str(root / "injected") + ")",
                "ND_BAD;touch": "not a valid key",
                "log_level": "info",
            }
            options = root / "data/options.json"
            options.write_text(json.dumps(opts))
            # Relocate the absolute container paths; all actual shell logic stays intact.
            source = INIT.read_text().replace("/usr/lib/navidrome/backup_exclude.sh", str(HELPER))
            source = re.sub(r"(?<![A-Za-z0-9_])/(data|run|config)(?=/|[\"| *]|$)",
                            lambda m: str(root / m[1]), source)
            script = root / "init.sh"
            script.write_text(source)
            stub = r'''
bashio::config() { jq -r --arg k "$1" '.[$k] // empty' "$OPTIONS"; }
bashio::config.has_value() { [[ -n "$(bashio::config "$1")" ]]; }
bashio::var.is_empty() { [[ -z "$1" ]]; }
for kind in log.level log.info log.warning log.fatal log.blue; do
    eval "bashio::$kind() { :; }"
done
source "$SCRIPT"
source "$ENV"
[[ "$ND_PORT" == 4533 && "$ND_ADDRESS" == 0.0.0.0 ]]
[[ "$ND_CACHEFOLDER" != /wrong && "$ND_TESTVALUE" == '$('* ]]
'''
            result = subprocess.run(
                ["bash", "-c", stub],
                env={"PATH": "/usr/bin:/bin", "OPTIONS": str(options),
                     "SCRIPT": str(script), "ENV": str(envfile)},
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(victim.read_text(), "unchanged")
            self.assertFalse(envfile.is_symlink())
            self.assertEqual(stat.S_IMODE(envfile.stat().st_mode), 0o600)
            self.assertFalse((root / "injected").exists())
            self.assertNotIn("ND_BAD", envfile.read_text())
            self.assertEqual(collision.read_text(), "do not overwrite")
            self.assertEqual(list(directory.iterdir()), [])
            self.assertEqual((root / "media/music/With Space").resolve(),
                             root / "share/With Space")

    def test_profile_is_fail_closed(self):
        profile = (APP / "apparmor.txt").read_text()
        self.assertRegex(profile, r"/app/navidrome\s+mrCx -> runtime,")
        runtime = profile.split("profile runtime", 1)[1]
        self.assertNotRegex(runtime, r"/(?:usr/)?(?:s?bin)/\*\*\s+.*x")
        for cap in ("chown", "fowner", "fsetid", "kill"):
            self.assertIn(f"audit deny capability {cap},", runtime)
        self.assertRegex(runtime, r"/app/navidrome\s+mrix,")
        for binary in ("ffmpeg", "ffprobe", "mpv"):
            self.assertIn(binary, runtime)
        self.assertNotIn("complain", profile)

    def test_original_mounts_and_privacy_defaults(self):
        config = (APP / "config.yaml").read_text()
        for name in ("homeassistant_config", "media", "share", "app_config"):
            self.assertIn(f"type: {name}\n    read_only: false", config)
        for name in ("ND_LASTFM_ENABLED", "ND_LISTENBRAINZ_ENABLED",
                     "ND_ENABLEGRAVATAR", "ND_ENABLEINSIGHTSCOLLECTOR"):
            self.assertIn(f"{name}: false", config)
        self.assertIn("apparmor: true", config)
        self.assertIn("ND_DEFAULTDOWNSAMPLINGFORMAT: list(mp3|opus|aac|ogg)", config)


if __name__ == "__main__":
    unittest.main()
