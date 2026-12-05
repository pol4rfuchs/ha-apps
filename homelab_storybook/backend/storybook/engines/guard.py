"""Resource guard: free disk space, memory, retention. Targets are development goals, not guarantees."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..storage import db

MIB = 1024 * 1024
WARN_FREE = 512 * MIB      # warn below this
STOP_FREE = 256 * MIB      # suspend scans, exports and imports below this
KEEP_EXPORTS = 3
KEEP_BACKUPS = 3
KEEP_AUDIT_ROWS = 2000
KEEP_OUTBOX_DAYS = 30
KEEP_VERSION_DAYS = 365


class DiskLow(Exception):
    def __init__(self, free: int, needed: int) -> None:
        super().__init__("disk_low")
        self.free, self.needed = free, needed


def free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def disk_state(path: Path) -> str:
    free = free_bytes(path)
    return "critical" if free < STOP_FREE else "low" if free < WARN_FREE else "ok"


def require_free(path: Path, needed: int = 0) -> None:
    """Raises DiskLow when less than the hard floor (or `needed` bytes plus the floor) is free."""
    free = free_bytes(path)
    if free < STOP_FREE + needed:
        raise DiskLow(free, STOP_FREE + needed)


def rss_bytes() -> int | None:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def status(db_path: Path, data_dir: Path) -> dict:
    from .state import maintenance
    conn = db.connect(db_path)
    try:
        pending = conn.execute("SELECT COUNT(*) FROM notifications_outbox WHERE status='pending'").fetchone()[0]
        last_ok = conn.execute("SELECT MAX(finished_at) FROM collection_runs WHERE state='completed'").fetchone()[0]
        rows = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("inventory_objects", "inventory_versions", "changes", "relationships", "documents")}
    finally:
        conn.close()
    size = 0
    for p in data_dir.glob("storybook.db*"):
        try:  # the WAL file can vanish between listing and stat (checkpoint)
            size += p.stat().st_size if p.is_file() else 0
        except FileNotFoundError:
            pass
    return {"disk": {"free_bytes": free_bytes(data_dir), "state": disk_state(data_dir),
                     "warn_below_bytes": WARN_FREE, "stop_below_bytes": STOP_FREE},
            "database_bytes": size, "rss_bytes": rss_bytes(), "rows": rows, "notification_queue": pending,
            "last_successful_scan": last_ok, "maintenance": {"on": maintenance.on, "reason": maintenance.reason}}


def prune(db_path: Path, data_dir: Path) -> dict:
    """Bounded growth: old outbox rows, audit rows, superseded versions and old export or backup files."""
    removed = {"outbox": 0, "audit": 0, "versions": 0, "files": 0}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_OUTBOX_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    version_cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_VERSION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN")
        removed["outbox"] = conn.execute(
            "DELETE FROM notifications_outbox WHERE status IN ('sent','failed','expired','suppressed') AND created_at < ?", (cutoff,)).rowcount
        removed["audit"] = conn.execute(
            "DELETE FROM app_audit WHERE id NOT IN (SELECT id FROM app_audit ORDER BY id DESC LIMIT ?)", (KEEP_AUDIT_ROWS,)).rowcount
        # old superseded versions go; the newest version of every object always stays
        removed["versions"] = conn.execute(
            "DELETE FROM inventory_versions WHERE snapshot_id IN (SELECT id FROM snapshots WHERE completed_at < ?) AND id NOT IN "
            "(SELECT v.id FROM inventory_versions v WHERE v.snapshot_id=(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=v.object_id))",
            (version_cutoff,)).rowcount
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    for folder, keep in (("exports", KEEP_EXPORTS), ("backups", KEEP_BACKUPS), ("imports", KEEP_EXPORTS)):
        path = data_dir / folder
        if path.is_dir():
            files = sorted((p for p in path.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[keep:]:
                try:
                    os.remove(old)
                    removed["files"] += 1
                except OSError:
                    pass
    return removed
