"""Baseline snapshot: collect registries once, store normalized and redacted data.

The first scan is a baseline: it creates inventory objects and versions but never any
change entries. A failed domain keeps previously stored data untouched.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from ..collectors.core_ws import CoreWebSocket, WsAuthError, WsCommandError
from ..security.allowlist import ReadOnlyTransport
from ..storage import db
from . import normalize as n
from .capability import now_iso

log = logging.getLogger("storybook.baseline")

DOMAINS = (
    ("floor", "config/floor_registry/list", n.normalize_floors),
    ("area", "config/area_registry/list", n.normalize_areas),
    ("label", "config/label_registry/list", n.normalize_labels),
    ("device", "config/device_registry/list", n.normalize_devices),
)


def _failure_code(exc: BaseException) -> str:
    if isinstance(exc, WsCommandError):
        return {"unauthorized": "permission_denied", "unknown_command": "unsupported"}.get(exc.code, "unavailable")
    if isinstance(exc, n.SchemaIncompatible):
        return "schema_incompatible"
    if isinstance(exc, WsAuthError):
        return "permission_denied"
    return "unavailable"


def _baseline_done(conn, domain: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM snapshots WHERE domain=? AND kind='baseline' AND status='completed'", (domain,)
    ).fetchone() is not None


def _store(db_path: Path, domain: str, kind: str, items: list[dict], extra_count: dict | None = None) -> int:
    conn = db.connect(db_path)
    try:
        stamp = now_iso()
        conn.execute("BEGIN")
        snap = conn.execute(
            "INSERT INTO snapshots(domain, kind, started_at, completed_at, status, item_count) VALUES (?,?,?,?,?,?)",
            (domain, kind, stamp, stamp, "completed", len(items))).lastrowid
        for item in items:
            key = f"ha:{domain}:{item['id']}"
            conn.execute(
                "INSERT INTO inventory_objects(stable_key, kind, display_name, first_seen_at, last_seen_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT(stable_key) DO UPDATE SET "
                "last_seen_at=excluded.last_seen_at, display_name=excluded.display_name, deleted_at=NULL",
                (key, domain, item.get("name"), stamp, stamp))
            object_id = conn.execute("SELECT id FROM inventory_objects WHERE stable_key=?", (key,)).fetchone()[0]
            conn.execute(
                "INSERT INTO inventory_versions(object_id, snapshot_id, schema_version, redacted_json, fingerprint) "
                "VALUES (?,?,?,?,?)",
                (object_id, snap, n.SCHEMA_VERSION, n.canonical_json(item), n.fingerprint(item)))
        if extra_count is not None:
            conn.execute(
                "INSERT INTO settings(key, value_redacted_json, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value_redacted_json=excluded.value_redacted_json, updated_at=excluded.updated_at",
                (f"counts:{domain}", json.dumps(extra_count), stamp))
        conn.execute("COMMIT")
        return snap
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _record_failure(db_path: Path, domain: str, kind: str, code: str) -> None:
    conn = db.connect(db_path)
    try:
        stamp = now_iso()
        conn.execute("INSERT INTO snapshots(domain, kind, started_at, completed_at, status, error_code) "
                     "VALUES (?,?,?,?,'failed',?)", (domain, kind, stamp, stamp, code))
    finally:
        conn.close()


async def collect(transport: ReadOnlyTransport, db_path: Path, kind: str = "baseline") -> dict:
    """Collect all domains. Returns {domain: 'completed'|'skipped'|<failure code>}."""
    outcome: dict[str, str] = {}
    conn = db.connect(db_path)
    try:
        done = {d for d, *_ in DOMAINS} | {"entity"}
        done = {d for d in done if kind == "baseline" and _baseline_done(conn, d)}
    finally:
        conn.close()
    try:
        async with CoreWebSocket(transport) as ws:
            for domain, command, normalizer in DOMAINS:
                if domain in done:
                    outcome[domain] = "skipped"
                    continue
                try:
                    items = normalizer(await ws.command(command))
                    await asyncio.to_thread(_store, db_path, domain, kind, items)
                    outcome[domain] = "completed"
                except Exception as exc:  # noqa: BLE001 - one domain failing must not stop the others
                    outcome[domain] = _failure_code(exc)
                    await asyncio.to_thread(_record_failure, db_path, domain, kind, outcome[domain])
            if "entity" in done:
                outcome["entity"] = "skipped"
            else:
                try:
                    kept, excluded = n.normalize_entities(await ws.command("config/entity_registry/list"))
                    await asyncio.to_thread(_store, db_path, "entity", kind, kept, {"excluded_sensitive": excluded})
                    outcome["entity"] = "completed"
                except Exception as exc:  # noqa: BLE001
                    outcome["entity"] = _failure_code(exc)
                    await asyncio.to_thread(_record_failure, db_path, "entity", kind, outcome["entity"])
            try:
                config = await ws.command("get_config")
                info = {"version": str(config.get("version", "")), "components": len(config.get("components") or [])}
                conn = db.connect(db_path)
                try:
                    conn.execute(
                        "INSERT INTO settings(key, value_redacted_json, updated_at) VALUES ('core_info', ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value_redacted_json=excluded.value_redacted_json, updated_at=excluded.updated_at",
                        (json.dumps(info), now_iso()))
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001 - optional enrichment
                pass
    except Exception as exc:  # noqa: BLE001 - handshake failure
        log.warning("Baseline collection could not connect: %s", type(exc).__name__)
        code = _failure_code(exc)
        for domain in [d for d, *_ in DOMAINS] + ["entity"]:
            if domain not in done:
                outcome[domain] = code
                await asyncio.to_thread(_record_failure, db_path, domain, kind, code)
    return outcome
