"""Relationship engine: edges between inventory objects with evidence and confidence.

direct_registry edges come from registry ids (exact). static_reference edges come from the static
analysis of automation/script configs. Nothing is guessed: names and templates never create edges.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..storage import db
from .normalize import SENSITIVE_ENTITY_DOMAINS

DERIVED = ("direct_registry", "static_reference")
IMPACT_RELATIONS = ("has_entity", "contains", "triggers_from", "reads_state_of", "controls", "invokes_script",
                    "belongs_to_area", "belongs_to_floor")


def _latest(conn, kind: str) -> list[dict]:
    rows = conn.execute(
        "SELECT v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
        "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.kind=? AND o.deleted_at IS NULL",
        (kind,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def compute_edges(objects: dict[str, list[dict]]) -> set[tuple[str, str, str, str, str]]:
    """Returns {(from_key, to_key, relation, evidence_type, confidence)}."""
    edges: set[tuple[str, str, str, str, str]] = set()
    direct = ("direct_registry", "direct_registry")
    static = ("static_reference", "static_reference")
    device_keys = {d["id"] for d in objects["device"]}

    for area in objects["area"]:
        if area.get("floor_id"):
            edges.add((f"ha:area:{area['id']}", f"ha:floor:{area['floor_id']}", "belongs_to_floor", *direct))
    for device in objects["device"]:
        key = f"ha:device:{device['id']}"
        if device.get("area_id"):
            edges.add((key, f"ha:area:{device['area_id']}", "belongs_to_area", *direct))
        parent = device.get("parent_device_id")
        if parent and parent in device_keys:
            edges.add((f"ha:device:{parent}", key, "contains", *direct))
    for entity in objects["entity"]:
        key = f"ha:entity:{entity['id']}"
        if entity.get("device_id") and entity["device_id"] in device_keys:
            edges.add((f"ha:device:{entity['device_id']}", key, "has_entity", *direct))
        if entity.get("area_id"):
            edges.add((key, f"ha:area:{entity['area_id']}", "belongs_to_area", *direct))
        if entity.get("platform"):
            edges.add((key, f"ha:integration:{entity['platform']}", "registered_via", *direct))

    script_ids = {s["id"] for s in objects["script"]}
    for kind in ("automation", "script"):
        for item in objects[kind]:
            if item.get("config") != "collected":
                continue
            key = f"ha:{kind}:{item['id']}"
            for relation, section in (("triggers_from", "trigger"), ("reads_state_of", "condition"), ("controls", "action")):
                for entity_id in item["refs"].get(section, []):
                    edges.add((key, f"ha:entity:{entity_id}", relation, *static))
            for device_id in item.get("devices", []):
                edges.add((key, f"ha:device:{device_id}", "controls", *static))
            for area_id in item.get("areas", []):
                edges.add((key, f"ha:area:{area_id}", "controls", *static))
            for service in item.get("services", []):
                if service.startswith("script.") and service in script_ids:
                    edges.add((key, f"ha:script:{service}", "invokes_script", *static))
    return edges


def rebuild(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        objects = {k: _latest(conn, k) for k in ("device", "entity", "area", "floor", "automation", "script")}
        edges = compute_edges(objects)
        # microseconds: two rebuilds within one second must still be told apart, or stale edges would survive
        stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        conn.execute("BEGIN")
        for from_key, to_key, relation, evidence, confidence in edges:
            conn.execute(
                "INSERT INTO relationships(from_key, to_key, relation, evidence_type, confidence, first_seen_at, last_seen_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(from_key, to_key, relation) DO UPDATE SET last_seen_at=excluded.last_seen_at, "
                "evidence_type=excluded.evidence_type, confidence=excluded.confidence",
                (from_key, to_key, relation, evidence, confidence, stamp, stamp))
        conn.execute("DELETE FROM relationships WHERE confidence IN ('direct_registry','static_reference') AND last_seen_at < ?", (stamp,))
        conn.execute("COMMIT")
        return {"edges": len(edges)}
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _known_key(conn, key: str) -> bool:
    if key.startswith("ha:integration:"):
        return True
    return conn.execute("SELECT 1 FROM inventory_objects WHERE stable_key=? AND deleted_at IS NULL", (key,)).fetchone() is not None


def relations_of(db_path: Path, key: str) -> dict:
    conn = db.connect(db_path)
    try:
        def rows(sql):
            return [{"from": r[0], "to": r[1], "relation": r[2], "evidence": r[3], "confidence": r[4]}
                    for r in conn.execute(sql, (key,))]
        cols = "from_key, to_key, relation, evidence_type, confidence"
        outgoing = rows(f"SELECT {cols} FROM relationships WHERE from_key=? ORDER BY relation, to_key LIMIT 500")
        incoming = rows(f"SELECT {cols} FROM relationships WHERE to_key=? ORDER BY relation, from_key LIMIT 500")
        links = [{"source_kind": r[0], "source_id": r[1], "relation": r[2]} for r in conn.execute(
            "SELECT source_kind, source_id, relation FROM links WHERE target_key=?", (key,))]
        exists = _known_key(conn, key)
    finally:
        conn.close()
    return {"key": key, "exists": exists, "outgoing": outgoing, "incoming": incoming, "links": links}


def impact_of(db_path: Path, key: str) -> dict:
    """What may be affected if this object changes. A hint, not a guarantee."""
    rel = relations_of(db_path, key)
    conn = db.connect(db_path)
    try:
        affected, unverified = [], 0
        for edge in rel["incoming"] + rel["outgoing"]:
            if edge["relation"] not in IMPACT_RELATIONS:
                continue
            other = edge["from"] if edge["to"] == key else edge["to"]
            if not _known_key(conn, other):
                continue
            affected.append({"key": other, "relation": edge["relation"], "confidence": edge["confidence"],
                             "direction": "uses_this" if edge["to"] == key else "used_by_this"})
        # automations that are not readable cannot be ruled out
        unverified = conn.execute(
            "SELECT COUNT(*) FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
            "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) "
            "WHERE o.kind IN ('automation','script') AND o.deleted_at IS NULL AND json_extract(v.redacted_json,'$.config')!='collected'"
        ).fetchone()[0]
    finally:
        conn.close()
    return {"key": key, "affected": affected, "unverified_automations": unverified,
            "note": "Hint only: automations whose config is not readable (YAML, denied) are counted as unverified, never as unaffected."}


def is_sensitive_domain(entity_id: str) -> bool:
    return entity_id.split(".", 1)[0] in SENSITIVE_ENTITY_DOMAINS
