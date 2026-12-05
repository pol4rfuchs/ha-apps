"""Rescans: manual (rate limited), event-triggered and daily. One at a time, never overlapping."""
from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime, timezone
from pathlib import Path

from ..collectors.core_ws import CoreWebSocket
from ..security.allowlist import SUBSCRIBE_EVENTS, ReadOnlyTransport
from ..storage import db
from . import baseline, capability, guard, notify, onboarding, post
from .state import maintenance as state_maintenance, scan_lock

log = logging.getLogger("storybook.rescan")

MANUAL_MIN_INTERVAL = 15 * 60       # seconds between manual scans
EVENT_DEBOUNCE = 45                 # quiet time after the last registry event
EVENT_MIN_INTERVAL = 5 * 60         # at most one event-triggered scan per five minutes
DAILY_INTERVAL = 24 * 3600


class RescanRefused(Exception):
    def __init__(self, reason: str, retry_after: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


def _seconds_since_last_run(db_path: Path, reasons: tuple[str, ...]) -> float | None:
    conn = db.connect(db_path)
    try:
        marks = ",".join("?" for _ in reasons)
        row = conn.execute(f"SELECT MAX(started_at) FROM collection_runs WHERE reason IN ({marks})", reasons).fetchone()
    finally:
        conn.close()
    if not row or not row[0]:
        return None
    started = datetime.strptime(row[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - started).total_seconds()


async def rescan(transport: ReadOnlyTransport, db_path: Path, reason: str = "manual",
                 min_interval: float | None = None) -> dict:
    """Run one scan with change detection and regenerate pages. Raises RescanRefused when not allowed."""
    state = await asyncio.to_thread(onboarding.get_state, db_path)
    if state["state"] not in ("ready", "partial_ready"):
        raise RescanRefused("onboarding_incomplete")
    if guard.free_bytes(db_path.parent) < guard.STOP_FREE:
        raise RescanRefused("disk_low")
    if state_maintenance.on:
        raise RescanRefused("maintenance")
    if min_interval is None:
        min_interval = MANUAL_MIN_INTERVAL if reason == "manual" else 0
    if min_interval:
        age = await asyncio.to_thread(_seconds_since_last_run, db_path, (reason,))
        if age is not None and age < min_interval:
            raise RescanRefused("rate_limited", int(min_interval - age) + 1)
    if scan_lock.locked():
        raise RescanRefused("already_running", 5)
    async with scan_lock:
        # Permissions and versions can change after the first setup, so the capability matrix is refreshed with every scan.
        await asyncio.to_thread(capability.save_probes, db_path, await capability.run_probes(transport))
        outcome = await baseline.collect(transport, db_path, reason)
        await asyncio.to_thread(post.refresh, db_path)
    conn = db.connect(db_path)
    try:
        run_id, counts = conn.execute("SELECT id, counts_json FROM collection_runs ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    try:
        notify.after_scan(db_path, run_id)
    except Exception as exc:  # noqa: BLE001 - a notification problem must never fail a scan
        log.warning("Notification step failed: %s", type(exc).__name__)
    return {"run_id": run_id, "domains": outcome, "changes": json.loads(counts or "{}").get("changes", 0)}


class RescanScheduler:
    """Watches registry events (debounced) and triggers a daily consistency scan.

    If the event subscription fails, the daily scan still runs (polling fallback).
    Reconnects use exponential backoff with jitter and never trigger a scan by themselves.
    """

    def __init__(self, transport: ReadOnlyTransport, db_path: Path, debounce: float = EVENT_DEBOUNCE,
                 event_min_interval: float = EVENT_MIN_INTERVAL, daily_interval: float = DAILY_INTERVAL,
                 tick: float = 1.0) -> None:
        self.transport, self.db_path = transport, db_path
        self.debounce, self.event_min_interval, self.daily_interval, self.tick = debounce, event_min_interval, daily_interval, tick
        self.scans = 0
        self._last_event: float | None = None
        self._last_event_scan = -1e9
        self._next_daily_check = 0.0

    async def _scan(self, reason: str) -> None:
        try:
            await rescan(self.transport, self.db_path, reason, min_interval=0)
            self.scans += 1
        except RescanRefused as refusal:
            log.info("Scan skipped: %s", refusal.reason)
        except Exception as exc:  # noqa: BLE001
            log.warning("Scan failed: %s", type(exc).__name__)

    async def _daily_due(self) -> bool:
        age = await asyncio.to_thread(_seconds_since_last_run, self.db_path, ("baseline", "manual", "scheduled", "event", "daily"))
        return age is None or age >= self.daily_interval

    async def _ready(self) -> bool:
        state = await asyncio.to_thread(onboarding.get_state, self.db_path)
        return state["state"] in ("ready", "partial_ready")

    async def run_forever(self) -> None:
        delay = 2.0
        while True:
            try:
                if not await self._ready():
                    await asyncio.sleep(max(self.tick, 5))
                    continue
                await self._session()
                delay = 2.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect with backoff
                log.warning("Event watcher disconnected: %s", type(exc).__name__)
                await asyncio.sleep(delay + random.uniform(0, delay / 2))
                delay = min(delay * 2, 300)
                if await self._daily_due() and await self._ready():
                    await self._scan("daily")

    async def _session(self) -> None:
        loop = asyncio.get_running_loop()
        async with CoreWebSocket(self.transport) as ws:
            for event_type in sorted(SUBSCRIBE_EVENTS):
                await ws.subscribe(event_type)
            while True:
                event = await ws.next_event(self.tick)
                now = loop.time()
                if event:  # real event: remember the time, burst events only extend the quiet window
                    self._last_event = now
                if self._last_event is not None and now - self._last_event >= self.debounce \
                        and now - self._last_event_scan >= self.event_min_interval:
                    self._last_event = None
                    self._last_event_scan = now
                    await self._scan("scheduled")
                elif now >= self._next_daily_check:
                    self._next_daily_check = now + 60
                    if await self._daily_due():
                        await self._scan("daily")
