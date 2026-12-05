"""Export and restore of this app's own data. It never touches Home Assistant or the Supervisor.

Export: a ZIP of JSONL files plus manifest and schema, with SHA-256 per file. Not encrypted.
Restore: upload into quarantine (never extracted to disk), validate, dry run, then a full replace
of the app database through a temporary database and an atomic swap, with a pre-restore backup.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

from ..storage import db
from ..version import VERSION
from . import guard, post

FORMAT = "homelab-storybook"
FORMAT_VERSION = 1
MAX_PACKAGE_BYTES = 100 * guard.MIB
MAX_MEMBER_BYTES = 200 * guard.MIB
MAX_TOTAL_BYTES = 400 * guard.MIB
MAX_RATIO = 200
MAX_ROWS = 2_000_000

# Insert order respects foreign keys. Everything in USER_TABLES is the person's own content.
DERIVED_TABLES = ("sources", "source_capabilities", "collection_runs", "snapshots", "inventory_objects", "inventory_versions",
                  "changes", "relationships", "onboarding_progress")
USER_TABLES = ("documents", "document_revisions", "issues", "projects", "project_items", "links")
SETTINGS_TABLE = "settings"
ALL_TABLES = DERIVED_TABLES + (SETTINGS_TABLE,) + USER_TABLES
ALLOWED_MEMBERS = {"manifest.json", "schema.json"} | {f"content/{t}.jsonl" for t in ALL_TABLES}


class TransferError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


# ---------------------------------------------------------------- export

def _rows(conn: sqlite3.Connection, table: str, user_content: bool):
    """Yields row dicts. The restricted profile drops everything the person wrote and any review decision."""
    cols = table_columns(conn, table)
    where = ""
    if table == "documents":
        where = "" if user_content else " WHERE origin='generated'"
    if table == SETTINGS_TABLE:
        where = "" if user_content else " WHERE key LIKE 'counts:%'"
    for row in conn.execute(f"SELECT {', '.join(cols)} FROM {table}{where}"):
        item = dict(zip(cols, row))
        if not user_content:
            if table == "documents":
                item["user_markdown"], item["no_note_needed"] = "", 0
            if table == "changes":
                item["review_state"], item["comment"] = "proposed", None
        yield item


def create_export(db_path: Path, data_dir: Path, mode: str) -> dict:
    """Builds the ZIP. Raises DiskLow when the disk is too full."""
    if mode not in ("restricted", "user_content"):
        raise TransferError("invalid_mode")
    user_content = mode == "user_content"
    guard.require_free(data_dir, db_path.stat().st_size * 2)
    folder = data_dir / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN")  # one consistent read snapshot
        export_id = conn.execute("SELECT COALESCE(MAX(id),0)+1 FROM exports").fetchone()[0]
        stamp = datetime.now(timezone.utc)
        name = f"homelab-storybook-{stamp.strftime('%Y%m%d-%H%M%S')}-{mode}.zip"
        target = folder / name
        tables = list(ALL_TABLES) if user_content else [t for t in ALL_TABLES if t not in USER_TABLES or t == "documents"]
        checksums, counts, schema = {}, {}, {}
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for table in tables:
                digest, count = hashlib.sha256(), 0
                member = f"content/{table}.jsonl"
                with archive.open(member, "w") as out:
                    for item in _rows(conn, table, user_content):
                        line = (json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
                        out.write(line)
                        digest.update(line)
                        count += 1
                checksums[member], counts[table], schema[table] = digest.hexdigest(), count, table_columns(conn, table)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "database_schema_version": int(version),
                        "app_version": VERSION, "exported_at_utc": _now_iso(), "privacy_profile": mode,
                        "includes_attachments": False, "includes_user_content": user_content,
                        "checksums_sha256": checksums, "row_counts": counts, "encrypted": False}
            archive.writestr("schema.json", json.dumps({"tables": schema}))
            archive.writestr("manifest.json", json.dumps(manifest, indent=1))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        if "target" in locals() and target.exists():
            target.unlink()
        raise
    finally:
        conn.close()
    size = target.stat().st_size
    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    if size > MAX_PACKAGE_BYTES:
        target.unlink()
        raise TransferError("export_too_large")
    conn = db.connect(db_path)
    try:
        conn.execute("INSERT INTO exports(format_version, mode, created_at, finished_at, status, sha256, safe_size_bytes, filename) "
                     "VALUES (?,?,?,?, 'completed', ?,?,?)", (FORMAT_VERSION, mode, _now_iso(), _now_iso(), sha, size, name))
        conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp, safe_details_json) VALUES ('export_created','export',?,?,?)",
                     (name, _now_iso(), json.dumps({"mode": mode})))
        row_id = conn.execute("SELECT MAX(id) FROM exports").fetchone()[0]
    finally:
        conn.close()
    return {"id": row_id, "filename": name, "mode": mode, "sha256": sha, "size_bytes": size, "includes_user_content": user_content,
            "encrypted": False, "row_counts": counts}


# ---------------------------------------------------------------- validation (dry run)

def _read_limited(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """Reads a member without trusting its declared size."""
    chunks, total = [], 0
    with archive.open(info) as handle:
        while True:
            block = handle.read(65536)
            if not block:
                break
            total += len(block)
            if total > limit:
                raise TransferError("member_too_large", info.filename)
            chunks.append(block)
    return b"".join(chunks)


def validate_package(path: Path, db_path: Path) -> dict:
    """Checks a package without changing anything. Returns the dry run report; raises TransferError for hard failures."""
    try:
        return _validate_package(path, db_path)
    except TransferError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, OSError, NotImplementedError, KeyError, ValueError, UnicodeDecodeError):
        raise TransferError("corrupt_archive")  # damaged data inside the archive: rejected, nothing is changed


def _validate_package(path: Path, db_path: Path) -> dict:
    if not path.is_file() or path.stat().st_size > MAX_PACKAGE_BYTES:
        raise TransferError("package_too_large")
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise TransferError("not_a_zip")
    with archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            raise TransferError("duplicate_entries")
        total = 0
        for info in infos:
            name = info.filename
            if name.startswith("/") or ".." in name.split("/") or "\\" in name or ":" in name or info.is_dir():
                raise TransferError("unsafe_path", name)
            if name not in ALLOWED_MEMBERS:
                raise TransferError("unexpected_entry", name)
            if info.flag_bits & 0x1:
                raise TransferError("encrypted_entry", name)
            if info.file_size > MAX_MEMBER_BYTES or (info.compress_size and info.file_size / max(info.compress_size, 1) > MAX_RATIO and info.file_size > guard.MIB):
                raise TransferError("zip_bomb", name)
            total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise TransferError("zip_bomb", "total")
        if "manifest.json" not in names or "schema.json" not in names:
            raise TransferError("manifest_missing")
        try:
            manifest = json.loads(_read_limited(archive, archive.getinfo("manifest.json"), guard.MIB))
            schema = json.loads(_read_limited(archive, archive.getinfo("schema.json"), 5 * guard.MIB))["tables"]
        except (ValueError, KeyError):
            raise TransferError("manifest_invalid")
        if manifest.get("format") != FORMAT or manifest.get("format_version") != FORMAT_VERSION:
            raise TransferError("format_unsupported")
        package_schema = manifest.get("database_schema_version")
        current_schema = db.MIGRATIONS[-1][0]
        if not isinstance(package_schema, int) or package_schema > current_schema:
            raise TransferError("schema_too_new", f"package {package_schema}, app {current_schema}")
        checksums = manifest.get("checksums_sha256") or {}
        conn = db.connect(db_path)
        report_tables, warnings = {}, []
        try:
            for table in ALL_TABLES:
                member = f"content/{table}.jsonl"
                if member not in names:
                    continue
                if table not in schema:
                    raise TransferError("schema_mismatch", table)
                data = _read_limited(archive, archive.getinfo(member), MAX_MEMBER_BYTES)
                if hashlib.sha256(data).hexdigest() != checksums.get(member):
                    raise TransferError("checksum_mismatch", member)
                known = set(table_columns(conn, table))
                declared = set(schema[table])
                rows = 0
                for line in data.splitlines():
                    if not line.strip():
                        continue
                    rows += 1
                    if rows > MAX_ROWS:
                        raise TransferError("too_many_rows", table)
                    try:
                        item = json.loads(line)
                    except ValueError:
                        raise TransferError("row_invalid", table)
                    if not isinstance(item, dict) or not set(item) <= declared:
                        raise TransferError("row_invalid", table)
                    if any(isinstance(v, (dict, list)) for v in item.values()):
                        raise TransferError("row_invalid", table)
                ignored = sorted(declared - known)
                if ignored:
                    warnings.append({"table": table, "ignored_columns": ignored})
                report_tables[table] = {"rows": rows, "current_rows": conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]}
        finally:
            conn.close()
    includes_user = bool(manifest.get("includes_user_content"))
    return {"ok": True, "format_version": FORMAT_VERSION, "exported_at": manifest.get("exported_at_utc"), "app_version": manifest.get("app_version"),
            "package_schema_version": package_schema, "app_schema_version": current_schema, "needs_upgrade": package_schema < current_schema,
            "includes_user_content": includes_user, "privacy_profile": manifest.get("privacy_profile"), "tables": report_tables, "warnings": warnings,
            "can_apply": includes_user,
            "apply_blocked_reason": None if includes_user else "no_user_content",
            "effect": "Replaces the whole app database with the package. Your current notes, issues and projects are replaced by the package's."
            if includes_user else "This package does not contain your notes, issues and projects. Restoring it would erase them."}


# ---------------------------------------------------------------- restore

def build_restore_db(package: Path, temp_db: Path) -> dict:
    """Creates a fresh database at the current schema and loads the package into it. Nothing live is touched."""
    if temp_db.exists():
        temp_db.unlink()
    db.migrate(temp_db)
    conn = db.connect(temp_db)
    loaded = {}
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        with zipfile.ZipFile(package) as archive:
            schema = json.loads(archive.read("schema.json"))["tables"]
            for table in ALL_TABLES:
                member = f"content/{table}.jsonl"
                if member not in archive.namelist():
                    continue
                known = table_columns(conn, table)
                use = [c for c in schema[table] if c in known]
                count = 0
                for line in _read_limited(archive, archive.getinfo(member), MAX_MEMBER_BYTES).splitlines():
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    cols = [c for c in use if c in item]
                    conn.execute(f"INSERT OR REPLACE INTO {table}({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [item[c] for c in cols])
                    count += 1
                loaded[table] = count
        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys=ON")
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            raise TransferError("foreign_key_violation", broken[0][0])
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise TransferError("integrity_check_failed")
    except TransferError:
        conn.close()
        raise
    except Exception as exc:  # noqa: BLE001 - includes damaged archives found while loading
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        conn.close()
        raise TransferError("load_failed", type(exc).__name__)
    conn.close()
    post.refresh(temp_db)  # relationships, pages, health and the search index are rebuilt from the loaded data
    return loaded


def backup_current(db_path: Path, data_dir: Path) -> Path:
    folder = data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"pre-restore-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.db"
    source = sqlite3.connect(db_path)
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)  # consistent even with WAL
    finally:
        dest.close()
        source.close()
    return target


def _remove_wal(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists():
            sidecar.unlink()


def swap_in(db_path: Path, temp_db: Path, backup: Path) -> None:
    """Atomic replace. If the new database does not answer afterwards, the pre-restore backup is put back."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    _remove_wal(db_path)
    _remove_wal(temp_db)
    os.replace(temp_db, db_path)
    try:
        check = db.connect(db_path)
        try:
            check.execute("SELECT COUNT(*) FROM documents").fetchone()
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("integrity")
        finally:
            check.close()
    except sqlite3.Error:
        _remove_wal(db_path)
        shutil.copy2(backup, db_path)
        raise TransferError("swap_failed_rolled_back")


def cleanup_leftovers(data_dir: Path) -> None:
    """A crash during a restore can leave the temporary database behind. It is never used, so it is removed."""
    for name in ("storybook.restore.db", "storybook.restore.db-wal", "storybook.restore.db-shm"):
        leftover = data_dir / name
        if leftover.exists():
            leftover.unlink()


SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
