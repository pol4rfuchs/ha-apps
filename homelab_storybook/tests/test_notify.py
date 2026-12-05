import asyncio
import json
import logging
import ssl
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import HTTPException

from conftest import FakeCore
from storybook import api_ops
from storybook.engines import notify, onboarding, rescan
from storybook.storage import db
from test_sprint_d import q, request_for, run_env

CFG = notify.NtfyConfig(True, "https://ntfy.example.org", "storybook-test", "TOKENCANARY")
PUBLIC = ["93.184.216.34"]


def publisher(cfg, handler, ips=PUBLIC):
    async def resolver(host, port):
        return list(ips)
    return notify.Publisher(cfg, resolver=resolver, transport=httpx.MockTransport(handler))


def rules_on(db_path, **extra):
    notify.save_rules(db_path, {"events": {"critical": True, "change": True, "info": True}, **extra})


def test_disabled_sends_nothing_and_writes_nothing(db_path, run):
    off = notify.NtfyConfig(False, "https://ntfy.example.org", "t", "tok")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200)

    pub = publisher(off, handler)
    assert notify.enqueue(db_path, "critical", "x", "y", "k", config=off) == "disabled"
    assert q(db_path, "SELECT COUNT(*) FROM notifications_outbox") == [(0,)]
    assert run(notify.flush(db_path, pub)) == {"sent": 0, "retry": 0, "failed": 0, "expired": 0, "suppressed": 0}
    with pytest.raises(RuntimeError):
        run(pub.send("a", "b"))
    assert calls == []  # zero publish requests without opt-in


@pytest.mark.parametrize("url,topic,code", [
    ("http://ntfy.example.org", "t", "https_required"),
    ("https://user:pw@ntfy.example.org", "t", "invalid_url"),
    ("https://ntfy.example.org/?x=1", "t", "invalid_url"),
    ("https://ntfy.example.org/#frag", "t", "invalid_url"),
    ("https://localhost", "t", "blocked_host"),
    ("https://supervisor", "t", "blocked_host"),
    ("https://homeassistant", "t", "blocked_host"),
    ("https://127.0.0.1", "t", "blocked_address"),
    ("https://169.254.169.254", "t", "blocked_address"),
    ("https://172.30.32.1", "t", "blocked_address"),
    ("https://[::1]", "t", "blocked_address"),
    ("https://ntfy.example.org", "bad topic!", "invalid_topic"),
    ("https://ntfy.example.org", "../x", "invalid_topic"),
    ("https://ntfy.example.org/a b", "t", "invalid_url"),
    ("", "t", "not_configured"),
])
def test_unsafe_targets_are_refused(url, topic, code):
    with pytest.raises(notify.InvalidTarget) as err:
        notify.validate_target(url, topic)
    assert str(err.value) == code


def test_lan_server_is_allowed_but_ha_network_is_not():
    assert notify.validate_target("https://192.168.1.20:8443/ntfy", "alerts") == ("192.168.1.20", 8443, "/ntfy", "alerts")
    assert notify.validate_target("https://ntfy.lan", "alerts")[0] == "ntfy.lan"


def test_message_shape_pinning_and_no_secret_leak(db_path, run, caplog):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200)

    rules_on(db_path)
    caplog.set_level(logging.DEBUG)
    assert notify.enqueue(db_path, "change", "Storybook: 3 changes", "3 inventory changes in scan #4 token=abc123 10.0.0.5", "run4", config=CFG) == "queued"
    result = run(notify.flush(db_path, publisher(CFG, handler)))
    assert result["sent"] == 1 and len(seen) == 1
    request = seen[0]
    assert request.url.host == PUBLIC[0] and request.url.path == "/storybook-test"  # connects to the validated IP
    assert request.headers["Host"] == "ntfy.example.org" and request.extensions["sni_hostname"] == "ntfy.example.org"
    assert request.headers["Authorization"] == "Bearer TOKENCANARY"
    body = request.content.decode()
    assert "abc123" not in body and "10.0.0.5" not in body  # redacted even inside generated text
    dump = json.dumps(q(db_path, "SELECT * FROM notifications_outbox")) + json.dumps(notify.history(db_path)) + json.dumps(notify.public_config(CFG))
    assert "TOKENCANARY" not in dump and "TOKENCANARY" not in caplog.text
    assert notify.public_config(CFG)["token_set"] is True and notify.public_config(CFG)["server"] == "https://ntfy.example.org"
    with_path = notify.NtfyConfig(True, "https://ntfy.example.org:8443/secretprefix", "storybook-test", "tok")
    assert notify.public_config(with_path)["server"] == "https://ntfy.example.org:8443"  # the path is not shown


