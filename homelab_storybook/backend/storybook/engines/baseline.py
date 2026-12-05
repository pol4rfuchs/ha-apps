"""Collect registries, store normalized and redacted data, and detect changes.

A domain without any earlier completed snapshot is a baseline: objects and versions are
created, but no change entries. Later scans compare against the stored state:

- a new key is `added`, a different fingerprint yields typed changes;
- an object missing from a successful full scan is only removed after
  REMOVAL_CONFIRM_SCANS consecutive misses;
- a failed domain changes nothing (no removals, no versions) and is recorded as failed.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from ..collectors.core_rest import capability_from_stats, collect_configs
from ..collectors.core_ws import CoreWebSocket, WsAuthError, WsCommandError
from ..security.allowlist import ReadOnlyTransport
from ..storage import db
from . import normalize as n
from .capability import ProbeResult, now_iso, save_probes

log = logging.getLogger("storybook.scan")

REMOVAL_CONFIRM_SCANS = 2

DOMAINS = (
    ("system", "get_config", n.normalize_system),
    ("floor", "config/floor_registry/list", n.normalize_floors),
    ("area", "config/area_registry/list", n.normalize_areas),
    ("label", "config/label_registry/list", n.normalize_labels),
    ("device", "config/device_registry/list", n.normalize_devices),
)
ALL_DOMAINS = tuple(d for d, *_ in DOMAINS) + ("entity", "automation", "script")


def _failure_code(exc: BaseException) -> str:
    if isinstance(exc, WsCommandError):
        return {"unauthorized": "permission_denied", "unknown_command": "unsupported"}.get(exc.code, "unavailable")
    if isinstance(exc, n.SchemaIncompatible):
        return "schema_incompatible"
    if isinstance(exc, WsAuthError):
        return "permission_denied"
    return "unavailable"


def classify(domain: str, before: dict, after: dict) -> list[tuple[str, dict, dict]]:
    """Typed changes between two normalized versions: [(type, before_fields, after_fields)]."""
    out: list[tuple[str, dict, dict]] = []
    used: set[str] = set()
    if domain in ("automation", "script"):
        if before.get("name") != after.get("name"):
            out.append(("renamed", {"name": before.get("name")}, {"name": after.get("name")}))
        rest = sorted(f for f in set(before) | set(after) if f != "name" and before.get(f) != after.get(f))
        if rest:
            out.append(("automation_modified", {f: before.get(f) for f in rest}, {f: after.get(f) for f in rest}))
        return out

    def take(change_type: str, fields: tuple[str, ...]) -> None:
        changed = [f for f in fields if before.get(f) != after.get(f)]
        if changed:
            out.append((change_type, {f: before.get(f) for f in changed}, {f: after.get(f) for f in changed}))
            used.update(changed)

    take("version_changed", ("version",))
    take("renamed", ("name",))
    take("moved_area", ("area_id",))
    take("integration_changed", ("platform", "config_entry_ids", "primary_config_entry"))
    take("entity_disabled", ("disabled_by", "hidden_by") if domain == "entity" else ())
    take("relationship_changed", ("device_id", "parent_device_id"))
    rest = [f for f in set(before) | set(after) if f not in used and before.get(f) != after.get(f)]
    if rest:
        out.append(("modified", {f: before.get(f) for f in sorted(rest)}, {f: after.get(f) for f in sorted(rest)}))
    return out


def create_run(db_path: Path, reason: str) -> int:
    conn = db.connect(db_path)
    try:
        return conn.execute("INSERT INTO collection_runs(reason, state, started_at) VALUES (?, 'running', ?)",
                            (reason, now_iso())).lastrowid
    finally:
        conn.close()


def finish_run(db_path: Path, run_id: int, outcome: dict) -> None:
    conn = db.connect(db_path)
    try:
        counts = {"domains": outcome,
                  "changes": conn.execute("SELECT COUNT(*) FROM changes WHERE run_id=?", (run_id,)).fetchone()[0]}
        ok = any(o == "completed" for o in outcome.values())
        conn.execute("UPDATE collection_runs SET state=?, finished_at=?, counts_json=? WHERE id=?",
                     ("completed" if ok else "failed", now_iso(), json.dumps(counts), run_id))
    finally:
        conn.close()


def _baseline_done(conn, domain: str) -> bool:
    return conn.execute("SELECT 1 FROM snapshots WHERE domain=? AND status='completed'", (domain,)).fetchone() is not None


def _apply(db_path: Path, domain: str, reason: str, run_id: int, items: list[dict], extra: dict | None = None) -> int:
    """Store one domain in a single transaction and record changes. Returns the number of changes."""
    conn = db.connect(db_path)
    changes = 0
    try:
        stamp = now_iso()
        conn.execute("BEGIN")
        baseline = not _baseline_done(conn, domain)
        kind = "baseline" if baseline else ("manual" if reason == "manual" else "scheduled")
        snap = conn.execute(
            "INSERT INTO snapshots(domain, kind, started_at, completed_at, status, item_count, run_id) "
            "VALUES (?,?,?,?,'completed',?,?)", (domain, kind, stamp, stamp, len(items), run_id)).lastrowid

        existing = {}
        for row in conn.execute(
                "SELECT o.stable_key, o.id, o.missing_scans, o.deleted_at, v.fingerprint, v.redacted_json, v.schema_version "
                "FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
                "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.kind=?", (domain,)):
            existing[row[0]] = row[1:]

        def record(key, object_id, change_type, before, after):
            nonlocal changes
            if baseline:
                return
            changes += 1
            conn.execute(
                "INSERT INTO changes(run_id, snapshot_id, object_id, stable_key, class, type, before_json, after_json, first_seen_at) "
                "VALUES (?,?,?,?,'inventory_change',?,?,?,?)",
                (run_id, snap, object_id, key, change_type,
                 None if before is None else n.canonical_json(before), None if after is None else n.canonical_json(after), stamp))

        seen = set()
        for item in items:
            key = f"ha:{domain}:{item['id']}"
            seen.add(key)
            fp = n.fingerprint(item)
            if key not in existing:
                object_id = conn.execute(
                    "INSERT INTO inventory_objects(stable_key, kind, display_name, first_seen_at, last_seen_at) VALUES (?,?,?,?,?)",
                    (key, domain, item.get("name"), stamp, stamp)).lastrowid
                conn.execute("INSERT INTO inventory_versions(object_id, snapshot_id, schema_version, redacted_json, fingerprint) "
                             "VALUES (?,?,?,?,?)", (object_id, snap, n.SCHEMA_VERSION, n.canonical_json(item), fp))
                record(key, object_id, "added", None, item)
                continue
            object_id, missing, deleted_at, old_fp, old_json, old_schema = existing[key]
            conn.execute("UPDATE inventory_objects SET last_seen_at=?, missing_scans=0, deleted_at=NULL, display_name=? WHERE id=?",
                         (stamp, item.get("name"), object_id))
            if deleted_at is not None:
                record(key, object_id, "added", None, item)  # came back
            if fp != old_fp:
                conn.execute("INSERT INTO inventory_versions(object_id, snapshot_id, schema_version, redacted_json, fingerprint) "
                             "VALUES (?,?,?,?,?)", (object_id, snap, n.SCHEMA_VERSION, n.canonical_json(item), fp))
                if deleted_at is None and old_schema == n.SCHEMA_VERSION:
                    for change_type, before, after in classify(domain, json.loads(old_json), item):
                        record(key, object_id, change_type, before, after)

        for key, (object_id, missing, deleted_at, old_fp, old_json, old_schema) in existing.items():
            if key in seen or deleted_at is not None:
                continue
            if missing + 1 >= REMOVAL_CONFIRM_SCANS:
                conn.execute("UPDATE inventory_objects SET deleted_at=?, missing_scans=? WHERE id=?", (stamp, missing + 1, object_id))
                record(key, object_id, "removed", json.loads(old_json), None)
            else:
                conn.execute("UPDATE inventory_objects SET missing_scans=? WHERE id=?", (missing + 1, object_id))

        if extra is not None:
            conn.execute("INSERT INTO settings(key, value_redacted_json, updated_at) VALUES (?,?,?) "
                         "ON CONFLICT(key) DO UPDATE SET value_redacted_json=excluded.value_redacted_json, updated_at=excluded.updated_at",
                         (f"counts:{domain}", json.dumps(extra), stamp))
        conn.execute("COMMIT")
        return changes
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _record_failure(db_path: Path, domain: str, reason: str, run_id: int, code: str) -> None:
    conn = db.connect(db_path)
    try:
        stamp = now_iso()
        conn.execute("INSERT INTO snapshots(domain, kind, started_at, completed_at, status, error_code, run_id) "
                     "VALUES (?,?,?,?,'failed',?,?)",
                     (domain, "manual" if reason == "manual" else ("baseline" if reason == "baseline" else "scheduled"),
                      stamp, stamp, code, run_id))
    finally:
        conn.close()


def _previous_items(db_path: Path, domain: str) -> dict[str, dict]:
    conn = db.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
            "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.kind=? AND o.deleted_at IS NULL",
            (domain,)).fetchall()
    finally:
        conn.close()
    items = [json.loads(r[0]) for r in rows]
    return {i["id"]: i for i in items}


async def collect(transport: ReadOnlyTransport, db_path: Path, kind: str = "baseline") -> dict:
    """Collect all domains. `kind` is the reason: baseline (skip finished domains), manual, scheduled.

    Returns {domain: 'completed'|'skipped'|<failure code>}.
    """
    outcome: dict[str, str] = {}
    conn = db.connect(db_path)
    try:
        done = {d for d in ALL_DOMAINS if kind == "baseline" and _baseline_done(conn, d)}
    finally:
        conn.close()
    run_id = await asyncio.to_thread(create_run, db_path, kind)

    async def fail(domain: str, exc: BaseException) -> None:
        outcome[domain] = _failure_code(exc)
        await asyncio.to_thread(_record_failure, db_path, domain, kind, run_id, outcome[domain])

    try:
        async with CoreWebSocket(transport) as ws:
            for domain, command, normalizer in DOMAINS:
                if domain in done:
                    outcome[domain] = "skipped"
                    continue
                try:
                    items = normalizer(await ws.command(command))
                    await asyncio.to_thread(_apply, db_path, domain, kind, run_id, items)
                    outcome[domain] = "completed"
                except Exception as exc:  # noqa: BLE001 - one domain failing must not stop the others
                    await fail(domain, exc)
            if "entity" in done:
                outcome["entity"] = "skipped"
                for domain in ("automation", "script"):
                    outcome.setdefault(domain, "skipped")
            else:
                kept = None
                try:
                    kept, excluded = n.normalize_entities(await ws.command("config/entity_registry/list"))
                    await asyncio.to_thread(_apply, db_path, "entity", kind, run_id, kept, {"excluded_sensitive": excluded})
                    outcome["entity"] = "completed"
                except Exception as exc:  # noqa: BLE001
                    kept = None
                    await fail("entity", exc)
                if kept is None:  # automations and scripts come from the entity registry
                    for domain in ("automation", "script"):
                        if domain not in done:
                            outcome[domain] = outcome["entity"]
                            await asyncio.to_thread(_record_failure, db_path, domain, kind, run_id, outcome[domain])
                else:
                    try:
                        previous = {**await asyncio.to_thread(_previous_items, db_path, "automation"),
                                    **await asyncio.to_thread(_previous_items, db_path, "script")}
                        automations, scripts, stats = await collect_configs(transport, kept, previous)
                        status, detail = capability_from_stats(stats, len(automations))
                        await asyncio.to_thread(save_probes, db_path, [ProbeResult("core_rest", "automation_config", status, detail)])
                        await asyncio.to_thread(_apply, db_path, "automation", kind, run_id, automations)
                        await asyncio.to_thread(_apply, db_path, "script", kind, run_id, scripts)
                        outcome["automation"] = outcome["script"] = "completed"
                    except Exception as exc:  # noqa: BLE001
                        for domain in ("automation", "script"):
                            outcome[domain] = _failure_code(exc)
                            await asyncio.to_thread(_record_failure, db_path, domain, kind, run_id, outcome[domain])
    except Exception as exc:  # noqa: BLE001 - handshake failure
        log.warning("Collection could not connect: %s", type(exc).__name__)
        for domain in ALL_DOMAINS:
            if domain not in outcome and domain not in done:
                await fail(domain, exc)
    await asyncio.to_thread(finish_run, db_path, run_id, outcome)
    return outcome
