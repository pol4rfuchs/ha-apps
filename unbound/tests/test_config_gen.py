from conftest import WEB_DIR, load_module

config_gen = load_module("config_gen", WEB_DIR / "config_gen.py")


def test_defaults_are_valid():
    cfg = config_gen._defaults()
    assert config_gen.validate_config(cfg) == []


def test_reject_bool_as_int():
    cfg = config_gen._defaults()
    cfg["num_threads"] = True
    assert any("num_threads" in err for err in config_gen.validate_config(cfg))


def test_reject_int_below_min():
    cfg = config_gen._defaults()
    cfg["num_threads"] = 0
    assert any("minimum" in err for err in config_gen.validate_config(cfg))


def test_generate_contains_core_unbound_sections(monkeypatch, tmp_path):
    monkeypatch.setattr(config_gen, "STUB_ZONES_FILE", str(tmp_path / "stub_zones.json"))
    monkeypatch.setattr(config_gen, "OVERLAY_FILE", str(tmp_path / "unbound-overlay.conf"))
    monkeypatch.setattr(config_gen, "EXTRA_FILE", str(tmp_path / "unbound-extra.conf"))
    rendered = config_gen.generate_unbound_conf(config_gen._defaults())
    assert "server:" in rendered
    assert "remote-control:" in rendered
    assert 'root-hints: "/etc/unbound/root.hints"' in rendered
    assert 'auto-trust-anchor-file: "/var/lib/unbound/root.key"' in rendered
    assert 'include: "/etc/unbound/blocklist.conf"' in rendered
    assert 'include: "/etc/unbound/local_records.conf"' in rendered


def test_normalize_stub_zone_accepts_unbound_syntax():
    assert config_gen.normalize_stub_zone("Home.Lan.", " 192.168.1.1 ") == ("home.lan", "192.168.1.1")
    assert config_gen.normalize_stub_zone("home.lan", "192.168.1.1@5353") == ("home.lan", "192.168.1.1@5353")
    assert config_gen.normalize_stub_zone("178.168.192.in-addr.arpa", "fd00::1") == (
        "178.168.192.in-addr.arpa", "fd00::1")


def test_normalize_stub_zone_rejects_invalid_input():
    for name, addr in [
        ("home.lan", "192.168.1.1:53"),        # common typo: unbound wants @port
        ("home.lan", "router.home.lan"),       # stub-addr takes an IP, not a name
        ("home.lan", "192.168.1.1@99999"),
        ('home.lan"\n  access-control: 0.0.0.0/0 allow', "192.168.1.1"),
        ("home.lan", "192.168.1.1\n  access-control: 0.0.0.0/0 allow"),
    ]:
        try:
            config_gen.normalize_stub_zone(name, addr)
        except ValueError:
            continue
        raise AssertionError(f"accepted {name!r} {addr!r}")


def test_generate_skips_invalid_saved_stub_zone(monkeypatch, tmp_path):
    # Entries saved before validation existed must not keep the add-on from starting.
    stub = tmp_path / "stub_zones.json"
    stub.write_text('[{"name": "fritz.box", "addr": "192.168.178.1:53"},'
                    ' {"name": "home.lan", "addr": "192.168.1.1"}]')
    monkeypatch.setattr(config_gen, "STUB_ZONES_FILE", str(stub))
    monkeypatch.setattr(config_gen, "OVERLAY_FILE", str(tmp_path / "unbound-overlay.conf"))
    monkeypatch.setattr(config_gen, "EXTRA_FILE", str(tmp_path / "unbound-extra.conf"))
    rendered = config_gen.generate_unbound_conf(config_gen._defaults())
    assert "192.168.178.1:53" not in rendered
    assert 'name: "home.lan"' in rendered
    assert "stub-addr: 192.168.1.1" in rendered


def _render(monkeypatch, tmp_path, config=None, stubs=None, env_level=None):
    stub = tmp_path / "stub_zones.json"
    stub.write_text(__import__("json").dumps(stubs or []))
    monkeypatch.setattr(config_gen, "STUB_ZONES_FILE", str(stub))
    monkeypatch.setattr(config_gen, "OVERLAY_FILE", str(tmp_path / "unbound-overlay.conf"))
    monkeypatch.setattr(config_gen, "EXTRA_FILE", str(tmp_path / "unbound-extra.conf"))
    monkeypatch.setattr(config_gen, "QUERY_LOG_FILE", str(tmp_path / "unbound_queries.log"))
    if env_level is None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("LOG_LEVEL", env_level)
    cfg = config_gen._defaults()
    cfg.update(config or {})
    return config_gen.generate_unbound_conf(cfg)


def test_dot_local_is_local_by_default(monkeypatch, tmp_path):
    rendered = _render(monkeypatch, tmp_path)
    assert '    local-zone: "local." static' in rendered
    # The optional names are off by default.
    for name in ("home.arpa", "lan", "home"):
        assert f'local-zone: "{name}."' not in rendered


def test_dot_local_switch_off(monkeypatch, tmp_path):
    rendered = _render(monkeypatch, tmp_path, {"local_names_local": False})
    assert 'local-zone: "local."' not in rendered


