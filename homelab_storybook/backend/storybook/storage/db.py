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
    (
        2,
        (
            """CREATE TABLE snapshots (
                id INTEGER PRIMARY KEY,
                domain TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('baseline','scheduled','manual')),
                started_at TEXT NOT NULL,
                completed_at TEXT,
                status TEXT NOT NULL CHECK (status IN ('running','completed','failed')),
                item_count INTEGER NOT NULL DEFAULT 0,
                error_code TEXT
            )""",
            """CREATE TABLE inventory_objects (
                id INTEGER PRIMARY KEY,
                stable_key TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL,
                display_name TEXT,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                deleted_at TEXT
            )""",
            "CREATE INDEX idx_inventory_objects_kind ON inventory_objects(kind)",
            """CREATE TABLE inventory_versions (
                id INTEGER PRIMARY KEY,
                object_id INTEGER NOT NULL REFERENCES inventory_objects(id) ON DELETE CASCADE,
                snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
                schema_version INTEGER NOT NULL,
                redacted_json TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                UNIQUE (object_id, snapshot_id)
            )""",
            """CREATE TABLE documents (
                id INTEGER PRIMARY KEY,
                object_id INTEGER REFERENCES inventory_objects(id) ON DELETE SET NULL,
                doc_type TEXT NOT NULL,
                title TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                generated_markdown TEXT NOT NULL DEFAULT '',
                user_markdown TEXT NOT NULL DEFAULT '',
                template_version INTEGER NOT NULL,
                generated_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE onboarding_progress (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                state TEXT NOT NULL,
                step TEXT,
                failure_code TEXT,
                updated_at TEXT NOT NULL
            )""",
            "INSERT INTO onboarding_progress(id, state, step, updated_at) VALUES (1, 'new', NULL, '1970-01-01T00:00:00Z')",
        ),
    ),
    (
        3,
        (
            """CREATE TABLE collection_runs (
                id INTEGER PRIMARY KEY,
                reason TEXT NOT NULL,
                state TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                counts_json TEXT
            )""",
            "ALTER TABLE snapshots ADD COLUMN run_id INTEGER REFERENCES collection_runs(id)",
            "ALTER TABLE inventory_objects ADD COLUMN missing_scans INTEGER NOT NULL DEFAULT 0",
            """CREATE TABLE changes (
                id INTEGER PRIMARY KEY,
                run_id INTEGER NOT NULL REFERENCES collection_runs(id),
                snapshot_id INTEGER REFERENCES snapshots(id),
                object_id INTEGER REFERENCES inventory_objects(id) ON DELETE SET NULL,
                stable_key TEXT NOT NULL,
                class TEXT NOT NULL CHECK (class IN ('inventory_change','configuration_change','runtime_event')),
                type TEXT NOT NULL,
                before_json TEXT,
                after_json TEXT,
                first_seen_at TEXT NOT NULL,
                review_state TEXT NOT NULL DEFAULT 'proposed' CHECK (review_state IN ('proposed','confirmed','ignored')),
                comment TEXT
            )""",
            "CREATE INDEX idx_changes_run ON changes(run_id)",
            "CREATE INDEX idx_changes_review ON changes(review_state)",
            # Existing baseline snapshots (from Sprint B) become run 1 so time travel has a first point.
            """INSERT INTO collection_runs(reason, state, started_at, finished_at, counts_json)
               SELECT 'baseline', 'completed', MIN(started_at), MAX(completed_at), '{}'
               FROM snapshots WHERE status='completed' HAVING COUNT(*) > 0""",
            "UPDATE snapshots SET run_id=(SELECT MIN(id) FROM collection_runs) WHERE status='completed' AND run_id IS NULL",
        ),
    ),
    (
        4,
        (
            "ALTER TABLE documents ADD COLUMN origin TEXT NOT NULL DEFAULT 'generated'",
            "ALTER TABLE documents ADD COLUMN no_note_needed INTEGER NOT NULL DEFAULT 0",
            """CREATE TABLE relationships (
                id INTEGER PRIMARY KEY,
                from_key TEXT NOT NULL,
                to_key TEXT NOT NULL,
                relation TEXT NOT NULL,
                evidence_type TEXT NOT NULL,
                confidence TEXT NOT NULL CHECK (confidence IN ('direct_registry','static_reference','heuristic','manual')),
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                UNIQUE (from_key, to_key, relation)
            )""",
            "CREATE INDEX idx_rel_from ON relationships(from_key)",
            "CREATE INDEX idx_rel_to ON relationships(to_key)",
            """CREATE TABLE issues (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','resolved','closed')),
                severity TEXT NOT NULL DEFAULT 'medium' CHECK (severity IN ('low','medium','high','critical')),
                description_md TEXT NOT NULL DEFAULT '',
                resolution_md TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                closed_at TEXT
            )""",
            """CREATE TABLE projects (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'idea' CHECK (status IN ('idea','active','paused','done')),
                description_md TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE project_items (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK (kind IN ('task','decision')),
                title TEXT NOT NULL,
                body_md TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'todo' CHECK (state IN ('todo','doing','done')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE links (
                id INTEGER PRIMARY KEY,
                source_kind TEXT NOT NULL CHECK (source_kind IN ('issue','project','document')),
                source_id INTEGER NOT NULL,
                target_key TEXT NOT NULL,
                relation TEXT NOT NULL DEFAULT 'related_to_issue',
                created_at TEXT NOT NULL,
                UNIQUE (source_kind, source_id, target_key, relation)
            )""",
            """CREATE TABLE document_health (
                id INTEGER PRIMARY KEY,
                document_id INTEGER NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
                quality_score REAL NOT NULL,
                factors_json TEXT NOT NULL,
                computed_at TEXT NOT NULL
            )""",
            """CREATE TABLE coverage_snapshots (
                id INTEGER PRIMARY KEY,
                collected_at TEXT NOT NULL,
                supported INTEGER NOT NULL,
                denied INTEGER NOT NULL,
                unknown INTEGER NOT NULL,
                unavailable INTEGER NOT NULL,
                not_collected INTEGER NOT NULL,
                score REAL
            )""",
        ),
    ),
    (
        5,
        (
            """CREATE TABLE notifications_outbox (
                id INTEGER PRIMARY KEY,
                event_key TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK (kind IN ('critical','change','info','test')),
                severity TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending','sent','failed','expired','suppressed')),
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                safe_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                sent_at TEXT,
                last_error TEXT
            )""",
            "CREATE INDEX idx_outbox_status ON notifications_outbox(status, next_attempt_at)",
            """CREATE TABLE exports (
                id INTEGER PRIMARY KEY,
                format_version INTEGER NOT NULL,
                mode TEXT NOT NULL CHECK (mode IN ('restricted','user_content')),
                created_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                sha256 TEXT,
                safe_size_bytes INTEGER,
                filename TEXT
            )""",
            """CREATE TABLE imports (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                dry_run_at TEXT,
                applied_at TEXT,
                status TEXT NOT NULL,
                report_redacted_json TEXT,
                filename TEXT
            )""",
            "CREATE VIRTUAL TABLE search_index USING fts5(source UNINDEXED, kind UNINDEXED, key UNINDEXED, title, body, "
            "tokenize='unicode61 remove_diacritics 2')",
        ),
    ),
    (
        6,
        (
            """CREATE TABLE document_revisions (
                id INTEGER PRIMARY KEY,
                document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                revision_no INTEGER NOT NULL,
                user_markdown TEXT NOT NULL,
                created_at TEXT NOT NULL,
                actor_kind TEXT NOT NULL DEFAULT 'local_user',
                UNIQUE (document_id, revision_no)
            )""",
            # every page that already has a note starts its history with the current text
            """INSERT INTO document_revisions(document_id, revision_no, user_markdown, created_at)
               SELECT id, 1, user_markdown, updated_at FROM documents WHERE TRIM(user_markdown) != ''""",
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
