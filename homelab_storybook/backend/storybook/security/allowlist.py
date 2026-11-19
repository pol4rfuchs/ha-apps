"""ReadOnlyTransport: the only way the app talks to Home Assistant or the Supervisor.

The Core proxy token has admin rights, so "read-only" is enforced here: an explicit
(method, path) allowlist for HTTP and a command allowlist for WebSocket. Anything else
raises before a network connection is opened.
"""
from __future__ import annotations

import os
import re
from typing import Any

import httpx

SUPERVISOR_URL = "http://supervisor"

# Entries are (target, METHOD, full-match path pattern). Capability tests against a real
# instance may extend this list; nothing else is reachable.
_HTTP_ALLOWLIST: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("core", "GET", re.compile(r"/api/config")),
    ("core", "GET", re.compile(r"/api/states")),
    ("core", "GET", re.compile(r"/api/services")),
    ("supervisor", "GET", re.compile(r"/info")),
    ("supervisor", "GET", re.compile(r"/supervisor/info")),
    ("supervisor", "GET", re.compile(r"/core/info")),
    ("supervisor", "GET", re.compile(r"/addons/self/info")),
    ("core", "GET", re.compile(r"/api/config/automation/config/[A-Za-z0-9_\-]{1,100}")),
    ("core", "GET", re.compile(r"/api/config/script/config/[a-z0-9_]{1,100}")),
    # Capability probes only: expected to be denied with hassio_role default.
    ("supervisor", "GET", re.compile(r"/apps")),
    ("supervisor", "GET", re.compile(r"/addons")),
    ("supervisor", "GET", re.compile(r"/backups")),
    ("supervisor", "GET", re.compile(r"/host/info")),
    ("supervisor", "GET", re.compile(r"/os/info")),
    ("supervisor", "GET", re.compile(r"/network/info")),
)

# Read and subscribe commands only. Never call_service, fire_event, render_template,
# execute_script or any registry update/remove.
WS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "get_config",
        "get_states",
        "config/entity_registry/list",
        "config/entity_registry/list_for_display",
        "config/device_registry/list",
        "config/area_registry/list",
        "config/floor_registry/list",
        "config/label_registry/list",
        "subscribe_events",
        "ping",
    }
)


class ForbiddenRequest(Exception):
    """Raised before any network access when a request is not on the allowlist."""


def check_http(target: str, method: str, path: str) -> None:
    method = method.upper()
    if "?" in path or "#" in path or ".." in path or "//" in path or not path.startswith("/"):
        raise ForbiddenRequest(f"path not allowed: {path!r}")
    for t, m, pattern in _HTTP_ALLOWLIST:
        if t == target and m == method and pattern.fullmatch(path):
            return
    raise ForbiddenRequest(f"{method} {target}:{path} is not on the read-only allowlist")


# Registry/config events that only signal "something changed" (never state_changed or call_service).
SUBSCRIBE_EVENTS: frozenset[str] = frozenset(
    {
        "entity_registry_updated",
        "device_registry_updated",
        "area_registry_updated",
        "floor_registry_updated",
        "label_registry_updated",
        "core_config_updated",
        "automation_reloaded",
    }
)


def check_ws_command(message: dict[str, Any]) -> None:
    command = message.get("type")
    if not isinstance(command, str) or command not in WS_ALLOWLIST:
        raise ForbiddenRequest(f"WebSocket command not allowed: {command!r}")
    if command == "subscribe_events" and message.get("event_type") not in SUBSCRIBE_EVENTS:
        raise ForbiddenRequest(f"event subscription not allowed: {message.get('event_type')!r}")


class ReadOnlyTransport:
    """Thin httpx wrapper around the Supervisor and the Core proxy, GET only."""

    def __init__(self, token: str | None = None, timeout: float = 10.0,
                 base_url: str = SUPERVISOR_URL, http_transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._token = token if token is not None else os.environ.get("SUPERVISOR_TOKEN", "")
        self._timeout = timeout
        self.base_url = base_url
        self._http_transport = http_transport
        self._client: httpx.AsyncClient | None = None

    @property
    def token(self) -> str:
        return self._token

    @property
    def ws_url(self) -> str:
        return self.base_url.replace("https://", "wss://").replace("http://", "ws://") + "/core/websocket"

    def _client_or_create(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                transport=self._http_transport,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=self._timeout,
                follow_redirects=False,
            )
        return self._client

    async def request(self, target: str, method: str, path: str) -> httpx.Response:
        check_http(target, method, path)  # raises before any client or connection exists
        prefix = "/core" if target == "core" else ""
        return await self._client_or_create().request(method.upper(), prefix + path)

    async def get(self, target: str, path: str) -> httpx.Response:
        return await self.request(target, "GET", path)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
