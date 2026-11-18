"""Onboarding state machine: new -> capability_probe -> collecting_baseline -> generating_docs -> ready."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..security.allowlist import ReadOnlyTransport
from ..storage import db
from . import baseline, capability, docs

log = logging.getLogger("storybook.onboarding")

_lock = asyncio.Lock()  # one collection job at a time


def get_state(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        row = conn.execute("SELECT state, step, failure_code, updated_at FROM onboarding_progress WHERE id=1").fetchone()
    finally:
        conn.close()
    return {"state": row[0], "step": row[1], "failure_code": row[2], "updated_at": row[3]}


def _set_state(db_path: Path, state: str, step: str | None = None, failure: str | None = None) -> None:
    conn = db.connect(db_path)
    try:
        conn.execute("UPDATE onboarding_progress SET state=?, step=?, failure_code=?, updated_at=? WHERE id=1",
                     (state, step, failure, capability.now_iso()))
    finally:
        conn.close()


async def run(transport: ReadOnlyTransport, db_path: Path, privacy_ack: bool) -> dict:
    """Idempotent: a finished onboarding is returned as is, an interrupted one is resumed."""
    current = get_state(db_path)
    if current["state"] == "ready":
        return current
    if current["state"] == "new" and not privacy_ack:
        return {**current, "failure_code": "privacy_ack_required"}
    if _lock.locked():
        return {**current, "failure_code": "already_running"}
    async with _lock:
        _set_state(db_path, "capability_probe", "probe")
        results = await capability.run_probes(transport)
        await asyncio.to_thread(capability.save_probes, db_path, results)
        _set_state(db_path, "collecting_baseline", "collect")
        outcome = await baseline.collect(transport, db_path, "baseline")
        _set_state(db_path, "generating_docs", "docs")
        await asyncio.to_thread(docs.generate, db_path)
        failed = [d for d, o in outcome.items() if o not in ("completed", "skipped")]
        if failed and len(failed) == len(outcome):
            _set_state(db_path, "failed_retryable", None, "no_domain_collected")
        elif failed:
            _set_state(db_path, "partial_ready", None, ",".join(sorted(failed)))
        else:
            _set_state(db_path, "ready")
    return {**get_state(db_path), "domains": outcome}
