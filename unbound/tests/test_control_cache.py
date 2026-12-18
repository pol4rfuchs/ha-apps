import threading
import time

from conftest import WEB_DIR, install_flask_stub, load_module

install_flask_stub()
app_module = load_module("app", WEB_DIR / "app.py")


def _fake_control(calls, delay=0.0, ok=True):
    def fake(cmd, retries=0):
        calls.append(list(cmd))
        time.sleep(delay)
        return ("out-%d" % len(calls), ok)
    return fake


def test_parallel_requests_share_one_process(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "run_unbound_control", _fake_control(calls, delay=0.2))
    app_module._control_cache.clear()
    results = []
    threads = [threading.Thread(target=lambda: results.append(
        app_module.run_unbound_control_cached(["stats_noreset"]))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert results == [("out-1", True)] * 6


def test_cached_result_expires(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "run_unbound_control", _fake_control(calls))
    monkeypatch.setitem(app_module._CONTROL_CACHE_TTL, "stats_noreset", 0.05)
    app_module._control_cache.clear()
    app_module.run_unbound_control_cached(["stats_noreset"])
    app_module.run_unbound_control_cached(["stats_noreset"])
    assert len(calls) == 1
    time.sleep(0.08)
    # Expired: the old result is returned at once and refreshed in the background.
    assert app_module.run_unbound_control_cached(["stats_noreset"]) == ("out-1", True)
    deadline = time.time() + 2
    while len(calls) < 2 and time.time() < deadline:
        time.sleep(0.01)
    assert len(calls) == 2
    time.sleep(0.05)
    assert app_module.run_unbound_control_cached(["stats_noreset"]) == ("out-2", True)


def test_expired_result_does_not_block_while_unbound_is_slow(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "run_unbound_control", _fake_control(calls, delay=0.3))
    monkeypatch.setitem(app_module._CONTROL_CACHE_TTL, "dump_infra", 0.01)
    app_module._control_cache.clear()
    app_module.run_unbound_control_cached(["dump_infra"])  # first call has to wait
    time.sleep(0.05)
    started = time.monotonic()
    results = [app_module.run_unbound_control_cached(["dump_infra"]) for _ in range(5)]
    assert time.monotonic() - started < 0.1
    assert results == [("out-1", True)] * 5
    time.sleep(0.5)
    assert len(calls) == 2  # one background refresh, not five


def test_too_old_result_is_not_served(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "run_unbound_control", _fake_control(calls))
    monkeypatch.setitem(app_module._CONTROL_CACHE_TTL, "stats_noreset", 0.01)
    monkeypatch.setattr(app_module, "_CONTROL_STALE_MAX", 0.05)
    app_module._control_cache.clear()
    app_module.run_unbound_control_cached(["stats_noreset"])
    time.sleep(0.1)
    assert app_module.run_unbound_control_cached(["stats_noreset"]) == ("out-2", True)


def test_commands_are_cached_separately_and_failures_briefly(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "run_unbound_control", _fake_control(calls, ok=False))
    app_module._control_cache.clear()
    assert app_module.run_unbound_control_cached(["dump_infra"])[1] is False
    assert app_module.run_unbound_control_cached(["dump_infra"])[1] is False
    app_module.run_unbound_control_cached(["stats_noreset"])
    assert [c[0] for c in calls] == ["dump_infra", "stats_noreset"]


def test_changing_commands_clear_the_cache(monkeypatch):
    monkeypatch.undo()
    app_module._control_cache["dump_infra"] = (time.monotonic() + 100, "old", True, time.monotonic())
    # The real run_unbound_control is used; the binary is missing here, which is a normal failure.
    app_module.run_unbound_control(["reload"])
    assert app_module._control_cache["dump_infra"][0] == 0.0  # expired, old value kept
