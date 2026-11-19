import pytest

from contract_runner import load_profiles, run_profile
from storybook.engines import rescan
from storybook.engines.onboarding import get_state

PROFILES = load_profiles()
IDS = [p["name"] for p in PROFILES]


def test_all_expected_profiles_exist():
    assert set(IDS) >= {"core_2026_7", "core_2026_8", "core_2026_9_plus", "supervisor_v1", "supervisor_v2", "permission_403",
                        "unknown_command", "partial_ws", "malformed_response", "unknown_fields"}


@pytest.mark.parametrize("profile", PROFILES, ids=IDS)
def test_contract(profile, run):
    result = run(run_profile(profile))
    expect = profile["expect"]
    assert result["state"] == expect["state"], result["domains"]
    for domain, outcome in expect["domains"].items():
        assert result["domains"].get(domain) == outcome, (domain, result["domains"])
    assert result["objects"] == expect["objects"]
    if expect.get("excluded_sensitive") is not None:
        assert result["excluded_sensitive"] == expect["excluded_sensitive"]
    for key, status in expect.get("capabilities", {}).items():
        assert result["capabilities"][key][0] == status, (key, result["capabilities"].get(key))
    for key, detail in expect.get("capability_detail", {}).items():
        assert result["capabilities"][key][1] == detail
    for device_id, fields in expect.get("device_checks", {}).items():
        for field, value in fields.items():
            assert result["devices"][device_id][field] == value, (device_id, field)

    # every request was a read: no write method ever left the app, and a 403 never led to a guess on another route
    assert all(r.startswith("GET ") for r in result["requests"]), result["requests"]
    if profile["supervisor"]["forbid_legacy_fallback"]:
        assert "GET /addons" not in result["requests"] and "GET /apps" in result["requests"]
    if profile["supervisor"]["api"] == "v1":
        assert result["requests"].index("GET /apps") < result["requests"].index("GET /addons")  # v2 route first, then the fallback

    # unknown, sensitive and identifying data never reaches storage, pages or the search index
    for forbidden in ("future_field", "FUTURE-SECRET-CANARY", "another_new_flag", "SN-FIXTURE", "ID-FIXTURE", "aa:bb:cc:00",
                      "person.someone", "device_tracker.phone"):
        assert forbidden not in result["stored_text"], forbidden


@pytest.mark.parametrize("profile", [p for p in PROFILES if p["expect"]["state"] == "ready"], ids=[p["name"] for p in PROFILES if p["expect"]["state"] == "ready"])
def test_repeat_scan_of_the_same_data_changes_nothing(profile, run):
    """The baseline creates no journal entries and a second identical scan creates none either."""
    import asyncio
    import copy
    from conftest import FakeCore
    from contract_runner import make_handler
    import httpx
    from storybook.security.allowlist import ReadOnlyTransport
    from storybook.storage import db

    async def go():
        result = await run_profile(profile)
        reg = copy.deepcopy(profile["registries"])
        core = FakeCore()
        core.version = profile["core_version"]
        core.devices, core.entities, core.areas, core.floors, core.labels = reg["devices"], reg["entities"], reg["areas"], reg["floors"], reg["labels"]
        await core.start()
        try:
            transport = ReadOnlyTransport(token="t", base_url=f"http://127.0.0.1:{core.port}", timeout=5,
                                          http_transport=httpx.MockTransport(make_handler(profile, [])))
            assert get_state(result["db_path"])["state"] == "ready"
            await rescan.rescan(transport, result["db_path"], "manual", min_interval=0)
        finally:
            await core.stop()
        conn = db.connect(result["db_path"])
        try:
            return conn.execute("SELECT COUNT(*) FROM changes").fetchone()[0]
        finally:
            conn.close()

    assert run(go()) == 0
