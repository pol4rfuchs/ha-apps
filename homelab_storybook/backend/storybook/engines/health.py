"""Documentation Health: two separate numbers, never mixed.

Discovery coverage: how many of the probed data sources the app could reach (denied ones stay in the denominator).
Documentation quality: how well the already inventoried, documented objects are documented (always with n).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..storage import db
from .capability import now_iso

STALE_FULL_HOURS = 48
STALE_PARTIAL_DAYS = 7

WEIGHTS = {"identity": 25, "fresh_sync": 25, "metadata": 20, "relationships": 15, "note": 15}
REQUIRED = {
    "device": ("name", "manufacturer", "model", "area_id"),
    "automation": ("name", "unique_id"),
    "script": ("name",),
    "system": ("version",),
}
FACTOR_TEXT = {
    "identity": "Object has a stable key, a named source and a generation time.",
    "fresh_sync": "Last successful sync within 48 h (full), within 7 days (half), older (none).",
    "metadata": "Share of the required fields for this kind that the source provided.",
    "relationships": "At least one verified relationship, only where it applies (devices; automations with a readable config).",
    "note": "You wrote a note, or marked the page as needing none.",
}


def _age_hours(stamp: str | None) -> float | None:
    if not stamp:
        return None
    try:
        return (datetime.now(timezone.utc) - datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600
    except ValueError:
        return None


def score_object(kind: str, data: dict, last_seen: str | None, has_relation: bool, relation_applies: bool,
                 note_done: bool) -> tuple[float, dict]:
    """Returns (score 0-100, factor details). Not-applicable factors are left out of the denominator."""
    factors: dict[str, dict] = {}
    factors["identity"] = {"earned": WEIGHTS["identity"], "max": WEIGHTS["identity"]}
    age = _age_hours(last_seen)
    if age is None:
        fresh = 0
    elif age <= STALE_FULL_HOURS:
        fresh = WEIGHTS["fresh_sync"]
    elif age <= STALE_PARTIAL_DAYS * 24:
        fresh = WEIGHTS["fresh_sync"] / 2
    else:
        fresh = 0
    factors["fresh_sync"] = {"earned": fresh, "max": WEIGHTS["fresh_sync"], "age_hours": None if age is None else round(age, 1)}
    required = REQUIRED.get(kind, ())
    present = sum(1 for f in required if data.get(f) not in (None, "", []))
    meta = WEIGHTS["metadata"] * (present / len(required)) if required else WEIGHTS["metadata"]
    factors["metadata"] = {"earned": round(meta, 2), "max": WEIGHTS["metadata"],
                           "missing": [f for f in required if data.get(f) in (None, "", [])]}
    if relation_applies:
        factors["relationships"] = {"earned": WEIGHTS["relationships"] if has_relation else 0, "max": WEIGHTS["relationships"]}
    factors["note"] = {"earned": WEIGHTS["note"] if note_done else 0, "max": WEIGHTS["note"]}
    earned = sum(f["earned"] for f in factors.values())
    maximum = sum(f["max"] for f in factors.values())
    return round(100 * earned / maximum, 1), factors


def recompute(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        stamp = now_iso()
        docs = conn.execute(
            "SELECT d.id, d.user_markdown, d.no_note_needed, o.stable_key, o.kind, o.last_seen_at, v.redacted_json "
            "FROM documents d JOIN inventory_objects o ON o.id=d.object_id AND o.deleted_at IS NULL "
            "JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
            "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE d.origin='generated'").fetchall()
        conn.execute("BEGIN")
        conn.execute("DELETE FROM document_health WHERE document_id NOT IN (SELECT id FROM documents WHERE origin='generated')")
        for doc_id, user_md, no_note, key, kind, last_seen, raw in docs:
            data = json.loads(raw)
            has_rel = conn.execute("SELECT 1 FROM relationships WHERE (from_key=? OR to_key=?) AND relation IN "
                                   "('has_entity','belongs_to_area','triggers_from','reads_state_of','controls','invokes_script') LIMIT 1",
                                   (key, key)).fetchone() is not None
            applies = kind == "device" or (kind == "automation" and data.get("config") == "collected")
            score, factors = score_object(kind, data, last_seen, has_rel, applies, bool(user_md.strip()) or bool(no_note))
            conn.execute(
                "INSERT INTO document_health(document_id, quality_score, factors_json, computed_at) VALUES (?,?,?,?) "
                "ON CONFLICT(document_id) DO UPDATE SET quality_score=excluded.quality_score, factors_json=excluded.factors_json, "
                "computed_at=excluded.computed_at", (doc_id, score, json.dumps({"kind": kind, **factors}), stamp))
        counts = dict(conn.execute(
            "SELECT status, COUNT(*) FROM source_capabilities GROUP BY status").fetchall())
        total = sum(counts.values())
        supported = counts.get("supported", 0)
        conn.execute(
            "INSERT INTO coverage_snapshots(collected_at, supported, denied, unknown, unavailable, not_collected, score) VALUES (?,?,?,?,?,?,?)",
            (stamp, supported, counts.get("permission_denied", 0), counts.get("unknown", 0),
             counts.get("unavailable", 0) + counts.get("unsupported", 0), counts.get("not_collected", 0),
             round(100 * supported / total, 1) if total else None))
        conn.execute("DELETE FROM coverage_snapshots WHERE id NOT IN (SELECT id FROM coverage_snapshots ORDER BY id DESC LIMIT 100)")
        conn.execute("COMMIT")
        return {"documents_scored": len(docs)}
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def summary(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        rows = conn.execute("SELECT h.quality_score, json_extract(h.factors_json,'$.kind') FROM document_health h").fetchall()
        caps = conn.execute("SELECT status, COUNT(*) FROM source_capabilities GROUP BY status").fetchall()
        proposed = conn.execute("SELECT COUNT(*) FROM changes WHERE review_state='proposed'").fetchone()[0]
    finally:
        conn.close()
    counts = {s: c for s, c in caps}
    total = sum(counts.values())
    by_kind: dict[str, dict] = {}
    for score, kind in rows:
        entry = by_kind.setdefault(kind, {"n": 0, "sum": 0.0})
        entry["n"] += 1
        entry["sum"] += score
    quality = round(sum(s for s, _ in rows) / len(rows), 1) if rows else None
    return {
        "coverage": {"percent": round(100 * counts.get("supported", 0) / total, 1) if total else None, "counts": counts,
                     "note": "Denied and unavailable sources stay in the denominator. 100 % is only possible if every probed source is reachable."},
        "quality": {"percent": quality, "n": len(rows),
                    "by_kind": {k: {"n": v["n"], "percent": round(v["sum"] / v["n"], 1)} for k, v in by_kind.items()},
                    "note": "Only inventoried, documented objects are scored. It says nothing about devices Home Assistant did not report."},
        "factors": [{"id": k, "weight": WEIGHTS[k], "description": FACTOR_TEXT[k]} for k in WEIGHTS],
        "unreviewed_changes": proposed,
    }


def findings(db_path: Path) -> list[dict]:
    """Rule based findings with evidence. Rules that need data the app does not have yet are not reported.

    `title` is the English text; the UI builds its own text from `rule` and `params`.
    """
    conn = db.connect(db_path)
    out: list[dict] = []
    try:
        for source, capability, status, checked, detail in conn.execute(
                "SELECT s.kind, c.capability, c.status, c.checked_at, c.detail_safe FROM source_capabilities c JOIN sources s ON s.id=c.source_id"):
            if status == "permission_denied":
                out.append({"rule": "permission_denied", "severity": "info", "title": f"{source}/{capability} is not permitted",
                            "params": {"source": f"{source}/{capability}"},
                            "evidence": {"checked_at": checked, "detail": detail}})
            elif status in ("unsupported", "unavailable"):
                # Automations that only exist in YAML have no config API. That is a normal setup, not a fault.
                severity = "info" if detail == "yaml_or_no_config_api" else "warning"
                out.append({"rule": "missing_source", "severity": severity, "title": f"{source}/{capability} is {status}",
                            "params": {"source": f"{source}/{capability}", "status": status},
                            "evidence": {"checked_at": checked, "detail": detail}})
        for kind, count in conn.execute(
                "SELECT kind, COUNT(*) FROM inventory_objects WHERE deleted_at IS NULL AND last_seen_at < ? GROUP BY kind",
                ((datetime.now(timezone.utc) - timedelta(hours=STALE_FULL_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ"),)):
            out.append({"rule": "stale_source", "severity": "warning", "title": f"{count} {kind} object(s) not confirmed for 48 h",
                        "params": {"count": count, "kind": kind},
                        "evidence": {"kind": kind, "count": count}})
        orphans = conn.execute(
            "SELECT o.stable_key FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
            "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.kind='entity' AND o.deleted_at IS NULL "
            "AND json_extract(v.redacted_json,'$.device_id') IS NULL AND json_extract(v.redacted_json,'$.area_id') IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM relationships r WHERE r.to_key=o.stable_key AND r.relation IN ('triggers_from','reads_state_of','controls')) "
            "AND json_extract(v.redacted_json,'$.platform') NOT IN ('automation','script','scene')").fetchall()
        if orphans:
            out.append({"rule": "orphan_entity", "severity": "info", "title": f"{len(orphans)} entities have no device, area or known user",
                        "params": {"count": len(orphans)},
                        "evidence": {"count": len(orphans), "sample": [r[0] for r in orphans[:20]]}})
        entity_ids = {r[0] for r in conn.execute("SELECT stable_key FROM inventory_objects WHERE kind='entity' AND deleted_at IS NULL")}
        for key, raw in conn.execute(
                "SELECT o.stable_key, v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
                "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.kind IN ('automation','script') AND o.deleted_at IS NULL"):
            item = json.loads(raw)
            if item.get("config") != "collected":
                continue
            missing = sorted({f"ha:entity:{e}" for sec in item["refs"].values() for e in sec
                              if f"ha:entity:{e}" not in entity_ids and e.split(".", 1)[0] not in
                              ("person", "device_tracker", "camera", "alarm_control_panel", "lock", "geo_location")})
            if missing or item.get("unresolved"):
                out.append({"rule": "unresolved_dependency", "severity": "warning", "object_key": key,
                            "title": f"{item.get('name') or key}: references not in the entity registry, or dynamic templates",
                            "params": {"name": item.get("name") or key},
                            "evidence": {"missing_entities": missing[:20], "unresolved_templates": item.get("unresolved", 0)}})
        proposed = conn.execute("SELECT COUNT(*) FROM changes WHERE review_state='proposed'").fetchone()[0]
        if proposed:
            out.append({"rule": "unreviewed_change", "severity": "info", "title": f"{proposed} change(s) wait for review",
                        "params": {"count": proposed},
                        "evidence": {"count": proposed}})
    finally:
        conn.close()
    order = {"warning": 0, "info": 1}
    return sorted(out, key=lambda f: (order.get(f["severity"], 2), f["rule"], f["title"]))
