import asyncio
import json

import pytest
from fastapi import HTTPException

from conftest import FakeCore, make_transport
from storybook.collectors.core_ws import CoreWebSocket
from storybook.engines import baseline, capability, docs, normalize, onboarding
from storybook.security.allowlist import ForbiddenRequest
from storybook.storage import db
from storybook import api


def scalar(db_path, sql, args=()):
    conn = db.connect(db_path)
    try:
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


async def with_core(fn, errors=None):
    core = FakeCore()
    core.errors = errors or {}
    await core.start()
    try:
        return await fn(core)
    finally:
        await core.stop()


def test_probe_matrix_maps_statuses(db_path, run):
    async def go(core):
        transport = make_transport(core)
        results = await capability.run_probes(transport)
        await transport.aclose()
        return results

    results = run(with_core(go, {"config/device_registry/list": "unauthorized",
                                 "config/label_registry/list": "unknown_command"}))
    by = {(r.source, r.capability): r.status for r in results}
    assert by[("supervisor", "info")] == "supported"
    assert by[("supervisor", "app_list")] == "permission_denied"
    assert by[("supervisor", "backup_list")] == "permission_denied"
    assert by[("core_rest", "config")] == "supported"
    assert by[("core_ws", "entity_registry")] == "supported"
    assert by[("core_ws", "device_registry")] == "permission_denied"
    assert by[("core_ws", "label_registry")] == "unsupported"

    capability.save_probes(db_path, results)
    matrix = capability.load_matrix(db_path)
    assert matrix["counts"]["permission_denied"] >= 3
    # denied capabilities stay in the denominator: coverage is below 100
    assert matrix["coverage_percent"] < 100


def test_a_rescan_refreshes_the_capability_matrix(db_path, run):
    """Found on the TestPi4: the matrix still showed the state of the first setup ten days later."""
    from conftest import http_handler
    from storybook.engines import onboarding, rescan

    async def go(core):
        first = make_transport(core)
        await onboarding.run(first, db_path, privacy_ack=True)
        before = {(c["source"], c["capability"]): c["status"] for c in capability.load_matrix(db_path)["capabilities"]}
        allowed = make_transport(core, http_handler(denied=("/backups",)))
        await rescan.rescan(allowed, db_path, "manual", min_interval=0)
        after = {(c["source"], c["capability"]): c["status"] for c in capability.load_matrix(db_path)["capabilities"]}
        await first.aclose()
        await allowed.aclose()
        return before, after

    before, after = run(with_core(go))
    assert before[("supervisor", "app_list")] == "permission_denied" and after[("supervisor", "app_list")] == "supported"
    assert after[("supervisor", "backup_list")] == "permission_denied"


