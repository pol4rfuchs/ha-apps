"""Capability probes: read-only checks that say what this installation lets the app see."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

from ..collectors.core_ws import CoreWebSocket, WsAuthError, WsCommandError
from ..security.allowlist import ReadOnlyTransport
from ..storage import db

log = logging.getLogger("storybook.capability")

STATUSES = ("supported", "partial", "permission_denied", "unsupported", "unavailable", "stale", "not_collected", "unknown")


@dataclass(frozen=True)
class ProbeResult:
    source: str
    capability: str
    status: str
    detail: str = ""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def status_from_http(code: int) -> tuple[str, str]:
    if 200 <= code < 300:
        return "supported", f"http_{code}"
    if code in (401, 403):
        return "permission_denied", f"http_{code}"
    if code == 404:
        return "unsupported", "http_404"
    return "unavailable", f"http_{code}"


async def _probe_http(transport: ReadOnlyTransport, source: str, capability: str, target: str, path: str) -> ProbeResult:
    try:
        response = await transport.get(target, path)
    except (httpx.TimeoutException, httpx.TransportError, OSError):
        return ProbeResult(source, capability, "unavailable", "network_error")
    status, detail = status_from_http(response.status_code)
    if status == "supported":
        try:
            response.json()
        except ValueError:
            return ProbeResult(source, capability, "unavailable", "schema_incompatible")
    return ProbeResult(source, capability, status, detail)


def _ws_failure(source: str, capability: str, exc: BaseException) -> ProbeResult:
    if isinstance(exc, WsCommandError):
        if exc.code == "unauthorized":
            return ProbeResult(source, capability, "permission_denied", "ws_unauthorized")
        if exc.code == "unknown_command":
            return ProbeResult(source, capability, "unsupported", "ws_unknown_command")
        return ProbeResult(source, capability, "unavailable", f"ws_{exc.code}"[:60])
    if isinstance(exc, WsAuthError):
        return ProbeResult(source, capability, "permission_denied", "ws_auth")
    return ProbeResult(source, capability, "unavailable", "network_error")


WS_COMMANDS = (
    ("get_config", "get_config"),
    ("area_registry", "config/area_registry/list"),
    ("floor_registry", "config/floor_registry/list"),
    ("label_registry", "config/label_registry/list"),
    ("device_registry", "config/device_registry/list"),
    ("entity_registry", "config/entity_registry/list"),
)

HTTP_PROBES = (
    ("supervisor", "info", "supervisor", "/info"),
    ("supervisor", "supervisor_info", "supervisor", "/supervisor/info"),
    ("supervisor", "core_info", "supervisor", "/core/info"),
    ("supervisor", "self_info", "supervisor", "/addons/self/info"),
    ("supervisor", "backup_list", "supervisor", "/backups"),
    ("supervisor", "host_info", "supervisor", "/host/info"),
    ("supervisor", "network_info", "supervisor", "/network/info"),
    ("core_rest", "config", "core", "/api/config"),
    ("core_rest", "states", "core", "/api/states"),
)


async def _probe_app_list(transport: ReadOnlyTransport) -> ProbeResult:
    """Supervisor v2 uses /apps, v1 uses /addons. Only a 404 falls back; a 403 is reported as it is."""
    current = await _probe_http(transport, "supervisor", "app_list", "supervisor", "/apps")
    if current.detail == "http_404":
        legacy = await _probe_http(transport, "supervisor", "app_list", "supervisor", "/addons")
        return ProbeResult("supervisor", "app_list", legacy.status, "supervisor_v1" if legacy.status == "supported" else legacy.detail)
    if current.status == "supported":
        return ProbeResult("supervisor", "app_list", "supported", "supervisor_v2")
    return current


async def run_probes(transport: ReadOnlyTransport) -> list[ProbeResult]:
    results: list[ProbeResult] = []
    results.append(await _probe_app_list(transport))
    for source, capability, target, path in HTTP_PROBES:
        results.append(await _probe_http(transport, source, capability, target, path))
        await asyncio.sleep(0.05)  # gentle rate limit
    try:
        async with CoreWebSocket(transport) as ws:
            for capability, command in WS_COMMANDS:
                try:
                    await ws.command(command)
                    results.append(ProbeResult("core_ws", capability, "supported", "ok"))
                except WsCommandError as exc:
                    results.append(_ws_failure("core_ws", capability, exc))
                except asyncio.TimeoutError:
                    results.append(ProbeResult("core_ws", capability, "unavailable", "timeout"))
    except Exception as exc:  # noqa: BLE001 - a failed handshake marks every WebSocket capability
        log.warning("WebSocket probe failed: %s", type(exc).__name__)
        for capability, _ in WS_COMMANDS:
            results.append(_ws_failure("core_ws", capability, exc))
    return results


_SOURCE_NAMES = {"supervisor": "Supervisor API", "core_rest": "Core REST", "core_ws": "Core WebSocket"}


def save_probes(db_path: Path, results: list[ProbeResult]) -> None:
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN")
        stamp = now_iso()
        for result in results:
            conn.execute("INSERT OR IGNORE INTO sources(kind, display_name) VALUES (?, ?)",
                         (result.source, _SOURCE_NAMES.get(result.source, result.source)))
            source_id = conn.execute("SELECT id FROM sources WHERE kind=?", (result.source,)).fetchone()[0]
            conn.execute(
                "INSERT INTO source_capabilities(source_id, capability, status, checked_at, detail_safe) "
                "VALUES (?,?,?,?,?) ON CONFLICT(source_id, capability) DO UPDATE SET "
                "status=excluded.status, checked_at=excluded.checked_at, detail_safe=excluded.detail_safe",
                (source_id, result.capability, result.status, stamp, result.detail))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def load_matrix(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT s.kind, c.capability, c.status, c.checked_at, c.detail_safe FROM source_capabilities c "
            "JOIN sources s ON s.id=c.source_id ORDER BY s.kind, c.capability").fetchall()
    finally:
        conn.close()
    items = [{"source": r[0], "capability": r[1], "status": r[2], "checked_at": r[3], "detail": r[4]} for r in rows]
    counts = {s: 0 for s in STATUSES}
    for item in items:
        counts[item["status"]] += 1
    total = len(items)
    coverage = round(100 * counts["supported"] / total) if total else None
    return {"capabilities": items, "counts": counts, "coverage_percent": coverage,
            "note": "Coverage counts supported capabilities among all probed ones; denied ones stay in the denominator."}
