"""Local full text search (SQLite FTS5). The index only holds data that is already stored; it is rebuilt from
clean data, so removed content disappears from results."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..storage import db

MAX_BODY = 4000
_WORD = re.compile(r"[\w.:\-]+", re.UNICODE)


def _strings(value, out: list[str], depth: int = 0) -> None:
    if depth > 3:
        return
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for item in value[:200]:
            _strings(item, out, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key != "config":
                _strings(item, out, depth + 1)


def reindex_inventory(db_path: Path) -> int:
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM search_index WHERE source='inventory'")
        count = 0
        for key, kind, name, raw in conn.execute(
                "SELECT o.stable_key, o.kind, o.display_name, v.redacted_json FROM inventory_objects o JOIN inventory_versions v "
                "ON v.object_id=o.id AND v.snapshot_id=(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) "
                "WHERE o.deleted_at IS NULL").fetchall():
            parts: list[str] = []
            _strings(json.loads(raw), parts)
            conn.execute("INSERT INTO search_index(source, kind, key, title, body) VALUES ('inventory',?,?,?,?)",
                         (kind, key, name or key, " ".join(parts)[:MAX_BODY]))
            count += 1
        conn.execute("COMMIT")
        return count
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def reindex_user(db_path: Path) -> int:
    """Pages (generated and own), issues, projects and their items."""
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM search_index WHERE source='user'")
        count = 0

        def add(kind, key, title, body):
            nonlocal count
            conn.execute("INSERT INTO search_index(source, kind, key, title, body) VALUES ('user',?,?,?,?)", (kind, key, title, (body or "")[:MAX_BODY]))
            count += 1

        for doc_id, doc_type, title, generated, notes in conn.execute("SELECT id, doc_type, title, generated_markdown, user_markdown FROM documents").fetchall():
            add(doc_type, f"doc:{doc_id}", title, f"{notes}\n{generated}")
        for issue_id, title, desc, res in conn.execute("SELECT id, title, description_md, resolution_md FROM issues").fetchall():
            add("issue", f"issue:{issue_id}", title, f"{desc}\n{res}")
        for pid, title, desc in conn.execute("SELECT id, title, description_md FROM projects").fetchall():
            items = " ".join(f"{t} {b}" for t, b in conn.execute("SELECT title, body_md FROM project_items WHERE project_id=?", (pid,)))
            add("project", f"project:{pid}", title, f"{desc}\n{items}")
        conn.execute("COMMIT")
        return count
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def ensure_index(db_path: Path) -> bool:
    """Fills an empty index from the stored data. Needed after an upgrade that introduced the index."""
    conn = db.connect(db_path)
    try:
        indexed = conn.execute("SELECT COUNT(*) FROM search_index").fetchone()[0]
        stored = conn.execute("SELECT (SELECT COUNT(*) FROM inventory_objects) + (SELECT COUNT(*) FROM documents)").fetchone()[0]
    finally:
        conn.close()
    if indexed == 0 and stored > 0:
        reindex_all(db_path)
        return True
    return False


def reindex_all(db_path: Path) -> dict:
    return {"inventory": reindex_inventory(db_path), "user": reindex_user(db_path)}


def to_match(query: str) -> str | None:
    """Turns free text into a safe FTS5 query: every word is quoted, the last one is a prefix. No operators."""
    words = _WORD.findall(query or "")[:8]
    if not words:
        return None
    quoted = ['"' + w.replace('"', '""') + '"' for w in words]
    quoted[-1] += "*"
    return " ".join(quoted)


def query(db_path: Path, text: str, limit: int = 30) -> list[dict]:
    match = to_match(text)
    if not match:
        return []
    conn = db.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT source, kind, key, title, snippet(search_index, 4, '[', ']', '...', 14) FROM search_index "
            "WHERE search_index MATCH ? ORDER BY rank LIMIT ?", (match, max(1, min(limit, 100)))).fetchall()
    finally:
        conn.close()
    return [{"source": r[0], "kind": r[1], "key": r[2], "title": r[3], "snippet": r[4]} for r in rows]
