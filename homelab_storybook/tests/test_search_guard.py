import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from storybook import api, api_extra, api_ops
from storybook.engines import guard, search
from storybook.storage import db
from test_sprint_d import q, request_for, run_env


def test_search_finds_inventory_notes_issues_and_forgets_deleted_pages(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        request.app.state.data_dir = db_path.parent
        page = await api_extra.create_page(request, api_extra.PageIn(doc_type="custom", title="VLAN plan", user_markdown="guest network uses vlan-twenty"))
        await api_extra.create_issue(request, api_extra.IssueIn(title="Heater trips", description_md="breaker-eleven"))
        hit = lambda text: [r["key"] for r in search.query(db_path, text)]  # noqa: E731
        assert any(k.startswith("ha:device:") for k in hit("lamp"))            # device name
        assert any(k.startswith("ha:automation:") for k in hit("night"))        # automation name
        assert any(k.startswith("ha:automation:") for k in hit("sensor.motion"))  # a reference inside an automation
        assert any(k.startswith("doc:") for k in hit("vlan-twenty"))            # own note text
        assert any(k.startswith("issue:") for k in hit("breaker-eleven"))       # issue text
        assert hit("lam") and hit("LAMP") and hit("lámp")                       # prefix, case and accent insensitive
        await api_extra.delete_page(request, page["id"], confirm=True)
        return hit("vlan-twenty")

    assert run(run_env(db_path, scenario)) == []  # deleted content is gone from results


@pytest.mark.parametrize("text", ['"', "'", "*", "AND OR NOT", "NEAR(a b)", "a:b", "title:lamp", "-", "(", "))", "\\", "x" * 500, "\u00e4\u00f6\u00fc", "", "   "])
def test_search_input_is_never_executed_as_query_syntax(db_path, run, text):
    async def scenario(env, transport):
        return search.query(db_path, text)

    assert isinstance(run(run_env(db_path, scenario)), list)  # no syntax error for any input


def test_sensitive_entities_and_secrets_are_not_searchable(db_path, run):
    async def scenario(env, transport):
        return [search.query(db_path, t) for t in ("person.fox", "device_tracker.phone", "SN-CANARY-123", "SECRET-ID-CANARY", "aa:bb:cc:dd:ee:ff", "hunter2")]

    assert run(run_env(db_path, scenario)) == [[]] * 6


def test_search_api_shape(db_path, run):
    async def scenario(env, transport):
        return await api_ops.search_all(request_for(db_path, transport), q="lamp", limit=5)

    result = run(run_env(db_path, scenario))
    assert result["query"] == "lamp" and result["items"] and set(result["items"][0]) == {"source", "kind", "key", "title", "snippet"}


def test_status_reports_disk_memory_and_queue(db_path, run):
    async def scenario(env, transport):
        return await api_ops.maintenance_status(_with_data(db_path, transport))

    def _with_data(path, transport):
        r = request_for(path, transport)
        r.app.state.data_dir = path.parent
        return r

    status = run(run_env(db_path, scenario))
    assert status["disk"]["state"] in ("ok", "low", "critical") and status["disk"]["free_bytes"] > 0
    assert status["database_bytes"] > 0 and status["notification_queue"] == 0 and status["maintenance"]["on"] is False
    assert status["rows"]["inventory_objects"] > 0
    assert status["rss_bytes"] is None or status["rss_bytes"] > 0


def test_disk_thresholds(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "free_bytes", lambda p: 600 * guard.MIB)
    assert guard.disk_state(tmp_path) == "ok"
    monkeypatch.setattr(guard, "free_bytes", lambda p: 400 * guard.MIB)
    assert guard.disk_state(tmp_path) == "low"
    guard.require_free(tmp_path)  # still allowed between 256 and 512 MiB
    with pytest.raises(guard.DiskLow):
        guard.require_free(tmp_path, needed=200 * guard.MIB)
    monkeypatch.setattr(guard, "free_bytes", lambda p: 100 * guard.MIB)
    assert guard.disk_state(tmp_path) == "critical"


def test_prune_bounds_growth_and_keeps_the_newest_version(db_path, run, tmp_path):
    async def scenario(env, transport):
        conn = db.connect(db_path)
        conn.execute("INSERT INTO snapshots(id, domain, kind, started_at, completed_at, status) VALUES (-5,'device','manual','2019-01-01T00:00:00Z','2019-01-01T00:00:00Z','completed')")
        object_id = q(db_path, "SELECT id FROM inventory_objects WHERE kind='device' LIMIT 1")[0][0]
        conn.execute("INSERT INTO inventory_versions(object_id, snapshot_id, schema_version, redacted_json, fingerprint) VALUES (?,-5,2,'{}','old')", (object_id,))
        old = (datetime.now(timezone.utc) - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("INSERT INTO notifications_outbox(event_key, kind, severity, status, next_attempt_at, expires_at, safe_payload_json, created_at) "
                     "VALUES ('old:1','info','info','sent',?,?,'{}',?)", (old, old, old))
        conn.execute("INSERT INTO notifications_outbox(event_key, kind, severity, status, next_attempt_at, expires_at, safe_payload_json, created_at) "
                     "VALUES ('new:1','info','info','pending',?,?,'{}',?)", (old, old, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.close()
        folder = db_path.parent / "exports"
        folder.mkdir(exist_ok=True)
        for i in range(6):
            (folder / f"e{i}.zip").write_bytes(b"x")
        return await asyncio.to_thread(guard.prune, db_path, db_path.parent)

    removed = run(run_env(db_path, scenario))
    assert removed["versions"] == 1 and removed["outbox"] == 1 and removed["files"] == 3
    assert q(db_path, "SELECT COUNT(*) FROM inventory_objects o WHERE NOT EXISTS (SELECT 1 FROM inventory_versions v WHERE v.object_id=o.id)") == [(0,)]
    assert q(db_path, "SELECT COUNT(*) FROM notifications_outbox WHERE event_key='new:1'") == [(1,)]


def test_empty_index_is_filled_at_start(db_path, run):
    async def scenario(env, transport):
        conn = db.connect(db_path)
        conn.execute("DELETE FROM search_index")  # what an upgrade from before the index looks like
        conn.close()
        assert search.query(db_path, "lamp") == []
        assert search.ensure_index(db_path) is True
        assert search.query(db_path, "lamp")
        assert search.ensure_index(db_path) is False  # already filled: nothing to do

    run(run_env(db_path, scenario))
