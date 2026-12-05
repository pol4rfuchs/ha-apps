"""Storybook-internal REST API. POST/PATCH only write to the app's own SQLite database."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .engines import capability, health, onboarding, rescan as rescan_engine, search
from .storage import db

router = APIRouter(prefix="/api/v1")

MAX_NOTE_BYTES = 200_000
KEEP_REVISIONS = 50


def record_revision(conn, doc_id: int, markdown: str, stamp: str) -> None:
    """Appends a revision of the person's own text. The newest KEEP_REVISIONS are kept per page."""
    last = conn.execute("SELECT MAX(revision_no) FROM document_revisions WHERE document_id=?", (doc_id,)).fetchone()[0] or 0
    conn.execute("INSERT INTO document_revisions(document_id, revision_no, user_markdown, created_at) VALUES (?,?,?,?)",
                 (doc_id, last + 1, markdown, stamp))
    conn.execute("DELETE FROM document_revisions WHERE document_id=? AND revision_no <= ?", (doc_id, last + 1 - KEEP_REVISIONS))


def _db(request: Request) -> Path:
    return request.app.state.db_path


@router.get("/capabilities/report")
async def capabilities_report(request: Request) -> dict:
    return await asyncio.to_thread(capability.load_matrix, _db(request))


@router.get("/onboarding")
async def onboarding_state(request: Request) -> dict:
    return await asyncio.to_thread(onboarding.get_state, _db(request))


class AdvanceBody(BaseModel):
    privacy_ack: bool = False


@router.post("/onboarding/advance")
async def onboarding_advance(request: Request, body: AdvanceBody) -> dict:
    return await onboarding.run(request.app.state.transport, _db(request), body.privacy_ack)


def _rows(db_path: Path, sql: str, args: tuple = ()) -> list[tuple]:
    conn = db.connect(db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


@router.get("/inventory")
async def inventory(request: Request, kind: str, q: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(limit, 200))
    like = "%" + (q or "").replace("%", "").replace("_", "").strip()[:100] + "%"
    rows = await asyncio.to_thread(
        _rows, _db(request),
        "SELECT o.stable_key, o.display_name, v.redacted_json FROM inventory_objects o "
        "JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
        "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) "
        "WHERE o.kind=? AND o.deleted_at IS NULL AND (o.display_name LIKE ? OR o.stable_key LIKE ?) "
        "ORDER BY o.display_name, o.stable_key LIMIT ? OFFSET ?",
        (kind, like, like, limit, max(0, offset)))
    total = (await asyncio.to_thread(_rows, _db(request),
             "SELECT COUNT(*) FROM inventory_objects WHERE kind=? AND deleted_at IS NULL AND (display_name LIKE ? OR stable_key LIKE ?)",
             (kind, like, like)))[0][0]
    return {"total": total, "items": [{"key": r[0], "name": r[1], "data": json.loads(r[2])} for r in rows]}


@router.get("/documents")
async def documents(request: Request, type: str | None = None, origin: str | None = None) -> dict:
    where, args = [], []
    if type:
        where.append("doc_type=?")
        args.append(type)
    if origin:
        where.append("origin=?")
        args.append(origin)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    rows = await asyncio.to_thread(
        _rows, _db(request),
        "SELECT d.id, d.doc_type, d.title, d.slug, d.updated_at, d.origin, h.quality_score FROM documents d "
        f"LEFT JOIN document_health h ON h.document_id=d.id{clause} ORDER BY d.doc_type, d.title", tuple(args))
    return {"items": [{"id": r[0], "type": r[1], "title": r[2], "slug": r[3], "updated_at": r[4], "origin": r[5],
                       "quality": r[6]} for r in rows]}


@router.get("/documents/{doc_id}")
async def document(request: Request, doc_id: int) -> dict:
    rows = await asyncio.to_thread(
        _rows, _db(request),
        "SELECT id, doc_type, title, slug, generated_markdown, user_markdown, generated_at, updated_at, origin, no_note_needed, "
        "(SELECT stable_key FROM inventory_objects WHERE id=documents.object_id) FROM documents WHERE id=?",
        (doc_id,))
    if not rows:
        raise HTTPException(404, "document not found")
    r = rows[0]
    return {"id": r[0], "type": r[1], "title": r[2], "slug": r[3], "generated_markdown": r[4],
            "user_markdown": r[5], "generated_at": r[6], "updated_at": r[7], "etag": r[7], "origin": r[8],
            "no_note_needed": bool(r[9]), "object_key": r[10]}


class NotesBody(BaseModel):
    user_markdown: str = Field(max_length=MAX_NOTE_BYTES)
    etag: str


def _save_notes(db_path: Path, doc_id: int, markdown: str, etag: str) -> str:
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT updated_at FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row is None:
            conn.execute("ROLLBACK")
            raise HTTPException(404, "document not found")
        if row[0] != etag:
            conn.execute("ROLLBACK")
            raise HTTPException(409, "document changed, reload before saving")
        stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")  # the etag
        conn.execute("UPDATE documents SET user_markdown=?, updated_at=? WHERE id=?", (markdown, stamp, doc_id))
        record_revision(conn, doc_id, markdown, stamp)
        conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp) VALUES ('notes_saved','document',?,?)",
                     (str(doc_id), stamp))
        conn.execute("COMMIT")
        return stamp
    finally:
        conn.close()


