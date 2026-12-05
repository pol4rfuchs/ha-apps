"""Static guard for apparmor.txt. Enforce mode only runs on a real device, so these checks catch the mistakes
that already happened: a profile copied from an app that never enforces its own (UniFi has apparmor: false)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = (ROOT / "apparmor.txt").read_text(encoding="utf-8")
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")


def rules() -> list[str]:
    return [re.sub(r"\s+", " ", line.split("#")[0]).strip() for line in PROFILE.splitlines() if line.split("#")[0].strip()]


def test_s6_baseline_lets_init_create_its_run_directories():
    # the failure seen on the TestPi4: "s6-mkdir: unable to mkdir /run/s6: Permission denied"
    assert "/run/{,**} rwk," in rules()
    # found in the learning mode log on the TestPi4: s6 reads its own files and creates files under /etc/s6-overlay
    for line in ("/init rix,", "/package/** rix,", "/command/** rix,", "/etc/s6-overlay/{,**} rwix,", "/run/{s6,s6-rc*,service}/** ix,",
                 "/etc/services.d/{,**} rwix,", "/etc/fix-attrs.d/{,**} r,"):
        assert line in rules(), line


def test_profile_matches_where_the_base_image_keeps_python():
    assert "base-python" in DOCKERFILE  # Python lives under /usr/local in that image
    assert "/usr/local/bin/{,**} rix," in rules() and "/usr/local/lib/** mr," in rules()  # uvicorn is a script: it must be readable
    assert "/usr/lib/bashio/{,**} rix," in rules()  # bashio (jq, curl) runs the service script


def test_network_allows_dns_over_udp_and_https_over_tcp():
    for line in ("network inet stream,", "network inet6 stream,", "network inet dgram,", "network inet6 dgram,"):
        assert line in rules(), line


def test_writes_stay_inside_the_apps_own_folders():
    writable = [r.split()[0] for r in rules() if re.search(r" (rw|rwk|rwix|rwk,|rw,)", r + ",") and not r.startswith(("#include", "profile", "signal", "network", "deny"))]
    allowed = {"/data/", "/data/**", "/tmp/", "/tmp/**", "/run/{,**}", "/dev/tty", "/etc/s6-overlay/{,**}", "/etc/services.d/{,**}",
               "/etc/cont-init.d/{,**}", "/etc/cont-finish.d/{,**}"}
    assert set(writable) <= allowed, sorted(set(writable) - allowed)
    assert "/app/{,**} r," in rules()  # the application code is read only
    assert "compileall" in DOCKERFILE  # so Python never needs to write bytecode into it
    assert not any(r.startswith("/config") or r.startswith("/homeassistant") or r.startswith("/ssl") for r in rules())  # nothing is mapped


def test_sqlite_temporary_files_go_to_an_allowed_folder():
    # found on the TestPi4: without this, SQLite picks /var/tmp and every larger rebuild of the search index fails
    run_script = (ROOT / "rootfs/etc/s6-overlay/s6-rc.d/storybook/run").read_text(encoding="utf-8")
    folder = re.search(r"^export SQLITE_TMPDIR=(\S+)$", run_script, re.M).group(1)
    assert f"{folder}/ rw," in rules() and f"{folder}/** rwk," in rules()
    assert run_script.index("export SQLITE_TMPDIR") < run_script.index("exec uvicorn")


def test_dangerous_access_stays_denied_and_enforce_mode_is_on():
    for line in ("deny network raw,", "deny network packet,", "deny mount,"):  # profile v3 pattern, build rules section 8
        assert line in rules(), line
    assert "deny /proc/*/mem rwklx," in rules() and "deny /sys/** wklx," in rules()
    assert "complain" not in PROFILE  # a learning profile must never be committed
    config = (ROOT / "config.yaml").read_text(encoding="utf-8")
    assert re.search(r"^apparmor: true$", config, re.M)