def test_probe_without_core_reports_unavailable(run):
    async def go():
        from storybook.security.allowlist import ReadOnlyTransport
        import httpx
        transport = ReadOnlyTransport(token="t", base_url="http://127.0.0.1:1", timeout=1,
                                      http_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
        return await capability.run_probes(transport)

    results = run(go())
    assert {r.status for r in results if r.source == "core_ws"} == {"unavailable"}


def test_ws_write_command_never_sent(run):
    async def go(core):
        transport = make_transport(core)
        async with CoreWebSocket(transport) as ws:
            with pytest.raises(ForbiddenRequest):
                await ws.command("call_service", domain="light", service="turn_on")
            await ws.command("get_config")
        return core.received

    received = run(with_core(go))
    assert [m["type"] for m in received] == ["get_config"]


def test_baseline_is_idempotent_and_redacted(db_path, run):
    async def go(core):
        transport = make_transport(core)
        first = await baseline.collect(transport, db_path)
        second = await baseline.collect(transport, db_path)
        return first, second

    first, second = run(with_core(go))
    assert set(first.values()) == {"completed"}
    assert set(second.values()) == {"skipped"}
    assert scalar(db_path, "SELECT COUNT(*) FROM snapshots WHERE kind='baseline' AND status='completed'") == 8
    assert scalar(db_path, "SELECT COUNT(*) FROM changes") == 0
    # sensitive entities are excluded and only counted
    assert scalar(db_path, "SELECT COUNT(*) FROM inventory_objects WHERE kind='entity'") == 1
    assert json.loads(scalar(db_path, "SELECT value_redacted_json FROM settings WHERE key='counts:entity'")) == {"excluded_sensitive": 2}
    # canaries never reach SQLite
    conn = db.connect(db_path)
    dump = " ".join(r[0] for r in conn.execute("SELECT redacted_json FROM inventory_versions"))
    dump += " ".join(str(r[0]) for r in conn.execute("SELECT display_name FROM inventory_objects"))
    conn.close()
    for canary in ("SN-CANARY-123", "aa:bb:cc:dd:ee:ff", "SECRET-ID-CANARY", "hunter2", "192.168.1.5", "HOME-CANARY"):
        assert canary not in dump


def test_denied_domain_keeps_data_and_creates_no_delete(db_path, run):
    async def good(core):
        return await baseline.collect(make_transport(core), db_path)

    run(with_core(good))
    before = scalar(db_path, "SELECT COUNT(*) FROM inventory_objects WHERE kind='device'")

    async def denied(core):
        return await baseline.collect(make_transport(core), db_path, kind="manual")

    outcome = run(with_core(denied, {"config/device_registry/list": "unauthorized"}))
    assert outcome["device"] == "permission_denied"
    assert scalar(db_path, "SELECT COUNT(*) FROM inventory_objects WHERE kind='device' AND deleted_at IS NULL") == before
    assert scalar(db_path, "SELECT COUNT(*) FROM changes WHERE type='removed'") == 0
    assert scalar(db_path, "SELECT COUNT(*) FROM snapshots WHERE domain='device' AND status='failed'") == 1


def test_notes_survive_regeneration_and_locking(db_path, run):
    async def go(core):
        return await baseline.collect(make_transport(core), db_path)

    run(with_core(go))
    docs.generate(db_path)
    doc_id = scalar(db_path, "SELECT id FROM documents WHERE slug='device-dev1'")
    etag = scalar(db_path, "SELECT updated_at FROM documents WHERE id=?", (doc_id,))
    new_etag = api._save_notes(db_path, doc_id, "my **notes**\n\n\u00e4 \u00f6 \u00fc", etag)
    before = scalar(db_path, "SELECT user_markdown FROM documents WHERE id=?", (doc_id,)).encode()
    docs.generate(db_path)
    docs.generate(db_path)
    after = scalar(db_path, "SELECT user_markdown FROM documents WHERE id=?", (doc_id,)).encode()
    assert before == after
    assert scalar(db_path, "SELECT COUNT(*) FROM documents") == 3  # system + 2 devices, no duplicates
    with pytest.raises(HTTPException) as err:
        api._save_notes(db_path, doc_id, "stale write", etag)
    assert err.value.status_code == 409
    assert api._save_notes(db_path, doc_id, "fresh write", new_etag)
    generated = scalar(db_path, "SELECT generated_markdown FROM documents WHERE id=?", (doc_id,))
    assert "SN-CANARY" not in generated and "Acme" in generated


def test_onboarding_flow_and_resume(db_path, run):
    async def go(core):
        transport = make_transport(core)
        needs_ack = await onboarding.run(transport, db_path, privacy_ack=False)
        done = await onboarding.run(transport, db_path, privacy_ack=True)
        again = await onboarding.run(transport, db_path, privacy_ack=True)
        return needs_ack, done, again

    needs_ack, done, again = run(with_core(go))
    assert needs_ack["failure_code"] == "privacy_ack_required"
    assert done["state"] == "ready"
    assert again["state"] == "ready"
    assert scalar(db_path, "SELECT COUNT(*) FROM snapshots WHERE kind='baseline' AND status='completed'") == 8
    assert scalar(db_path, "SELECT COUNT(*) FROM documents") == 3


def test_onboarding_partial_ready_when_one_domain_denied(db_path, run):
    async def go(core):
        return await onboarding.run(make_transport(core), db_path, privacy_ack=True)

    result = run(with_core(go, {"config/entity_registry/list": "unauthorized"}))
    assert result["state"] == "partial_ready"
    assert "entity" in result["failure_code"]


def test_onboarding_without_core_is_retryable(db_path, run):
    async def go():
        from storybook.security.allowlist import ReadOnlyTransport
        import httpx
        transport = ReadOnlyTransport(token="t", base_url="http://127.0.0.1:1", timeout=1,
                                      http_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
        return await onboarding.run(transport, db_path, privacy_ack=True)

    assert run(go())["state"] == "failed_retryable"


def test_redaction_and_schema_guard():
    assert "hunter2" not in normalize.redact_text("password=hunter2")
    assert normalize.redact_text("Bearer abc.def.ghi") == "[redacted]"
    with pytest.raises(normalize.SchemaIncompatible):
        normalize.normalize_devices({"not": "a list"})


def test_api_guard_and_csrf(tmp_path):
    from fastapi.testclient import TestClient
    from storybook import main

    with TestClient(main.app, client=("172.30.32.2", 5000)) as client:
        assert client.get("/api/v1/health").json()["status"] == "ok"
        assert client.post("/api/v1/onboarding/advance", json={"privacy_ack": False}).status_code == 403
        reply = client.post("/api/v1/onboarding/advance", json={"privacy_ack": False},
                            headers={"X-Storybook-Request": "1"})
        assert reply.status_code == 200 and reply.json()["failure_code"] == "privacy_ack_required"
    with TestClient(main.app, client=("10.0.0.9", 5000)) as outsider:
        assert outsider.get("/api/v1/health").status_code == 403