@router.patch("/documents/{doc_id}/notes")
async def save_notes(request: Request, doc_id: int, body: NotesBody) -> dict:
    # Markdown is stored as plain text. The UI must render it sanitized (no raw HTML).
    etag = await asyncio.to_thread(_save_notes, _db(request), doc_id, body.user_markdown, body.etag)
    await asyncio.to_thread(health.recompute, _db(request))
    await asyncio.to_thread(search.reindex_user, _db(request))
    return {"etag": etag}


@router.post("/collect")
async def collect(request: Request):
    """Manual read-only rescan with change detection (at most one per 15 minutes)."""
    try:
        return await rescan_engine.rescan(request.app.state.transport, _db(request), "manual")
    except rescan_engine.RescanRefused as refusal:
        status = {"rate_limited": 429, "already_running": 409}.get(refusal.reason, 409)
        headers = {"Retry-After": str(refusal.retry_after)} if refusal.retry_after else None
        return JSONResponse({"detail": refusal.reason, "retry_after": refusal.retry_after},
                            status_code=status, headers=headers)


def _change_row(r: tuple) -> dict:
    return {"id": r[0], "run_id": r[1], "key": r[2], "class": r[3], "type": r[4],
            "before": json.loads(r[5]) if r[5] else None, "after": json.loads(r[6]) if r[6] else None,
            "first_seen_at": r[7], "review_state": r[8], "comment": r[9]}


_CHANGE_COLS = "id, run_id, stable_key, class, type, before_json, after_json, first_seen_at, review_state, comment"
_CLASSES = ("inventory_change", "configuration_change", "runtime_event")
_REVIEW = ("proposed", "confirmed", "ignored")


@router.get("/changes")
async def changes(request: Request, cls: str | None = None, review_state: str | None = None,
                  limit: int = 50, offset: int = 0) -> dict:
    if (cls is not None and cls not in _CLASSES) or (review_state is not None and review_state not in _REVIEW):
        raise HTTPException(422, "invalid filter")
    where, args = [], []
    if cls:
        where.append("class=?")
        args.append(cls)
    if review_state:
        where.append("review_state=?")
        args.append(review_state)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    limit = max(1, min(limit, 200))
    rows = await asyncio.to_thread(_rows, _db(request),
                                   f"SELECT {_CHANGE_COLS} FROM changes{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                                   (*args, limit, max(0, offset)))
    total = (await asyncio.to_thread(_rows, _db(request), f"SELECT COUNT(*) FROM changes{clause}", tuple(args)))[0][0]
    return {"total": total, "items": [_change_row(r) for r in rows]}


class ReviewBody(BaseModel):
    review_state: str
    comment: str | None = Field(default=None, max_length=2000)


def _review(db_path: Path, change_id: int, state: str, comment: str | None) -> None:
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM changes WHERE id=?", (change_id,)).fetchone() is None:
            conn.execute("ROLLBACK")
            raise HTTPException(404, "change not found")
        conn.execute("UPDATE changes SET review_state=?, comment=COALESCE(?, comment) WHERE id=?",
                     (state, comment, change_id))
        conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp, safe_details_json) "
                     "VALUES ('change_reviewed','change',?,?,?)",
                     (str(change_id), capability.now_iso(), json.dumps({"state": state})))
        conn.execute("COMMIT")
    finally:
        conn.close()


