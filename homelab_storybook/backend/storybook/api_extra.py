"""Health, relations, overview and the user's own content (pages, issues, projects, links).

All writes go to the app's own SQLite database only.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .engines import capability, health, relations, search
from .engines import onboarding
from .storage import db

router = APIRouter(prefix="/api/v1")

MAX_MD = 200_000
MANUAL_TYPES = ("network", "app", "recovery", "custom")


def _db(request: Request) -> Path:
    return request.app.state.db_path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _run(db_path: Path, sql: str, args: tuple = (), one: bool = False):
    conn = db.connect(db_path)
    try:
        cur = conn.execute(sql, args)
        rows = cur.fetchall()
        return (rows[0] if rows else None) if one else rows
    finally:
        conn.close()


def _write(db_path: Path, statements: list[tuple[str, tuple]], audit: tuple[str, str, str] | None = None) -> int | None:
    """Runs statements in one transaction and returns the last inserted row id."""
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        last = None
        for sql, args in statements:
            last = conn.execute(sql, args).lastrowid
        if audit:
            conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp) VALUES (?,?,?,?)",
                         (audit[0], audit[1], audit[2], _now()))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    try:
        search.reindex_user(db_path)  # keeps search results in step with edits and deletions
    except Exception:  # noqa: BLE001 - the index is derived data, the write itself succeeded
        pass
    return last


# ---------------------------------------------------------------- health, relations, overview

@router.get("/health/documentation")
async def health_documentation(request: Request) -> dict:
    return await asyncio.to_thread(health.summary, _db(request))


@router.get("/health/documentation/findings")
async def health_findings(request: Request, severity: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    items = await asyncio.to_thread(health.findings, _db(request))
    if severity:
        items = [f for f in items if f["severity"] == severity]
    limit = max(1, min(limit, 200))
    return {"total": len(items), "items": items[max(0, offset):max(0, offset) + limit]}


@router.get("/object")
async def get_object(request: Request, key: str) -> dict:
    row = await asyncio.to_thread(
        _run, _db(request),
        "SELECT o.kind, o.display_name, o.first_seen_at, o.last_seen_at, o.deleted_at, v.redacted_json, "
        "(SELECT id FROM documents WHERE object_id=o.id AND origin='generated' LIMIT 1) FROM inventory_objects o "
        "JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
        "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.stable_key=?", (key,), True)
    if row is None:
        raise HTTPException(404, "object not found")
    return {"key": key, "kind": row[0], "name": row[1], "first_seen_at": row[2], "last_seen_at": row[3],
            "deleted_at": row[4], "data": json.loads(row[5]), "document_id": row[6]}


@router.get("/relations")
async def get_relations(request: Request, key: str) -> dict:
    return await asyncio.to_thread(relations.relations_of, _db(request), key)


@router.get("/impact")
async def get_impact(request: Request, key: str) -> dict:
    return await asyncio.to_thread(relations.impact_of, _db(request), key)


@router.get("/inventory/summary")
async def inventory_summary(request: Request) -> dict:
    rows = await asyncio.to_thread(_run, _db(request),
                                   "SELECT kind, COUNT(*) FROM inventory_objects WHERE deleted_at IS NULL GROUP BY kind")
    plat = await asyncio.to_thread(
        _run, _db(request),
        "SELECT json_extract(v.redacted_json,'$.platform'), COUNT(*) FROM inventory_objects o JOIN inventory_versions v "
        "ON v.object_id=o.id AND v.snapshot_id=(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) "
        "WHERE o.kind='entity' AND o.deleted_at IS NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 200")
    excluded = await asyncio.to_thread(_run, _db(request), "SELECT value_redacted_json FROM settings WHERE key='counts:entity'", (), True)
    return {"counts": {k: c for k, c in rows},
            "integrations": [{"name": p, "entities": c} for p, c in plat if p],
            "entities_excluded_as_sensitive": json.loads(excluded[0]).get("excluded_sensitive") if excluded else None}


@router.get("/system/overview")
async def system_overview(request: Request) -> dict:
    db_path = _db(request)
    onboarding_state = await asyncio.to_thread(onboarding.get_state, db_path)
    summary = await asyncio.to_thread(health.summary, db_path)
    runs = await asyncio.to_thread(
        _run, db_path, "SELECT id, reason, state, started_at, finished_at FROM collection_runs ORDER BY id DESC LIMIT 5")
    core = await asyncio.to_thread(
        _run, db_path, "SELECT v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
        "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.stable_key='ha:system:core'", (), True)
    last_changes = await asyncio.to_thread(
        _run, db_path, "SELECT id, type, stable_key, first_seen_at FROM changes ORDER BY id DESC LIMIT 5")
    own = {"status": "not_collected"}
    try:
        response = await request.app.state.transport.get("supervisor", "/addons/self/info")
        if response.status_code == 200:
            data = response.json().get("data", {})
            own = {"status": "supported", **{k: data.get(k) for k in ("name", "version", "state")}}
        else:
            own = {"status": "permission_denied" if response.status_code in (401, 403) else "unavailable"}
    except Exception:  # noqa: BLE001 - the overview must not fail because the Supervisor is slow
        own = {"status": "unavailable"}
    return {"onboarding": onboarding_state, "health": summary, "core_version": json.loads(core[0]).get("version") if core else None,
            "own_app": own,
            "runs": [{"run_id": r[0], "reason": r[1], "state": r[2], "started_at": r[3], "finished_at": r[4]} for r in runs],
            "recent_changes": [{"id": r[0], "type": r[1], "key": r[2], "at": r[3]} for r in last_changes]}


# ---------------------------------------------------------------- own pages (network, apps, recovery, custom)

class PageIn(BaseModel):
    doc_type: Literal["network", "app", "recovery", "custom"]
    title: str = Field(min_length=1, max_length=200)
    user_markdown: str = Field(default="", max_length=MAX_MD)


class PageTitle(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class Flags(BaseModel):
    no_note_needed: bool


@router.post("/pages")
async def create_page(request: Request, body: PageIn) -> dict:
    stamp = capability.now_iso()
    slug = f"manual-{body.doc_type}-{uuid.uuid4().hex[:10]}"
    new_id = await asyncio.to_thread(
        _write, _db(request),
        [("INSERT INTO documents(doc_type, title, slug, generated_markdown, user_markdown, template_version, generated_at, updated_at, origin) "
          "VALUES (?,?,?,?,?,0,?,?, 'manual')", (body.doc_type, body.title, slug, "", body.user_markdown, stamp, _now()))],
        ("page_created", "document", slug))
    if body.user_markdown.strip():
        await asyncio.to_thread(_write, _db(request), [("INSERT INTO document_revisions(document_id, revision_no, user_markdown, created_at) VALUES (?,1,?,?)",
                                                         (new_id, body.user_markdown, _now()))])
    return {"id": new_id, "slug": slug}


@router.patch("/documents/{doc_id}/title")
async def rename_page(request: Request, doc_id: int, body: PageTitle) -> dict:
    row = await asyncio.to_thread(_run, _db(request), "SELECT origin FROM documents WHERE id=?", (doc_id,), True)
    if row is None:
        raise HTTPException(404, "document not found")
    if row[0] != "manual":
        raise HTTPException(409, "generated pages cannot be renamed")
    await asyncio.to_thread(_write, _db(request), [("UPDATE documents SET title=? WHERE id=?", (body.title, doc_id))],
                            ("page_renamed", "document", str(doc_id)))
    return {"id": doc_id, "title": body.title}


@router.delete("/documents/{doc_id}")
async def delete_page(request: Request, doc_id: int, confirm: bool = False) -> dict:
    """Deletes one of the user's own pages permanently. Generated pages cannot be deleted."""
    row = await asyncio.to_thread(_run, _db(request), "SELECT origin FROM documents WHERE id=?", (doc_id,), True)
    if row is None:
        raise HTTPException(404, "document not found")
    if row[0] != "manual":
        raise HTTPException(409, "generated pages cannot be deleted")
    if not confirm:
        raise HTTPException(409, "pass confirm=true to delete this page permanently")
    await asyncio.to_thread(_write, _db(request),
                            [("DELETE FROM links WHERE source_kind='document' AND source_id=?", (doc_id,)),
                             ("DELETE FROM documents WHERE id=?", (doc_id,))], ("page_deleted", "document", str(doc_id)))
    return {"deleted": doc_id}


