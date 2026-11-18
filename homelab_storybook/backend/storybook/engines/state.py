"""Shared process state: exactly one collection job runs at a time."""
import asyncio

scan_lock = asyncio.Lock()