def test_each_optional_local_name_on_and_off(monkeypatch, tmp_path):
    for key, name in (("local_names_home_arpa", "home.arpa"),
                      ("local_names_lan", "lan"),
                      ("local_names_home", "home")):
        on = _render(monkeypatch, tmp_path, {key: True})
        assert f'    local-zone: "{name}." static' in on
        # Only that name was added next to the default .local.
        assert on.count("static") == 2
        off = _render(monkeypatch, tmp_path, {key: False})
        assert f'local-zone: "{name}."' not in off


def test_stub_zone_below_local_name_stays_transparent(monkeypatch, tmp_path):
    stubs = [{"name": "corp.local", "addr": "192.0.2.53"},
             {"name": "branch.example", "addr": "192.0.2.54"},
             {"name": "x.lan", "addr": "192.0.2.55"}]
    rendered = _render(monkeypatch, tmp_path, {"local_names_lan": True}, stubs)
    assert '    local-zone: "local." static' in rendered
    assert '    local-zone: "corp.local." transparent' in rendered
    assert '    local-zone: "x.lan." transparent' in rendered
    # Zones outside the local names are left alone.
    assert 'local-zone: "branch.example."' not in rendered
    assert 'stub-addr: 192.0.2.53' in rendered


def test_stub_zone_for_the_local_name_itself_replaces_static(monkeypatch, tmp_path):
    rendered = _render(monkeypatch, tmp_path, stubs=[{"name": "local", "addr": "192.0.2.53"}])
    assert '    local-zone: "local." transparent' in rendered
    assert rendered.count('local-zone: "local."') == 1


def test_local_names_keys_are_valid_and_defaulted():
    cfg = config_gen._defaults()
    assert cfg["local_names_local"] is True
    assert cfg["local_names_home_arpa"] is False and cfg["local_names_lan"] is False
    assert cfg["local_names_home"] is False
    assert config_gen.validate_config(cfg) == []
    cfg["local_names_lan"] = "yes"
    assert any("local_names_lan" in e for e in config_gen.validate_config(cfg))


def test_log_level_decides_verbosity(monkeypatch, tmp_path):
    expected = {"fatal": 0, "error": 0, "warning": 0, "notice": 1, "info": 1, "debug": 2, "trace": 4}
    for level, verbosity in expected.items():
        rendered = _render(monkeypatch, tmp_path, {"verbosity": 3}, env_level=level)
        assert f"    verbosity: {verbosity}\n" in rendered, level
    # Unset or unknown: info, which is what the app did before (verbosity 1).
    assert "    verbosity: 1\n" in _render(monkeypatch, tmp_path)
    assert "    verbosity: 1\n" in _render(monkeypatch, tmp_path, env_level="loud")


def test_python_log_level_mapping(monkeypatch):
    for level, name in (("fatal", "CRITICAL"), ("error", "ERROR"), ("warning", "WARNING"),
                        ("notice", "INFO"), ("info", "INFO"), ("debug", "DEBUG"), ("trace", "DEBUG")):
        monkeypatch.setenv("LOG_LEVEL", level)
        assert config_gen.python_log_level() == name
    # The one-shot helpers called by run.sh stay at WARNING at the default level.
    monkeypatch.setenv("LOG_LEVEL", "info")
    assert config_gen.python_log_level(helper=True) == "WARNING"
    monkeypatch.setenv("LOG_LEVEL", "debug")
    assert config_gen.python_log_level(helper=True) == "DEBUG"
    monkeypatch.setenv("LOG_LEVEL", "error")
    assert config_gen.python_log_level(helper=True) == "ERROR"


def test_load_config_shows_effective_verbosity(monkeypatch, tmp_path):
    saved = tmp_path / "config.json"
    saved.write_text('{"verbosity": 3, "forward_tls": true}')
    monkeypatch.setattr(config_gen, "CONFIG_FILE", str(saved))
    monkeypatch.setenv("LOG_LEVEL", "warning")
    cfg = config_gen.load_config()
    assert cfg["verbosity"] == 0 and cfg["forward_tls"] is True


def test_log_time_is_iso_without_log_file_and_unix_with_it(monkeypatch, tmp_path):
    plain = _render(monkeypatch, tmp_path)
    assert "    log-time-ascii: yes\n" in plain and "    log-time-iso: yes\n" in plain
    assert '    logfile: ""\n' in plain
    # With the query log the file keeps Unix timestamps: the query log parser needs them.
    queries = _render(monkeypatch, tmp_path, {"log_queries": True})
    assert "log-time-ascii" not in queries and "log-time-iso" not in queries
    assert f'logfile: "{tmp_path}/unbound_queries.log"' in queries


def test_default_log_section_only_gains_the_time_lines(monkeypatch, tmp_path):
    rendered = _render(monkeypatch, tmp_path)
    section = rendered[rendered.index("    # Log settings"):rendered.index("    # Names that stay local")]
    assert [l for l in section.splitlines() if "log-time" not in l and l.strip()] == [
        "    # Log settings",
        "    verbosity: 1",
        '    logfile: ""',
        "    log-queries: no",
        "    log-replies: no",
        "    log-servfail: yes",
    ]
