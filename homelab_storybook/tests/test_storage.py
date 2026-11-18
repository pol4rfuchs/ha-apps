import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from storybook.storage import db  # noqa: E402

LATEST = db.MIGRATIONS[-1][0]


def test_migrate_creates_schema_and_is_idempotent(tmp_path):
    path = tmp_path / "storybook.db"
    assert db.migrate(path) == LATEST
    assert db.migrate(path) == LATEST
    conn = db.connect(path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"sources", "source_capabilities", "settings", "app_audit"} <= tables
    finally:
        conn.close()


def test_capability_status_is_constrained(tmp_path):
    path = tmp_path / "storybook.db"
    db.migrate(path)
    conn = db.connect(path)
    try:
        conn.execute("INSERT INTO sources(kind, display_name) VALUES ('core_rest', 'Core REST')")
        conn.execute("INSERT INTO source_capabilities(source_id, capability, status, checked_at) "
                     "VALUES (1, 'config', 'permission_denied', '2026-01-01T00:00:00Z')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO source_capabilities(source_id, capability, status, checked_at) "
                         "VALUES (1, 'states', 'bogus', '2026-01-01T00:00:00Z')")
    finally:
        conn.close()


def test_newer_schema_is_refused(tmp_path):
    path = tmp_path / "storybook.db"
    db.migrate(path)
    conn = db.connect(path)
    conn.execute("PRAGMA user_version=99")
    conn.close()
    with pytest.raises(RuntimeError):
        db.migrate(path)


def test_upgrade_from_v1_keeps_data_and_makes_backup(tmp_path, monkeypatch):
    path = tmp_path / "storybook.db"
    full = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", full[:1])
    assert db.migrate(path) == 1
    conn = db.connect(path)
    conn.execute("INSERT INTO sources(kind, display_name) VALUES ('core_rest', 'Core REST')")
    conn.close()
    monkeypatch.setattr(db, "MIGRATIONS", full)
    assert db.migrate(path) == LATEST
    assert (tmp_path / "storybook.db.bak-v1").exists()
    conn = db.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 1
        assert conn.execute("SELECT state FROM onboarding_progress").fetchone()[0] == "new"
    finally:
        conn.close()


def test_v2_baseline_becomes_first_run_in_v3(tmp_path, monkeypatch):
    path = tmp_path / "storybook.db"
    full = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", full[:2])
    assert db.migrate(path) == 2
    conn = db.connect(path)
    conn.execute("INSERT INTO snapshots(domain, kind, started_at, completed_at, status) "
                 "VALUES ('device','baseline','2026-01-01T00:00:00Z','2026-01-01T00:00:01Z','completed')")
    conn.close()
    monkeypatch.setattr(db, "MIGRATIONS", full)
    assert db.migrate(path) == LATEST
    conn = db.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM collection_runs WHERE reason='baseline'").fetchone()[0] == 1
        assert conn.execute("SELECT run_id FROM snapshots").fetchone()[0] == 1
    finally:
        conn.close()