@router.patch("/documents/{doc_id}/flags")
async def set_flags(request: Request, doc_id: int, body: Flags) -> dict:
    row = await asyncio.to_thread(_run, _db(request), "SELECT 1 FROM documents WHERE id=?", (doc_id,), True)
    if row is None:
        raise HTTPException(404, "document not found")
    await asyncio.to_thread(_write, _db(request), [("UPDATE documents SET no_note_needed=? WHERE id=?", (int(body.no_note_needed), doc_id))],
                            ("note_flag_changed", "document", str(doc_id)))
    await asyncio.to_thread(health.recompute, _db(request))
    return {"id": doc_id, "no_note_needed": body.no_note_needed}


# ---------------------------------------------------------------- issues

class IssueIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    description_md: str = Field(default="", max_length=MAX_MD)


class IssuePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["open", "in_progress", "resolved", "closed"] | None = None
    severity: Literal["low", "medium", "high", "critical"] | None = None
    description_md: str | None = Field(default=None, max_length=MAX_MD)
    resolution_md: str | None = Field(default=None, max_length=MAX_MD)


_ISSUE_COLS = "id, title, status, severity, description_md, resolution_md, created_at, updated_at, closed_at"


def _issue(r: tuple) -> dict:
    return dict(zip(("id", "title", "status", "severity", "description_md", "resolution_md", "created_at", "updated_at", "closed_at"), r))


