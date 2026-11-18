"""Storybook-internal REST API. POST/PATCH only write to the app's own SQLite database."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .engines import capability, docs as docs_engine, onboarding
from .storage import db

router = APIRouter(prefix="/api/v1")

MAX_NOTE_BYTES = 200_000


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
async def inventory(request: Request, kind: str, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(limit, 200))
    rows = await asyncio.to_thread(
        _rows, _db(request),
        "SELECT o.stable_key, o.display_name, v.redacted_json FROM inventory_objects o "
        "JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
        "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) "
        "WHERE o.kind=? AND o.deleted_at IS NULL ORDER BY o.display_name, o.stable_key LIMIT ? OFFSET ?",
        (kind, limit, max(0, offset)))
    total = (await asyncio.to_thread(_rows, _db(request),
             "SELECT COUNT(*) FROM inventory_objects WHERE kind=? AND deleted_at IS NULL", (kind,)))[0][0]
    return {"total": total, "items": [{"key": r[0], "name": r[1], "data": json.loads(r[2])} for r in rows]}


@router.get("/documents")
async def documents(request: Request) -> dict:
    rows = await asyncio.to_thread(_rows, _db(request),
                                   "SELECT id, doc_type, title, slug, updated_at FROM documents ORDER BY doc_type, title")
    return {"items": [{"id": r[0], "type": r[1], "title": r[2], "slug": r[3], "updated_at": r[4]} for r in rows]}


@router.get("/documents/{doc_id}")
async def document(request: Request, doc_id: int) -> dict:
    rows = await asyncio.to_thread(
        _rows, _db(request),
        "SELECT id, doc_type, title, slug, generated_markdown, user_markdown, generated_at, updated_at FROM documents WHERE id=?",
        (doc_id,))
    if not rows:
        raise HTTPException(404, "document not found")
    r = rows[0]
    return {"id": r[0], "type": r[1], "title": r[2], "slug": r[3], "generated_markdown": r[4],
            "user_markdown": r[5], "generated_at": r[6], "updated_at": r[7], "etag": r[7]}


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
        conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp) VALUES ('notes_saved','document',?,?)",
                     (str(doc_id), stamp))
        conn.execute("COMMIT")
        return stamp
    finally:
        conn.close()


@router.patch("/documents/{doc_id}/notes")
async def save_notes(request: Request, doc_id: int, body: NotesBody) -> dict:
    # Markdown is stored as plain text. The UI must render it sanitized (no raw HTML).
    return {"etag": await asyncio.to_thread(_save_notes, _db(request), doc_id, body.user_markdown, body.etag)}


@router.post("/collect")
async def collect(request: Request) -> dict:
    state = await asyncio.to_thread(onboarding.get_state, _db(request))
    if state["state"] not in ("ready", "partial_ready"):
        raise HTTPException(409, "finish onboarding first")
    return {"status": "not_implemented", "detail": "manual rescans with change detection arrive in Sprint C"}
