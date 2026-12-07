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