def test_dns_rebinding_to_private_address_is_blocked(db_path, run):
    seen = []
    rules_on(db_path)
    notify.enqueue(db_path, "info", "t", "m", "k", config=CFG)
    result = run(notify.flush(db_path, publisher(CFG, lambda r: seen.append(r) or httpx.Response(200), ips=["127.0.0.1"])))
    assert result["failed"] == 1 and not seen
    assert q(db_path, "SELECT last_error FROM notifications_outbox") == [("blocked_address",)]
    # a mixed answer is refused as a whole
    mixed = run(publisher(CFG, lambda r: httpx.Response(200), ips=PUBLIC + ["172.30.32.2"]).send("a", "b"))
    assert (mixed.status, mixed.error) == ("failed", "blocked_address")  # one bad address in the answer refuses the whole answer


def test_redirects_are_never_followed(db_path, run):
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(302, headers={"Location": "https://evil.example/steal"})

    rules_on(db_path)
    notify.enqueue(db_path, "info", "t", "m", "k", config=CFG)
    result = run(notify.flush(db_path, publisher(CFG, handler)))
    assert result["failed"] == 1 and len(seen) == 1
    assert q(db_path, "SELECT last_error FROM notifications_outbox") == [("redirect_refused",)]


def test_failure_modes_retry_and_stop(db_path, run):
    base = datetime.now(timezone.utc)
    rules_on(db_path)
    notify.enqueue(db_path, "info", "t", "m", "k", config=CFG)
    count = {"n": 0}

    def handler(request):
        count["n"] += 1
        return httpx.Response(503)

    pub = publisher(CFG, handler)
    for step in range(4):
        run(notify.flush(db_path, pub, now=base + timedelta(hours=2 * (step + 1))))
    assert count["n"] == 3  # never more than three attempts, no retry storm
    assert q(db_path, "SELECT status, attempts, last_error FROM notifications_outbox") == [("failed", 3, "max_attempts:http_503")]


def test_rate_limit_auth_timeout_and_tls(db_path, run):
    base = datetime.now(timezone.utc)
    rules_on(db_path)

    def one(handler, key):
        notify.enqueue(db_path, "info", "t", "m", key, config=CFG)
        run(notify.flush(db_path, publisher(CFG, handler), now=base + timedelta(seconds=30)))
        return q(db_path, "SELECT status, attempts, last_error, next_attempt_at FROM notifications_outbox WHERE event_key LIKE ?", (f"info:{key}:%",))[0]

    status, attempts, error, wait = one(lambda r: httpx.Response(429, headers={"Retry-After": "1200"}), "a")
    assert (status, error) == ("pending", "rate_limited")
    assert datetime.strptime(wait, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) + timedelta(minutes=15)
    assert one(lambda r: httpx.Response(403), "b")[:3] == ("failed", 1, "auth")  # no retry for a refused token

    def boom(request):
        raise httpx.ConnectTimeout("slow")
    assert one(boom, "c")[:3] == ("pending", 1, "timeout")

    def bad_cert(request):
        error = httpx.ConnectError("certificate verify failed")
        error.__cause__ = ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED")
        raise error
    assert one(bad_cert, "d")[:3] == ("failed", 1, "tls_error")  # TLS errors are final: no downgrade, no retry


def test_dedup_cap_quiet_hours_and_rules(db_path):
    rules_on(db_path, daily_cap=3)
    now = datetime(2026, 11, 18, 23, 0, tzinfo=timezone.utc)
    assert notify.enqueue(db_path, "change", "t", "m", "same", config=CFG, now=now) == "queued"
    assert notify.enqueue(db_path, "change", "t", "m", "same", config=CFG, now=now + timedelta(minutes=5)) == "duplicate"
    assert notify.enqueue(db_path, "change", "t", "m", "other", config=CFG, now=now) == "queued"
    assert notify.enqueue(db_path, "info", "t", "m", "third", config=CFG, now=now) == "queued"
    assert notify.enqueue(db_path, "info", "t", "m", "fourth", config=CFG, now=now) == "cap"
    notify.save_rules(db_path, {"events": {"change": False, "critical": True, "info": False}})
    assert notify.enqueue(db_path, "change", "t", "m", "x", config=CFG) == "rule_off"
    notify.save_rules(db_path, {"events": {"change": True, "critical": True}, "min_severity": "critical"})
    assert notify.enqueue(db_path, "change", "t", "m", "y", config=CFG) == "filtered"


