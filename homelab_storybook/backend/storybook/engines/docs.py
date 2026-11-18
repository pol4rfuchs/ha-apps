"""Deterministic page generation. Generated text and user notes are stored separately."""
from __future__ import annotations

import json
from pathlib import Path

from ..storage import db
from .capability import now_iso

TEMPLATE_VERSION = 1


def _latest(conn, kind: str, deleted: bool = False) -> list[tuple[int, dict]]:
    rows = conn.execute(
        "SELECT o.id, v.redacted_json, o.deleted_at FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id "
        "WHERE o.kind=? AND o.deleted_at IS " + ("NOT NULL" if deleted else "NULL") + " AND "
        "v.snapshot_id=(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) "
        "ORDER BY o.display_name, o.stable_key", (kind,)).fetchall()
    return [(r[0], {**json.loads(r[1]), "_deleted_at": r[2]}) for r in rows]


def _cell(value) -> str:
    return str(value if value not in (None, "") else "not available").replace("|", "\\|").replace("\n", " ")


def _upsert(conn, slug: str, doc_type: str, title: str, markdown: str, object_id: int | None) -> None:
    stamp = now_iso()
    # user_markdown is deliberately not part of the UPDATE: notes are never overwritten.
    conn.execute(
        "INSERT INTO documents(object_id, doc_type, title, slug, generated_markdown, template_version, generated_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET "
        "title=excluded.title, generated_markdown=excluded.generated_markdown, template_version=excluded.template_version, "
        "generated_at=excluded.generated_at, object_id=excluded.object_id",  # updated_at only tracks note edits
        (object_id, doc_type, title, slug, markdown, TEMPLATE_VERSION, stamp, stamp))


def generate(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        areas = {a["id"]: a for _, a in _latest(conn, "area")}
        devices = _latest(conn, "device")
        entities = [e for _, e in _latest(conn, "entity")]
        by_device: dict[str, list[dict]] = {}
        for entity in entities:
            if entity.get("device_id"):
                by_device.setdefault(entity["device_id"], []).append(entity)
        core_objects = _latest(conn, "system")
        excluded = conn.execute("SELECT value_redacted_json FROM settings WHERE key='counts:entity'").fetchone()
        core_info = core_objects[0][1] if core_objects else {}
        excluded_count = json.loads(excluded[0]).get("excluded_sensitive") if excluded else None

        conn.execute("BEGIN")
        system = [
            "# System overview", "",
            f"- Home Assistant Core version: {_cell(core_info.get('version'))}",
            f"- Devices (stored): {len(devices)}",
            f"- Entities (stored): {len(entities)}",
            f"- Areas: {len(areas)}",
            f"- Automations / scripts (stored): {len(_latest(conn, 'automation'))} / {len(_latest(conn, 'script'))}",
            f"- Entities excluded as sensitive (not stored): {_cell(excluded_count)}",
            "", "Source: Home Assistant WebSocket registries. Missing values mean the source did not provide them.",
        ]
        _upsert(conn, "system", "system", "System overview", "\n".join(system), core_objects[0][0] if core_objects else None)

        for object_id, device in devices:
            area = areas.get(device.get("area_id") or "", {})
            lines = [
                f"# {_cell(device.get('name'))}", "",
                f"- Manufacturer / model: {_cell(device.get('manufacturer'))} / {_cell(device.get('model'))}",
                f"- Home Assistant device ID: {device['id']}",
                f"- Area: {_cell(area.get('name'))}",
                f"- Disabled by: {_cell(device.get('disabled_by'))}",
                "", "## Entities", "", "| Entity | Integration | Disabled |", "|---|---|---|",
            ]
            for entity in sorted(by_device.get(device["id"], []), key=lambda e: e["id"]):
                lines.append(f"| {_cell(entity['id'])} | {_cell(entity.get('platform'))} | {_cell(entity.get('disabled_by'))} |")
            if not by_device.get(device["id"]):
                lines.append("| not available | | |")
            used_by = sorted({r[0] for r in conn.execute(
                "SELECT from_key FROM relationships WHERE relation IN ('controls','triggers_from','reads_state_of') AND "
                "(to_key=? OR to_key IN (SELECT to_key FROM relationships WHERE from_key=? AND relation='has_entity'))",
                (f"ha:device:{device['id']}", f"ha:device:{device['id']}"))})
            lines += ["", "## Used by automations (static references)", ""]
            lines += [f"- {k.split(':', 2)[2]}" for k in used_by] or ["- none found (YAML automations are not readable)"]
            _upsert(conn, f"device-{device['id']}", "device", _cell(device.get("name")), "\n".join(lines), object_id)
        for kind, label in (("automation", "Automation"), ("script", "Script")):
            for object_id, item in _latest(conn, kind):
                refs = item.get("refs", {})
                lines = [f"# {_cell(item.get('name'))}", "", f"- {label} entity: {item['id']}",
                         f"- Configuration: {_cell(item.get('config'))}"]
                if item.get("config") == "collected":
                    for section, title in (("trigger", "Triggers"), ("condition", "Conditions"), ("action", "Actions")):
                        lines += ["", f"## {title} (entities)", ""] + ([f"- {e}" for e in refs.get(section, [])] or ["- none"])
                    lines += ["", f"- Devices referenced: {len(item.get('devices', []))}",
                              f"- Services used: {', '.join(item.get('services', [])) or 'none'}",
                              f"- Dynamic references that could not be resolved: {item.get('unresolved', 0)}"]
                else:
                    lines += ["", "The configuration is not readable through the API (YAML based or not permitted). "
                              "References are not collected, nothing is assumed."]
                _upsert(conn, f"{kind}-{item['id']}", kind, _cell(item.get("name") or item["id"]), "\n".join(lines), object_id)
        for object_id, device in _latest(conn, "device", deleted=True):
            lines = [f"# {_cell(device.get('name'))}", "",
                     f"> Removed from Home Assistant (confirmed by repeated scans) on {_cell(device['_deleted_at'])}.",
                     "", f"- Manufacturer / model: {_cell(device.get('manufacturer'))} / {_cell(device.get('model'))}",
                     f"- Home Assistant device ID: {device['id']}"]
            _upsert(conn, f"device-{device['id']}", "device", _cell(device.get("name")), "\n".join(lines), object_id)
        conn.execute("COMMIT")
        total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return {"documents": total, "devices": len(devices), "entities": len(entities)}
