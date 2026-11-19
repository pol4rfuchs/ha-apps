import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from conftest import FakeCore, make_transport
from storybook import api
from storybook.engines import normalize, onboarding, rescan
from storybook.engines.rescan import RescanRefused, RescanScheduler
from storybook.security.allowlist import ForbiddenRequest, check_ws_command
from storybook.storage import db


def q(db_path, sql, args=()):
    conn = db.connect(db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


async def session(db_path, scenario, errors=None):
    core = FakeCore()
    core.errors = errors or {}
    await core.start()
    try:
        transport = make_transport(core)
        state = await onboarding.run(transport, db_path, privacy_ack=True)
        assert state["state"] == "ready"
        return await scenario(core, transport)
    finally:
        await core.stop()


def types(db_path):
    return {r[0] for r in q(db_path, "SELECT type FROM changes")}


def fake_request(db_path, transport):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(db_path=db_path, transport=transport)))


def test_change_types_are_classified(db_path, run):
    async def scenario(core, transport):
        core.devices[0]["name_by_user"] = "Lamp renamed"
        core.devices[0]["area_id"] = "kitchen"
        core.entities[0]["platform"] = "other_integration"
        core.entities[0]["disabled_by"] = "user"
        core.entities[0]["device_id"] = "dev2"
        core.entities.append({"entity_id": "light.new", "platform": "acme", "device_id": "dev1"})
        core.version = "2026.12.0"
        return await rescan.rescan(transport, db_path, "manual", min_interval=0)

    result = run(session(db_path, scenario))
    assert result["changes"] >= 6
    assert {"renamed", "moved_area", "integration_changed", "entity_disabled", "relationship_changed",
            "added", "version_changed"} <= types(db_path)
    assert {r[0] for r in q(db_path, "SELECT class FROM changes")} == {"inventory_change"}


def test_identical_rescan_creates_nothing(db_path, run):
    async def scenario(core, transport):
        versions = q(db_path, "SELECT COUNT(*) FROM inventory_versions")[0][0]
        for _ in range(3):  # also covers "reconnect": same data, no change, no new versions
            await rescan.rescan(transport, db_path, "manual", min_interval=0)
        return versions

    versions = run(session(db_path, scenario))
    assert q(db_path, "SELECT COUNT(*) FROM changes")[0][0] == 0
    assert q(db_path, "SELECT COUNT(*) FROM inventory_versions")[0][0] == versions


def test_removal_needs_confirmation_and_return_is_added(db_path, run):
    async def scenario(core, transport):
        gone = core.devices.pop(1)
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        after_one = (q(db_path, "SELECT COUNT(*) FROM changes WHERE type='removed'")[0][0],
                     q(db_path, "SELECT deleted_at FROM inventory_objects WHERE stable_key='ha:device:dev2'")[0][0])
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        core.devices.append(gone)
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        return after_one

    after_one = run(session(db_path, scenario))
    assert after_one == (0, None)  # one miss is not a removal
    assert q(db_path, "SELECT COUNT(*) FROM changes WHERE type='removed'")[0][0] == 1  # confirmed once, not repeated
    assert q(db_path, "SELECT COUNT(*) FROM changes WHERE type='added' AND stable_key='ha:device:dev2'")[0][0] == 1
    assert q(db_path, "SELECT deleted_at FROM inventory_objects WHERE stable_key='ha:device:dev2'")[0][0] is None


def test_removed_device_page_gets_banner(db_path, run):
    async def scenario(core, transport):
        core.devices.pop(1)
        for _ in range(2):
            await rescan.rescan(transport, db_path, "manual", min_interval=0)

    run(session(db_path, scenario))
    page = q(db_path, "SELECT generated_markdown FROM documents WHERE slug='device-dev2'")[0][0]
    assert "Removed from Home Assistant" in page


def test_denied_source_never_removes(db_path, run):
    async def scenario(core, transport):
        core.errors["config/device_registry/list"] = "unauthorized"
        core.devices.clear()
        for _ in range(4):
            await rescan.rescan(transport, db_path, "manual", min_interval=0)

    run(session(db_path, scenario))
    assert q(db_path, "SELECT COUNT(*) FROM changes")[0][0] == 0
    assert q(db_path, "SELECT COUNT(*) FROM inventory_objects WHERE kind='device' AND deleted_at IS NULL")[0][0] == 2
    assert q(db_path, "SELECT COUNT(*) FROM snapshots WHERE domain='device' AND status='failed'")[0][0] == 4


def test_secrets_never_reach_the_journal(db_path, run):
    async def scenario(core, transport):
        core.devices[0]["name_by_user"] = "Lamp token=abc123SECRET 10.1.2.3"
        await rescan.rescan(transport, db_path, "manual", min_interval=0)

    run(session(db_path, scenario))
    dump = json.dumps(q(db_path, "SELECT before_json, after_json FROM changes"))
    assert "abc123SECRET" not in dump and "10.1.2.3" not in dump
    assert "renamed" in types(db_path)