@router.get("/issues")
async def list_issues(request: Request, status: str | None = None) -> dict:
    where, args = ("WHERE status=?", (status,)) if status else ("", ())
    rows = await asyncio.to_thread(_run, _db(request), f"SELECT {_ISSUE_COLS} FROM issues {where} ORDER BY id DESC LIMIT 500", args)
    return {"items": [_issue(r) for r in rows]}


@router.get("/issues/{issue_id}")
async def get_issue(request: Request, issue_id: int) -> dict:
    row = await asyncio.to_thread(_run, _db(request), f"SELECT {_ISSUE_COLS} FROM issues WHERE id=?", (issue_id,), True)
    if row is None:
        raise HTTPException(404, "issue not found")
    links = await asyncio.to_thread(_run, _db(request), "SELECT id, target_key, relation FROM links WHERE source_kind='issue' AND source_id=?", (issue_id,))
    return {**_issue(row), "links": [{"id": r[0], "target_key": r[1], "relation": r[2]} for r in links]}


@router.post("/issues")
async def create_issue(request: Request, body: IssueIn) -> dict:
    stamp = _now()
    new_id = await asyncio.to_thread(
        _write, _db(request),
        [("INSERT INTO issues(title, severity, description_md, created_at, updated_at) VALUES (?,?,?,?,?)",
          (body.title, body.severity, body.description_md, stamp, stamp))], ("issue_created", "issue", body.title[:60]))
    return {"id": new_id}


@router.patch("/issues/{issue_id}")
async def patch_issue(request: Request, issue_id: int, body: IssuePatch) -> dict:
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "nothing to change")
    if await asyncio.to_thread(_run, _db(request), "SELECT 1 FROM issues WHERE id=?", (issue_id,), True) is None:
        raise HTTPException(404, "issue not found")
    sets = [f"{k}=?" for k in changes] + ["updated_at=?"]
    args = [*changes.values(), _now()]
    if "status" in changes:
        sets.append("closed_at=?")
        args.append(_now() if changes["status"] in ("resolved", "closed") else None)
    await asyncio.to_thread(_write, _db(request), [(f"UPDATE issues SET {', '.join(sets)} WHERE id=?", (*args, issue_id))],
                            ("issue_updated", "issue", str(issue_id)))
    return {"id": issue_id}


# ---------------------------------------------------------------- projects

class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description_md: str = Field(default="", max_length=MAX_MD)


class ProjectPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["idea", "active", "paused", "done"] | None = None
    description_md: str | None = Field(default=None, max_length=MAX_MD)


class ItemIn(BaseModel):
    kind: Literal["task", "decision"]
    title: str = Field(min_length=1, max_length=200)
    body_md: str = Field(default="", max_length=MAX_MD)


class ItemPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body_md: str | None = Field(default=None, max_length=MAX_MD)
    state: Literal["todo", "doing", "done"] | None = None


@router.get("/projects")
async def list_projects(request: Request) -> dict:
    rows = await asyncio.to_thread(
        _run, _db(request),
        "SELECT p.id, p.title, p.status, p.description_md, p.created_at, p.updated_at, "
        "(SELECT COUNT(*) FROM project_items i WHERE i.project_id=p.id AND i.kind='task'), "
        "(SELECT COUNT(*) FROM project_items i WHERE i.project_id=p.id AND i.kind='task' AND i.state='done') "
        "FROM projects p ORDER BY p.id DESC LIMIT 500")
    return {"items": [dict(zip(("id", "title", "status", "description_md", "created_at", "updated_at", "tasks", "tasks_done"), r)) for r in rows]}