def test_quiet_hours_delay_everything_but_critical(db_path):
    rules_on(db_path, quiet_hours={"start": "22:00", "end": "07:00"})
    now = datetime(2026, 11, 18, 23, 30, tzinfo=timezone.utc)
    notify.enqueue(db_path, "change", "t", "m", "calm", config=CFG, now=now)
    notify.enqueue(db_path, "critical", "t", "m", "loud", config=CFG, now=now)
    rows = dict(q(db_path, "SELECT kind, next_attempt_at FROM notifications_outbox"))
    assert rows["change"] == "2026-11-19T07:00:00Z"
    assert rows["critical"] == "2026-11-18T23:30:00Z"
    with pytest.raises(ValueError):
        notify.save_rules(db_path, {"quiet_hours": {"start": "25:00", "end": "07:00"}})


def test_turning_notifications_off_suppresses_the_queue(db_path, run):
    rules_on(db_path)
    notify.enqueue(db_path, "info", "t", "m", "k", config=CFG)
    seen = []
    off = notify.NtfyConfig(False, CFG.url, CFG.topic, CFG.token)
    result = run(notify.flush(db_path, publisher(off, lambda r: seen.append(r) or httpx.Response(200))))
    assert result["suppressed"] == 1 and not seen


def test_test_endpoint_needs_option_and_confirmation(db_path, run, tmp_path):
    seen = []
    state = request_for(db_path, None)
    state.app.state.data_dir = tmp_path
    state.app.state.publisher = publisher(CFG, lambda r: seen.append(r) or httpx.Response(200))
    try:
        notify.configure(notify.NtfyConfig(False, CFG.url, CFG.topic, ""))
        with pytest.raises(HTTPException) as err:
            run(api_ops.notifications_test(state, api_ops.TestIn(confirm=True)))
        assert err.value.detail == "notifications_disabled"
        notify.configure(CFG)
        with pytest.raises(HTTPException) as err:
            run(api_ops.notifications_test(state, api_ops.TestIn(confirm=False)))
        assert err.value.detail == "confirm_required" and not seen
        assert run(api_ops.notifications_test(state, api_ops.TestIn(confirm=True)))["status"] == "sent" and len(seen) == 1
        config = run(api_ops.notifications_config(state))
        assert "TOKENCANARY" not in json.dumps(config)
    finally:
        notify.configure(notify.NtfyConfig())


def test_scan_events_carry_counts_only_and_failures_escalate(db_path, run):
    async def scenario(env, transport):
        notify.configure(CFG)
        rules_on(db_path)
        env.core.devices[0]["name_by_user"] = "Lamp CANARYNAME 192.168.7.7"
        await rescan.rescan(transport, db_path, "manual", min_interval=0)

    try:
        run(run_env(db_path, scenario))
    finally:
        notify.configure(notify.NtfyConfig())
    rows = q(db_path, "SELECT kind, safe_payload_json FROM notifications_outbox")
    assert [r[0] for r in rows] == ["change"]
    assert "CANARYNAME" not in rows[0][1] and "192.168.7.7" not in rows[0][1] and "1 inventory change" in rows[0][1]
    for run_id in (101, 102, 103):  # three failed scans in a row
        conn = db.connect(db_path)
        conn.execute("INSERT INTO collection_runs(id, reason, state, started_at) VALUES (?, 'scheduled', 'failed', '2026-01-01T00:00:00Z')", (run_id,))
        conn.close()
    try:
        notify.configure(CFG)
        notify.after_scan(db_path, 103)
    finally:
        notify.configure(notify.NtfyConfig())
    critical = q(db_path, "SELECT safe_payload_json FROM notifications_outbox WHERE kind='critical'")
    assert len(critical) == 1 and "keep failing" in critical[0][0]