def test_time_travel_review_and_rate_limit(db_path, run):
    async def scenario(core, transport):
        request = fake_request(db_path, transport)
        core.devices[0]["name_by_user"] = "Lamp v2"
        first = await api.collect(request)  # first manual scan is allowed
        limited = await api.collect(request)  # second one within 15 minutes is not
        core.devices[0]["name_by_user"] = "Lamp v3"
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        runs = (await api.snapshots(request))["items"]
        newest, oldest = runs[0]["run_id"], runs[-1]["run_id"]
        full = await api.diff(request, oldest, newest)
        listing = await api.changes(request, cls="inventory_change", review_state="proposed")
        cid = listing["items"][0]["id"]
        await api.review_change(request, cid, api.ReviewBody(review_state="confirmed", comment="seen"))
        confirmed = await api.changes(request, review_state="confirmed")
        with pytest.raises(HTTPException):
            await api.diff(request, newest, oldest)
        with pytest.raises(HTTPException):
            await api.review_change(request, 9999, api.ReviewBody(review_state="ignored"))
        return first, limited, runs, full, confirmed

    first, limited, runs, full, confirmed = run(session(db_path, scenario))
    assert first["changes"] == 1
    assert limited.status_code == 429 and json.loads(limited.body)["detail"] == "rate_limited"
    assert len(runs) == 3  # baseline + two successful scans (the refused one created no run)
    assert full["counts"] == {"renamed": 2}
    assert full["note"].startswith("Only history since")
    assert confirmed["total"] == 1 and confirmed["items"][0]["comment"] == "seen"
    assert q(db_path, "SELECT COUNT(*) FROM app_audit WHERE action='change_reviewed'")[0][0] == 1


def test_event_subscription_allowlist():
    check_ws_command({"type": "subscribe_events", "event_type": "device_registry_updated"})
    for forbidden in ("state_changed", "call_service", None):
        with pytest.raises(ForbiddenRequest):
            check_ws_command({"type": "subscribe_events", "event_type": forbidden})


def test_events_are_debounced_into_one_scan(db_path, run):
    async def scenario(core, transport):
        scheduler = RescanScheduler(transport, db_path, debounce=0.3, event_min_interval=0, daily_interval=1e9, tick=0.05)
        task = asyncio.create_task(scheduler.run_forever())
        try:
            for _ in range(100):
                if len(core.subscribers) == 7:
                    break
                await asyncio.sleep(0.05)
            assert len(core.subscribers) == 7
            await asyncio.sleep(0.4)
            assert scheduler.scans == 0  # connecting and subscribing alone never scans
            core.devices[0]["name_by_user"] = "Burst rename"
            for _ in range(60):  # a storm of events
                await core.push_event("device_registry_updated")
            await asyncio.sleep(1.2)
            return scheduler.scans
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    scans = run(session(db_path, scenario))
    assert scans == 1
    assert q(db_path, "SELECT COUNT(*) FROM changes WHERE type='renamed'")[0][0] == 1


def test_events_respect_min_interval(db_path, run):
    async def scenario(core, transport):
        scheduler = RescanScheduler(transport, db_path, debounce=0.1, event_min_interval=3600, daily_interval=1e9, tick=0.05)
        task = asyncio.create_task(scheduler.run_forever())
        try:
            for _ in range(100):
                if len(core.subscribers) == 7:
                    break
                await asyncio.sleep(0.05)
            for _ in range(3):
                await core.push_event("area_registry_updated")
                await asyncio.sleep(0.5)
            return scheduler.scans
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert run(session(db_path, scenario)) == 1


def test_daily_consistency_scan(db_path, run):
    async def scenario(core, transport):
        scheduler = RescanScheduler(transport, db_path, debounce=10, event_min_interval=3600, daily_interval=0, tick=0.05)
        task = asyncio.create_task(scheduler.run_forever())
        try:
            await asyncio.sleep(0.8)
            return scheduler.scans
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert run(session(db_path, scenario)) == 1
    assert q(db_path, "SELECT COUNT(*) FROM collection_runs WHERE reason='daily'")[0][0] == 1


def test_rescan_before_onboarding_is_refused(db_path, run):
    async def go():
        core = FakeCore()
        await core.start()
        try:
            with pytest.raises(RescanRefused) as err:
                await rescan.rescan(make_transport(core), db_path, "manual")
            return err.value.reason
        finally:
            await core.stop()

    assert run(go()) == "onboarding_incomplete"


def test_schema_upgrade_is_not_a_user_change(db_path, run):
    async def scenario(core, transport):
        # pretend everything was stored by an older app version with a different shape
        conn = db.connect(db_path)
        conn.execute("UPDATE inventory_versions SET schema_version=1, fingerprint='old-shape'")
        conn.close()
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        silent = q(db_path, "SELECT COUNT(*) FROM changes")[0][0]
        core.devices[0]["name_by_user"] = "Real rename"
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        return silent

    silent = run(session(db_path, scenario))
    assert silent == 0  # refreshing the stored shape is internal
    assert q(db_path, "SELECT type FROM changes") == [("renamed",)]  # real changes are still found afterwards
    # the newest version of every object has the current shape; older ones stay as history
    stale_latest = q(db_path, "SELECT COUNT(*) FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
                              "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE v.schema_version != ?", (normalize.SCHEMA_VERSION,))
    assert stale_latest == [(0,)]