@router.get("/projects/{project_id}")
async def get_project(request: Request, project_id: int) -> dict:
    row = await asyncio.to_thread(_run, _db(request), "SELECT id, title, status, description_md, created_at, updated_at FROM projects WHERE id=?", (project_id,), True)
    if row is None:
        raise HTTPException(404, "project not found")
    items = await asyncio.to_thread(_run, _db(request), "SELECT id, kind, title, body_md, state, created_at FROM project_items WHERE project_id=? ORDER BY id", (project_id,))
    links = await asyncio.to_thread(_run, _db(request), "SELECT id, target_key, relation FROM links WHERE source_kind='project' AND source_id=?", (project_id,))
    return {**dict(zip(("id", "title", "status", "description_md", "created_at", "updated_at"), row)),
            "items": [dict(zip(("id", "kind", "title", "body_md", "state", "created_at"), r)) for r in items],
            "links": [{"id": r[0], "target_key": r[1], "relation": r[2]} for r in links]}


@router.post("/projects")
async def create_project(request: Request, body: ProjectIn) -> dict:
    stamp = _now()
    new_id = await asyncio.to_thread(_write, _db(request),
                                     [("INSERT INTO projects(title, description_md, created_at, updated_at) VALUES (?,?,?,?)",
                                       (body.title, body.description_md, stamp, stamp))], ("project_created", "project", body.title[:60]))
    return {"id": new_id}


@router.patch("/projects/{project_id}")
async def patch_project(request: Request, project_id: int, body: ProjectPatch) -> dict:
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "nothing to change")
    if await asyncio.to_thread(_run, _db(request), "SELECT 1 FROM projects WHERE id=?", (project_id,), True) is None:
        raise HTTPException(404, "project not found")
    sets = [f"{k}=?" for k in changes] + ["updated_at=?"]
    await asyncio.to_thread(_write, _db(request), [(f"UPDATE projects SET {', '.join(sets)} WHERE id=?", (*changes.values(), _now(), project_id))],
                            ("project_updated", "project", str(project_id)))
    return {"id": project_id}


@router.post("/projects/{project_id}/items")
async def add_item(request: Request, project_id: int, body: ItemIn) -> dict:
    if await asyncio.to_thread(_run, _db(request), "SELECT 1 FROM projects WHERE id=?", (project_id,), True) is None:
        raise HTTPException(404, "project not found")
    stamp = _now()
    new_id = await asyncio.to_thread(_write, _db(request),
                                     [("INSERT INTO project_items(project_id, kind, title, body_md, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                                       (project_id, body.kind, body.title, body.body_md, stamp, stamp))], ("project_item_added", "project", str(project_id)))
    return {"id": new_id}


@router.patch("/projects/{project_id}/items/{item_id}")
async def patch_item(request: Request, project_id: int, item_id: int, body: ItemPatch) -> dict:
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "nothing to change")
    if await asyncio.to_thread(_run, _db(request), "SELECT 1 FROM project_items WHERE id=? AND project_id=?", (item_id, project_id), True) is None:
        raise HTTPException(404, "item not found")
    sets = [f"{k}=?" for k in changes] + ["updated_at=?"]
    await asyncio.to_thread(_write, _db(request), [(f"UPDATE project_items SET {', '.join(sets)} WHERE id=?", (*changes.values(), _now(), item_id))])
    return {"id": item_id}


# ---------------------------------------------------------------- links to inventory objects

class LinkIn(BaseModel):
    source_kind: Literal["issue", "project", "document"]
    source_id: int
    target_key: str = Field(min_length=3, max_length=300)
    relation: Literal["related_to_issue", "documents", "related_to"] = "related_to"


@router.post("/links")
async def create_link(request: Request, body: LinkIn) -> dict:
    db_path = _db(request)
    table = {"issue": "issues", "project": "projects", "document": "documents"}[body.source_kind]
    if await asyncio.to_thread(_run, db_path, f"SELECT 1 FROM {table} WHERE id=?", (body.source_id,), True) is None:
        raise HTTPException(404, f"{body.source_kind} not found")
    if await asyncio.to_thread(_run, db_path, "SELECT 1 FROM inventory_objects WHERE stable_key=?", (body.target_key,), True) is None:
        raise HTTPException(422, "target_key is not a known inventory object")
    new_id = await asyncio.to_thread(
        _write, db_path, [("INSERT OR IGNORE INTO links(source_kind, source_id, target_key, relation, created_at) VALUES (?,?,?,?,?)",
                           (body.source_kind, body.source_id, body.target_key, body.relation, _now()))], ("link_created", body.source_kind, str(body.source_id)))
    return {"id": new_id}


@router.delete("/links/{link_id}")
async def delete_link(request: Request, link_id: int) -> dict:
    await asyncio.to_thread(_write, _db(request), [("DELETE FROM links WHERE id=?", (link_id,))], ("link_deleted", "link", str(link_id)))
    return {"deleted": link_id}
