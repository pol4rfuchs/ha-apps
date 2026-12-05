"""Search, notifications, export/import and maintenance. Writes only touch the app's own data."""
from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .engines import capability, guard, notify, search, transfer
from .engines.state import maintenance, scan_lock
from .storage import db

router = APIRouter(prefix="/api/v1")


def _db(request: Request) -> Path:
    return request.app.state.db_path


def _data(request: Request) -> Path:
    return request.app.state.data_dir


def _q(db_path: Path, sql: str, args: tuple = ()):
    conn = db.connect(db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------- search and maintenance

@router.get("/search")
async def search_all(request: Request, q: str = "", limit: int = 30) -> dict:
    items = await asyncio.to_thread(search.query, _db(request), q, limit)
    return {"query": q, "items": items}


@router.get("/maintenance/status")
async def maintenance_status(request: Request) -> dict:
    return await asyncio.to_thread(guard.status, _db(request), _data(request))


@router.post("/maintenance/prune")
async def maintenance_prune(request: Request) -> dict:
    return await asyncio.to_thread(guard.prune, _db(request), _data(request))


# ---------------------------------------------------------------- notifications

class RulesIn(BaseModel):
    events: dict[str, bool] = Field(default_factory=dict)
    min_severity: Literal["info", "warning", "critical"] = "info"
    dedup_seconds: int = Field(default=3600, ge=60, le=7 * 86400)
    daily_cap: int = Field(default=20, ge=1, le=200)
    quiet_hours: dict[str, str] | None = None


@router.get("/notifications/config")
async def notifications_config(request: Request) -> dict:
    rules = await asyncio.to_thread(notify.load_rules, _db(request))
    return {**notify.public_config(notify.CONFIG), "rules": rules,
            "note": "Server, topic and token are app options (Supervisor). The token is never shown or stored here."}


@router.patch("/notifications/config")
async def notifications_patch(request: Request, body: RulesIn) -> dict:
    if set(body.events) - set(notify.RULE_DEFAULTS["events"]):
        raise HTTPException(422, "unknown event kind")
    try:
        saved = await asyncio.to_thread(notify.save_rules, _db(request), body.model_dump())
    except ValueError as bad:
        raise HTTPException(422, str(bad))
    return {"rules": saved}


class TestIn(BaseModel):
    confirm: bool = False


@router.post("/notifications/test")
async def notifications_test(request: Request, body: TestIn):
    """The only way to send on demand. Needs notifications enabled in the options and an explicit confirm."""
    cfg = notify.CONFIG
    if not cfg.enabled:
        raise HTTPException(409, "notifications_disabled")
    if not body.confirm:
        raise HTTPException(409, "confirm_required")
    try:
        notify.validate_target(cfg.url, cfg.topic)
    except notify.InvalidTarget as bad:
        raise HTTPException(409, str(bad))
    outcome = await request.app.state.publisher.send("Storybook test", "This is a test message from HomeLab Storybook.", "default", "info")
    return {"status": outcome.status, "error": outcome.error or None}


@router.get("/notifications/history")
async def notifications_history(request: Request) -> dict:
    return {"items": await asyncio.to_thread(notify.history, _db(request))}


# ---------------------------------------------------------------- export

class ExportIn(BaseModel):
    mode: Literal["restricted", "user_content"] = "restricted"
    confirm_user_content: bool = False


@router.post("/exports")
async def create_export(request: Request, body: ExportIn):
    if body.mode == "user_content" and not body.confirm_user_content:
        raise HTTPException(409, "confirm_user_content_required")
    try:
        result = await asyncio.to_thread(transfer.create_export, _db(request), _data(request), body.mode)
    except guard.DiskLow as low:
        return JSONResponse({"detail": "disk_low", "free_bytes": low.free, "needed_bytes": low.needed}, status_code=507)
    except transfer.TransferError as err:
        raise HTTPException(422, err.code)
    return {**result, "warning": "not_encrypted"}


@router.get("/exports")
async def list_exports(request: Request) -> dict:
    rows = await asyncio.to_thread(_q, _db(request), "SELECT id, mode, created_at, status, sha256, safe_size_bytes, filename FROM exports ORDER BY id DESC LIMIT 20")
    present = {p.name for p in (_data(request) / "exports").glob("*.zip")} if (_data(request) / "exports").is_dir() else set()
    return {"items": [{"id": r[0], "mode": r[1], "created_at": r[2], "status": r[3], "sha256": r[4], "size_bytes": r[5], "filename": r[6],
                       "available": r[6] in present} for r in rows]}


@router.get("/exports/{export_id}/download")
async def download_export(request: Request, export_id: int):
    rows = await asyncio.to_thread(_q, _db(request), "SELECT filename FROM exports WHERE id=?", (export_id,))
    if not rows or not transfer.SAFE_NAME.match(rows[0][0] or ""):
        raise HTTPException(404, "export not found")
    path = _data(request) / "exports" / rows[0][0]
    if not path.is_file():
        raise HTTPException(404, "export file is gone")
    return FileResponse(path, media_type="application/zip", filename=rows[0][0], headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- import / restore

@router.post("/imports/validate")
async def import_validate(request: Request):
    """Raw ZIP body. Stored in quarantine, never extracted, validated without changing anything."""
    data_dir = _data(request)
    try:
        guard.require_free(data_dir, transfer.MAX_PACKAGE_BYTES)
    except guard.DiskLow as low:
        return JSONResponse({"detail": "disk_low", "free_bytes": low.free}, status_code=507)
    folder = data_dir / "imports"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"upload-{uuid.uuid4().hex[:12]}.zip"
    target = folder / name
    size = 0
    try:
        with open(target, "wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > transfer.MAX_PACKAGE_BYTES:
                    raise transfer.TransferError("package_too_large")
                out.write(chunk)
        report = await asyncio.to_thread(transfer.validate_package, target, _db(request))
        status = "validated"
        payload = {**report}
    except transfer.TransferError as err:
        report, status, payload = None, "rejected", {"ok": False, "error": err.code, "detail": err.detail}
        target.unlink(missing_ok=True)
    stamp = capability.now_iso()
    new_id = await asyncio.to_thread(
        lambda: db.connect(_db(request)).execute(
            "INSERT INTO imports(created_at, dry_run_at, status, report_redacted_json, filename) VALUES (?,?,?,?,?)",
            (stamp, stamp, status, json.dumps(payload), name if status == "validated" else None)).lastrowid)
    return JSONResponse({"import_id": new_id, **payload}, status_code=200 if status == "validated" else 422)


class ApplyIn(BaseModel):
    confirm_text: str


@router.post("/imports/{import_id}/apply")
async def import_apply(request: Request, import_id: int, body: ApplyIn):
    """Replaces the app database with a validated full package. Needs the typed word RESTORE."""
    if body.confirm_text != "RESTORE":
        raise HTTPException(409, "confirm_text_required")
    db_path, data_dir = _db(request), _data(request)
    rows = await asyncio.to_thread(_q, db_path, "SELECT status, filename, report_redacted_json FROM imports WHERE id=?", (import_id,))
    if not rows or rows[0][0] != "validated" or not transfer.SAFE_NAME.match(rows[0][1] or ""):
        raise HTTPException(404, "no validated import with this id")
    report = json.loads(rows[0][2])
    if not report.get("can_apply"):
        raise HTTPException(409, report.get("apply_blocked_reason") or "cannot_apply")
    package = data_dir / "imports" / rows[0][1]
    if not package.is_file():
        raise HTTPException(404, "uploaded package is gone, upload it again")
    if scan_lock.locked():
        raise HTTPException(409, "a_scan_is_running")
    try:
        guard.require_free(data_dir, db_path.stat().st_size * 3 + package.stat().st_size)
    except guard.DiskLow as low:
        return JSONResponse({"detail": "disk_low", "free_bytes": low.free}, status_code=507)
    temp_db = data_dir / "storybook.restore.db"
    async with scan_lock:  # no scan can start, and none is running
        maintenance.on, maintenance.reason = True, "restore"
        try:
            for _ in range(100):  # let requests that are already in flight finish (this one counts as one)
                if maintenance.inflight <= 1:
                    break
                await asyncio.sleep(0.1)
            backup = await asyncio.to_thread(transfer.backup_current, db_path, data_dir)
            loaded = await asyncio.to_thread(transfer.build_restore_db, package, temp_db)
            await asyncio.to_thread(transfer.swap_in, db_path, temp_db, backup)
            await asyncio.to_thread(guard.prune, db_path, data_dir)
            stamp = capability.now_iso()
            await asyncio.to_thread(lambda: _after_restore(db_path, import_id, rows[0][1], report, stamp))
            return {"status": "restored", "tables": loaded, "pre_restore_backup": backup.name}
        except transfer.TransferError as err:
            temp_db.unlink(missing_ok=True)
            await asyncio.to_thread(_mark_import, db_path, import_id, "failed")
            raise HTTPException(500, err.code)
        except Exception as exc:  # noqa: BLE001
            temp_db.unlink(missing_ok=True)
            await asyncio.to_thread(_mark_import, db_path, import_id, "failed")
            raise HTTPException(500, "restore_failed:" + type(exc).__name__)
        finally:
            maintenance.on, maintenance.reason = False, None


def _mark_import(db_path: Path, import_id: int, status: str) -> None:
    conn = db.connect(db_path)
    try:
        conn.execute("UPDATE imports SET status=? WHERE id=?", (status, import_id))
    finally:
        conn.close()


def _after_restore(db_path: Path, import_id: int, filename: str, report: dict, stamp: str) -> None:
    """The restored database has no record of this import, so it is written down again."""
    conn = db.connect(db_path)
    try:
        conn.execute("INSERT INTO imports(created_at, dry_run_at, applied_at, status, report_redacted_json, filename) VALUES (?,?,?,?,?,?)",
                     (stamp, stamp, stamp, "applied", json.dumps({"tables": report.get("tables"), "exported_at": report.get("exported_at")}), filename))
        conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp, safe_details_json) VALUES ('restore_applied','import',?,?,?)",
                     (str(import_id), stamp, json.dumps({"exported_at": report.get("exported_at")})))
    finally:
        conn.close()
