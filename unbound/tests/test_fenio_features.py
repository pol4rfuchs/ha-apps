from conftest import WEB_DIR, install_flask_stub, load_module

install_flask_stub()
app_module = load_module("app", WEB_DIR / "app.py")


def test_wildcard_lines_are_blocked():
    assert app_module.parse_blocklist_line("*.ads.example.com") == "ads.example.com"
    assert app_module.parse_blocklist_line("0.0.0.0 *.ads.example.com") is None


def test_total_domain_limit_skips_the_list_that_exceeds_it(monkeypatch, tmp_path):
    conf = tmp_path / "blocklist.conf"
    monkeypatch.setattr(app_module, "BLOCKLIST_CONF", str(conf))
    monkeypatch.setattr(app_module, "BLOCKLIST_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(app_module, "load_blocklists", lambda: ["http://l.test/a", "http://l.test/b"])
    monkeypatch.setattr(app_module, "load_whitelist", lambda: [])
    monkeypatch.setattr(app_module, "load_blocklist_status", lambda: {})
    monkeypatch.setattr(app_module, "save_blocklist_status", lambda status: None)
    monkeypatch.setattr(app_module, "blocklist_limits", lambda: (1000, 2, 30))
    texts = {"http://l.test/a": "a.example.com\nb.example.com\n", "http://l.test/b": "c.example.com\n"}
    monkeypatch.setattr(app_module, "fetch_blocklist", lambda url: (texts[url], None))

    count, errors = app_module.write_blocklist_conf()

    assert count == 2
    assert [e["url"] for e in errors] == ["http://l.test/b"]


def test_acme_exception_only_for_address_records(monkeypatch, tmp_path):
    conf = tmp_path / "local_records.conf"
    monkeypatch.setattr(app_module, "LOCAL_RECORDS_CONF", str(conf))
    app_module.write_local_records_conf([
        {"hostname": "nas.example.com", "type": "A", "value": "192.168.1.5", "allow_acme_challenge": True},
        {"hostname": "www.example.com", "type": "CNAME", "value": "nas.example.com", "allow_acme_challenge": True},
        {"hostname": "tv.example.com", "type": "A", "value": "192.168.1.6"},
    ])
    text = conf.read_text(encoding="utf-8")
    assert 'local-zone: "_acme-challenge.nas.example.com." transparent' in text
    assert text.count("_acme-challenge") == 1


def test_import_check_rejects_bad_input_and_keeps_good():
    good = {"format": "ha-unbound-settings", "version": 1, "config": {"forward_first": True, "unknown": 1},
            "blocklists": ["https://lists.example.com/a"], "whitelist": ["OK.example.com"],
            "local_records": [], "stub_zones": [{"name": "home.lan", "addr": "192.168.1.1"}]}
    settings, error = app_module.check_settings_import(good)
    assert error is None
    assert settings["config"]["forward_first"] is True and "unknown" not in settings["config"]
    assert settings["whitelist"] == ["ok.example.com"]
    for key, bad in [("format", "x"), ("config", {"num_threads": 99}), ("blocklists", ["file:///etc/passwd"]),
                     ("whitelist", ["a b"]), ("local_records", [{"hostname": "x", "value": "nope"}]),
                     ("stub_zones", [{"name": "home.lan", "addr": "1.1.1.1\n x: y"}])]:
        assert app_module.check_settings_import(dict(good, **{key: bad}))[1], key


def test_failed_import_restores_previous_files(monkeypatch, tmp_path):
    paths = {name: tmp_path / name.lower() for name in (
        "BLOCKLISTS_FILE", "BLOCKLIST_STATUS_FILE", "WHITELIST_FILE", "LOCAL_RECORDS_FILE",
        "STUB_ZONES_FILE", "BLOCKLIST_CONF", "LOCAL_RECORDS_CONF", "UNBOUND_CONF")}
    for name, path in paths.items():
        monkeypatch.setattr(app_module, name, str(path))
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(app_module.config_gen, "CONFIG_FILE", str(config_file))
    config_file.write_text('{"forward_first": false}')
    paths["WHITELIST_FILE"].write_text('["old.example.com"]')
    monkeypatch.setattr(app_module, "apply_reload_pipeline", lambda *a, **k: ({}, 200))
    monkeypatch.setattr(app_module.config_gen, "apply_config",
                        lambda config: {"ok": False, "message": "Config check failed"})

    result = app_module.import_settings({
        "config": {"forward_first": True}, "blocklists": [], "whitelist": ["new.example.com"],
        "local_records": [], "stub_zones": []})

    assert result["ok"] is False
    assert paths["WHITELIST_FILE"].read_text() == '["old.example.com"]'
    assert config_file.read_text() == '{"forward_first": false}'
    assert not paths["STUB_ZONES_FILE"].exists()
