from conftest import WEB_DIR, load_module

config_gen = load_module("config_gen", WEB_DIR / "config_gen.py")

QUAD9 = ["9.9.9.9@853#dns.quad9.net", "149.112.112.112@853#dns.quad9.net"]


def render(monkeypatch, tmp_path, **settings):
    for name in ("STUB_ZONES_FILE", "OVERLAY_FILE", "EXTRA_FILE"):
        monkeypatch.setattr(config_gen, name, str(tmp_path / name))
    cfg = config_gen._defaults()
    cfg.update(settings)
    assert config_gen.validate_config(cfg) == []
    return config_gen.generate_unbound_conf(cfg)


def test_default_stays_recursive(monkeypatch, tmp_path):
    conf = render(monkeypatch, tmp_path)
    assert "forward-zone:" not in conf
    # Needed from the start so that DoT can be switched on by a reload.
    assert 'tls-cert-bundle: "/etc/ssl/cert.pem"' in conf


def test_strict_dot(monkeypatch, tmp_path):
    conf = render(monkeypatch, tmp_path, forward_servers=QUAD9, forward_tls=True)
    assert "forward-first: no" in conf
    assert "forward-tls-upstream: yes" in conf
    assert 'tls-cert-bundle: "/etc/ssl/cert.pem"' in conf
    assert all(f"forward-addr: {server}" in conf for server in QUAD9)


def test_hybrid_dot(monkeypatch, tmp_path):
    conf = render(monkeypatch, tmp_path, forward_servers=QUAD9, forward_tls=True, forward_first=True)
    assert "forward-first: yes" in conf


def test_forward_first_must_be_bool():
    cfg = config_gen._defaults()
    cfg["forward_first"] = "yes"
    assert any("forward_first" in err for err in config_gen.validate_config(cfg))
