"""Shared process state: exactly one collection job runs at a time."""
import asyncio

scan_lock = asyncio.Lock()


class Maintenance:
    """Set while the app's own data is being restored: mutating requests get 503, scans and notifications pause."""

    def __init__(self) -> None:
        self.on = False
        self.reason: str | None = None
        self.inflight = 0


maintenance = Maintenance()