@router.patch("/changes/{change_id}/review")
async def review_change(request: Request, change_id: int, body: ReviewBody) -> dict:
    if body.review_state not in _REVIEW:
        raise HTTPException(422, "invalid review_state")
    await asyncio.to_thread(_review, _db(request), change_id, body.review_state, body.comment)
    return {"id": change_id, "review_state": body.review_state}


@router.get("/snapshots")
async def snapshots(request: Request, limit: int = 50) -> dict:
    """Successful scan runs: the points in time that can be compared."""
    rows = await asyncio.to_thread(
        _rows, _db(request),
        "SELECT r.id, r.reason, r.started_at, r.finished_at, r.state, "
        "(SELECT COUNT(*) FROM changes c WHERE c.run_id=r.id) FROM collection_runs r "
        "WHERE r.state='completed' ORDER BY r.id DESC LIMIT ?", (max(1, min(limit, 200)),))
    return {"items": [{"run_id": r[0], "reason": r[1], "started_at": r[2], "finished_at": r[3],
                       "state": r[4], "changes": r[5]} for r in rows]}


@router.get("/diff")
async def diff(request: Request, from_run: int, to_run: int) -> dict:
    """Time travel (read only): changes recorded after `from_run` up to and including `to_run`."""
    if from_run >= to_run:
        raise HTTPException(422, "from_run must be older than to_run")
    ids = await asyncio.to_thread(_rows, _db(request),
                                  "SELECT id FROM collection_runs WHERE id IN (?, ?) AND state='completed'",
                                  (from_run, to_run))
    if len(ids) != 2:
        raise HTTPException(404, "both runs must be successful scan runs")
    rows = await asyncio.to_thread(_rows, _db(request),
                                   f"SELECT {_CHANGE_COLS} FROM changes WHERE run_id>? AND run_id<=? ORDER BY id",
                                   (from_run, to_run))
    by_type: dict[str, int] = {}
    for r in rows:
        by_type[r[4]] = by_type.get(r[4], 0) + 1
    return {"from_run": from_run, "to_run": to_run, "counts": by_type, "changes": [_change_row(r) for r in rows],
            "note": "Only history since the first scan of this app is available."}


@router.get("/documents/{doc_id}/revisions")
async def revisions(request: Request, doc_id: int) -> dict:
    rows = await asyncio.to_thread(_rows, _db(request),
                                   "SELECT revision_no, created_at, LENGTH(user_markdown), SUBSTR(user_markdown, 1, 120) FROM document_revisions "
                                   "WHERE document_id=? ORDER BY revision_no DESC", (doc_id,))
    if not rows and not await asyncio.to_thread(_rows, _db(request), "SELECT 1 FROM documents WHERE id=?", (doc_id,)):
        raise HTTPException(404, "document not found")
    return {"items": [{"revision_no": r[0], "created_at": r[1], "size": r[2], "preview": r[3]} for r in rows]}


@router.get("/documents/{doc_id}/revisions/{revision_no}")
async def revision(request: Request, doc_id: int, revision_no: int) -> dict:
    rows = await asyncio.to_thread(_rows, _db(request), "SELECT revision_no, created_at, user_markdown FROM document_revisions "
                                   "WHERE document_id=? AND revision_no=?", (doc_id, revision_no))
    if not rows:
        raise HTTPException(404, "revision not found")
    return {"revision_no": rows[0][0], "created_at": rows[0][1], "user_markdown": rows[0][2]}
