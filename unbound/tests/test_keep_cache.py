"""Save & Apply keeps the DNS cache only where that is safe; export file name."""
import re
import subprocess
import types

import pytest

from conftest import WEB_DIR, install_flask_stub, load_module

install_flask_stub()
app_module = load_module("app", WEB_DIR / "app.py")
config_gen = app_module.config_gen


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Real apply_config() on temporary files; unbound-control calls are recorded."""
    for name in ("CONFIG_FILE", "UNBOUND_CONF", "BLOCKLIST_CONF", "LOCAL_RECORDS_CONF",
                 "STUB_ZONES_FILE", "OVERLAY_FILE", "EXTRA_FILE", "OVERLAY_WARNING_FILE"):
        monkeypatch.setattr(config_gen, name, str(tmp_path / name))
    monkeypatch.setattr(config_gen, "check_conf", lambda: (True, ""))
    monkeypatch.setattr(config_gen, "last_reload_failed", False)
    monkeypatch.setattr(config_gen.time, "sleep", lambda _s: None)
    calls, failing = [], set()

    def fake_run(cmd, **kwargs):
        calls.append(cmd[1])
        return subprocess.CompletedProcess(cmd, 1 if cmd[1] in failing else 0, "ok", "")

    monkeypatch.setattr(config_gen.subprocess, "run", fake_run)
    env = type("Env", (), {"calls": calls, "failing": failing, "path": tmp_path})()
    config_gen.save_config(config_gen._defaults())
    config_gen.write_unbound_conf()
    return env


def save(env, keep_cache=True, **changes):
    env.calls.clear()
    return config_gen.apply_config(dict(config_gen.load_config(), **changes), keep_cache=keep_cache)


def test_allowed_change_and_no_change_keep_the_cache(env):
    for changes in ({}, {"prefetch": False}, {"serve_expired": True, "deny_any": True},
                    {"access_control": ["192.0.2.0/24"]}, {"local_names_lan": True}):
        result = save(env, **changes)
        assert env.calls == ["reload_keep_cache"], changes
        assert result["cache_kept"] is True and "DNS cache kept." in result["message"]


@pytest.mark.parametrize("key,value", [
    ("forward_servers", ["192.0.2.53"]), ("forward_tls", True), ("forward_first", True),
    ("enable_dnssec", False), ("private_address_protection", True), ("cache_min_ttl", 61),
    ("cache_max_ttl", 3600), ("cache_max_negative_ttl", 60), ("msg_cache_size", 8),
    ("rrset_cache_size", 16), ("neg_cache_size", 2), ("num_threads", 3), ("listen_ipv6", True),
    ("enable_ecs", True), ("custom_config", True), ("qname_minimisation", False),
    ("use_caps_for_id", True), ("aggressive_nsec", False), ("edns_buffer_size", 1200),
    ("some_future_key", 1),
])
def test_other_changes_clear_the_cache(env, key, value):
    result = save(env, **{key: value})
    assert env.calls == ["reload"]
    assert result["cache_kept"] is False and "DNS cache cleared." in result["message"]


def test_every_schema_key_is_classified():
    cleared = {"forward_servers", "forward_tls", "forward_first", "enable_dnssec", "private_address_protection",
               "cache_min_ttl", "cache_max_ttl", "cache_max_negative_ttl", "msg_cache_size", "rrset_cache_size",
               "neg_cache_size", "num_threads", "listen_ipv6", "enable_ecs", "custom_config", "qname_minimisation",
               "use_caps_for_id", "aggressive_nsec", "edns_buffer_size"}
    assert set(config_gen.CONFIG_SCHEMA) - cleared == set(config_gen.CACHE_SAFE_KEYS)


def test_custom_config_on_before_reloads(env):
    config_gen.save_config(dict(config_gen.load_config(), custom_config=True))
    save(env)
    assert env.calls == ["reload"]


@pytest.mark.parametrize("name", ["OVERLAY_FILE", "EXTRA_FILE"])
def test_overlay_files_reload(env, name):
    (env.path / name).write_text("# user\n")
    save(env)
    assert env.calls == ["reload"]
    # The file is gone now, but the running config still includes it.
    (env.path / name).unlink()
    save(env)
    assert env.calls == ["reload"]
    save(env)
    assert env.calls == ["reload_keep_cache"]


def test_changed_stub_zones_reload(env):
    (env.path / "STUB_ZONES_FILE").write_text('[{"name": "lab.home.arpa", "addr": "192.0.2.53"}]')
    save(env)
    assert env.calls == ["reload"]
    save(env)
    assert env.calls == ["reload_keep_cache"]


def test_missing_old_config_file_reloads(env):
    (env.path / "UNBOUND_CONF").unlink()
    save(env)
    assert env.calls == ["reload"]


def test_failed_keep_cache_falls_back_to_reload(env):
    env.failing.add("reload_keep_cache")
    result = save(env)
    assert env.calls == ["reload_keep_cache", "reload"]
    assert result["reload_ok"] is True and result["cache_kept"] is False


def test_after_a_failed_reload_the_next_one_clears(env):
    env.failing.update({"reload_keep_cache", "reload"})
    result = save(env)
    assert result["reload_ok"] is False and "cache_kept" not in result
    assert "DNS cache" not in result["message"]
    env.failing.clear()
    assert save(env)["cache_kept"] is False and env.calls == ["reload"]
    assert save(env)["cache_kept"] is True and env.calls == ["reload_keep_cache"]


def test_failure_in_the_other_reload_path_counts_too(env, monkeypatch):
    monkeypatch.setattr(app_module, "validate_unbound_config", lambda: (True, ""))
    monkeypatch.setattr(app_module, "run_unbound_control", lambda cmd, retries=0: ("boom", False))
    app_module.validate_and_reload_unbound()
    save(env)
    assert env.calls == ["reload"]
    monkeypatch.setattr(app_module, "validate_unbound_config", lambda: (False, "bad"))
    app_module.validate_and_reload_unbound()
    assert config_gen.last_reload_failed is True
    monkeypatch.setattr(app_module, "validate_unbound_config", lambda: (True, ""))
    monkeypatch.setattr(app_module, "run_unbound_control", lambda cmd, retries=0: ("ok", True))
    app_module.validate_and_reload_unbound()
    assert config_gen.last_reload_failed is False


def test_import_always_reloads_and_save_asks_to_keep(env, monkeypatch):
    save(env, keep_cache=False)
    assert env.calls == ["reload"]
    seen = []
    monkeypatch.setattr(config_gen, "apply_config",
                        lambda cfg, keep_cache=False: seen.append(keep_cache) or {"ok": True, "reload_ok": True, "message": ""})
    for name in ("save_blocklists", "save_whitelist", "save_local_records", "save_stub_zones",
                 "write_local_records_conf"):
        monkeypatch.setattr(app_module, name, lambda *_a: None)
    monkeypatch.setattr(app_module, "write_blocklist_conf", lambda: (0, []))
    monkeypatch.setattr(app_module, "_snapshot", lambda paths: {config_gen.CONFIG_FILE: None})
    app_module.import_settings({"blocklists": [], "whitelist": [], "local_records": [], "stub_zones": [],
                                "config": config_gen._defaults()})
    monkeypatch.setattr(app_module, "request", types.SimpleNamespace(get_json=lambda: {"prefetch": False}))
    monkeypatch.setattr(app_module, "jsonify", lambda data: data)
    app_module.api_config_put()
    assert seen == [False, True]


def test_export_file_name_has_date_and_time(monkeypatch):
    class Response(dict):
        headers = {}

    monkeypatch.setattr(app_module, "export_settings", dict)
    monkeypatch.setattr(app_module, "jsonify", lambda _data: Response())
    header = app_module.api_settings_export().headers["Content-Disposition"]
    assert re.fullmatch(r'attachment; filename="unbound-settings-\d{4}-\d{2}-\d{2}_\d{4}\.json"', header)
