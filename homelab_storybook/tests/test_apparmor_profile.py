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
    for line in ("/init ix,", "/package/** ix,", "/command/** ix,", "/etc/s6-overlay/** rix,", "/run/{s6,s6-rc*,service}/** ix,"):
        assert line in rules(), line


def test_profile_matches_where_the_base_image_keeps_python():
    assert "base-python" in DOCKERFILE  # Python lives under /usr/local in that image
    assert "/usr/local/bin/** ix," in rules() and "/usr/local/lib/** mr," in rules()
    assert "/usr/lib/bashio/** ix," in rules()  # bashio (jq, curl) runs the service script


def test_network_allows_dns_over_udp_and_https_over_tcp():
    for line in ("network inet stream,", "network inet6 stream,", "network inet dgram,", "network inet6 dgram,"):
        assert line in rules(), line


def test_writes_stay_inside_the_apps_own_folders():
    writable = [r.split()[0] for r in rules() if re.search(r" (rw|rwk|rwix|rwk,|rw,)", r + ",") and not r.startswith(("#include", "profile", "signal", "network", "deny"))]
    allowed = {"/data/", "/data/**", "/tmp/", "/tmp/**", "/run/{,**}", "/dev/tty", "/etc/services.d/**", "/etc/cont-init.d/**", "/etc/cont-finish.d/**"}
    assert set(writable) <= allowed, sorted(set(writable) - allowed)
    assert "/app/** r," in rules()  # the application code is read only
    assert not any(r.startswith("/config") or r.startswith("/homeassistant") or r.startswith("/ssl") for r in rules())  # nothing is mapped


def test_dangerous_access_stays_denied_and_enforce_mode_is_on():
    assert "deny /proc/*/mem rwklx," in rules() and "deny /sys/** wklx," in rules()
    assert "complain" not in PROFILE  # a learning profile must never be committed
    config = (ROOT / "config.yaml").read_text(encoding="utf-8")
    assert re.search(r"^apparmor: true$", config, re.M)
