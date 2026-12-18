from conftest import WEB_DIR, install_flask_stub, load_module

install_flask_stub()
app_module = load_module("app", WEB_DIR / "app.py")

QUAD9 = ["9.9.9.9@853#dns.quad9.net", "149.112.112.112@853#dns.quad9.net"]
OK = (
    "9.9.9.9@853 . ttl 899 ping 4 var 36 rtt 148 rto 148 tA 0 tAAAA 0 tother 0 ednsknown 0\n"
    "149.112.112.112@853 . ttl 899 ping 3 var 46 rtt 187 rto 187 tA 0 tAAAA 0 tother 0 ednsknown 0\n"
)
DOWN = (
    "188.165.235.157 gnu.org. ttl 853 ping 3 var 78 rtt 315 rto 315 tA 0 tAAAA 0 tother 0\n"
    "9.9.9.9@853 . ttl 828 ping 4 var 36 rtt 148 rto 18944 tA 3 tAAAA 0 tother 3\n"
    "149.112.112.112@853 . ttl 828 ping 3 var 46 rtt 187 rto 23936 tA 3 tAAAA 0 tother 3\n"
)


def test_parse_infra_healthy():
    servers, others = app_module.parse_infra(OK, QUAD9)
    assert [s["ok"] for s in servers] == [True, True]
    assert servers[0]["rtt_ms"] == 148 and others == 0


def test_parse_infra_fallback():
    servers, others = app_module.parse_infra(DOWN, QUAD9)
    assert [s["ok"] for s in servers] == [False, False]
    assert others == 1


def test_parse_infra_unused_server():
    servers, others = app_module.parse_infra("", QUAD9)
    assert [s["ok"] for s in servers] == [None, None] and others == 0


# Invented data: public Quad9 addresses and documentation addresses (192.0.2.0/24).
SLOW = (
    "9.9.9.9@853 . ttl 800 ping 4 var 36 rtt 148 rto 148 tA 0 tAAAA 1 tother 0 ednsknown 0\n"
    "149.112.112.112@853 . ttl 800 ping 3 var 46 rtt 187 rto 187 tA 0 tAAAA 0 tother 0 ednsknown 0\n"
)
ONE_DOWN = (
    "9.9.9.9@853 . ttl 800 ping 4 var 36 rtt 148 rto 148 tA 0 tAAAA 0 tother 0 ednsknown 0\n"
    "149.112.112.112@853 . ttl 800 ping 3 var 46 rtt 187 rto 30000 tA 3 tAAAA 3 tother 3 ednsknown 0\n"
)


def test_timeout_of_one_class_is_slow_not_down():
    servers, others = app_module.parse_infra(SLOW, QUAD9)
    assert [s["state"] for s in servers] == ["slow", "up"]
    assert [s["ok"] for s in servers] == [True, True]
    assert servers[0]["timeouts"] == 1 and others == 0


def test_high_rto_is_down_and_other_server_still_up():
    servers, _ = app_module.parse_infra(ONE_DOWN, QUAD9)
    assert [s["state"] for s in servers] == ["up", "down"]
    assert [s["ok"] for s in servers] == [True, False]


def test_threshold_is_the_rto_limit():
    below = "9.9.9.9@853 . ttl 800 ping 4 var 36 rtt 148 rto %d tA 3 tAAAA 3 tother 3\n"
    servers, _ = app_module.parse_infra(below % (app_module._RTO_DOWN_MS - 1), QUAD9[:1])
    assert servers[0]["state"] == "slow"
    servers, _ = app_module.parse_infra(below % app_module._RTO_DOWN_MS, QUAD9[:1])
    assert servers[0]["state"] == "down"


def test_expired_entry_with_high_rto_is_down():
    text = ("9.9.9.9@853 . expired rto 40000\n"
            "149.112.112.112@853 . expired rto 200\n")
    servers, others = app_module.parse_infra(text, QUAD9)
    assert [s["state"] for s in servers] == ["down", None]
    assert [s["ok"] for s in servers] == [False, None] and others == 0


def test_two_lines_for_one_server_do_not_overwrite_each_other():
    good = "9.9.9.9@853 . ttl 800 ping 4 var 36 rtt 148 rto 148 tA 0 tAAAA 0 tother 0\n"
    bad = "9.9.9.9@853 example.org. ttl 800 ping 4 var 36 rtt 148 rto 40000 tA 3 tAAAA 3 tother 3\n"
    for text in (good + bad, bad + good):
        servers, others = app_module.parse_infra(text, QUAD9[:1])
        assert servers[0]["state"] == "up" and servers[0]["rto_ms"] == 148 and others == 0


def test_stub_zone_address_is_not_a_fallback():
    text = OK + "192.0.2.53 corp.example. ttl 800 ping 1 var 5 rtt 6 rto 26 tA 0 tAAAA 0 tother 0\n"
    _, others = app_module.parse_infra(text, QUAD9)
    assert others == 1
    _, others = app_module.parse_infra(text, QUAD9, own_hosts=["192.0.2.53"])
    assert others == 0
    # Stub zone with its own port: ip@port in the infra cache.
    text = OK + "192.0.2.53@5353 corp.example. ttl 800 ping 1 var 5 rtt 6 rto 26 tA 0 tAAAA 0 tother 0\n"
    assert app_module.parse_infra(text, QUAD9, own_hosts=["192.0.2.53@5353"])[1] == 0


def test_root_server_in_hybrid_mode_is_a_fallback(monkeypatch):
    root = "198.41.0.4 . ttl 800 ping 20 var 10 rtt 60 rto 60 tA 0 tAAAA 0 tother 0\n"
    monkeypatch.setattr(app_module.config_gen, "load_config", lambda: {
        "forward_servers": QUAD9, "forward_first": True, "forward_tls": True})
    monkeypatch.setattr(app_module.config_gen, "load_stub_zones", lambda: [])
    monkeypatch.setattr(app_module, "run_unbound_control_cached", lambda cmd: (OK + root, True))
    status = app_module.upstream_status()
    assert status["fallback_recent"] is True and status["answering"] == 2
    assert status["mode"] == "hybrid" and status["fallback_servers"] == 1
    # Strict mode never resolves recursively.
    monkeypatch.setattr(app_module.config_gen, "load_config", lambda: {
        "forward_servers": QUAD9, "forward_first": False, "forward_tls": True})
    assert app_module.upstream_status()["fallback_recent"] is False


def test_stub_zone_address_alone_does_not_trigger_fallback(monkeypatch):
    stub = "192.0.2.53 corp.example. ttl 800 ping 1 var 5 rtt 6 rto 26 tA 0 tAAAA 0 tother 0\n"
    monkeypatch.setattr(app_module.config_gen, "load_config", lambda: {
        "forward_servers": QUAD9, "forward_first": True, "forward_tls": True})
    monkeypatch.setattr(app_module.config_gen, "load_stub_zones",
                        lambda: [("corp.example", "192.0.2.53")])
    monkeypatch.setattr(app_module, "run_unbound_control_cached", lambda cmd: (OK + stub, True))
    assert app_module.upstream_status()["fallback_recent"] is False


def test_log_text_never_blames_the_forward_servers_while_one_answers():
    with_answer = app_module.fallback_message({"answering": 1})
    assert "Forward servers not answering" not in with_answer
    assert "outside the forward list" in with_answer
    none = app_module.fallback_message({"answering": 0})
    assert none.startswith("No forward server answering")
