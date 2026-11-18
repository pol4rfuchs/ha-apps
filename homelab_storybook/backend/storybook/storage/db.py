"""SQLite storage: WAL, foreign keys, forward-only versioned migrations.

Sprint A keeps the migration runner dependency-free (no Alembic) to stay light on a
Raspberry Pi. Each migration runs in one transaction; the existing DB file is copied
to a backup before the first pending migration is applied.
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        1,
        (
            """CREATE TABLE sources (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_success_at TEXT,
                last_error_at TEXT
            )""",
            """CREATE TABLE source_capabilities (
                id INTEGER PRIMARY KEY,
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                capability TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN
                    ('supported','partial','permission_denied','unsupported',
                     'unavailable','stale','not_collected','unknown')),
                checked_at TEXT NOT NULL,
                detail_safe TEXT,
                UNIQUE (source_id, capability)
            )""",
            """CREATE TABLE settings (
                id INTEGER PRIMARY KEY,
                key TEXT NOT NULL UNIQUE,
                value_redacted_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE app_audit (
                id INTEGER PRIMARY KEY,
                action TEXT NOT NULL,
                object_type TEXT,
                object_id TEXT,
                actor_kind TEXT NOT NULL DEFAULT 'local_user',
                timestamp TEXT NOT NULL,
                safe_details_json TEXT
            )""",
        ),
    ),
)


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(path: Path) -> int:
    """Apply pending migrations and return the resulting schema version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        current = schema_version(conn)
        latest = MIGRATIONS[-1][0]
        if current > latest:
            raise RuntimeError(f"database schema {current} is newer than this app ({latest})")
        pending = [m for m in MIGRATIONS if m[0] > current]
        if pending and current > 0:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            shutil.copy2(path, path.with_name(f"{path.name}.bak-v{current}"))
        for version, statements in pending:
            conn.execute("BEGIN")
            try:
                for statement in statements:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version={int(version)}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return schema_version(conn)
    finally:
        conn.close()
