"""Home Assistant Core WebSocket client (read-only commands only)."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import websockets

from ..settings import quiet_third_party_logs

quiet_third_party_logs()  # applies as soon as a connection can be made, not only after the web server started

from ..security.allowlist import ReadOnlyTransport, check_ws_command


class WsAuthError(Exception):
    """The Core refused the token or the handshake failed."""


class WsCommandError(Exception):
    """The Core answered a command with success=false."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class CoreWebSocket:
    """One authenticated connection. Every command passes through check_ws_command first."""

    def __init__(self, transport: ReadOnlyTransport, timeout: float = 15.0) -> None:
        self._transport = transport
        self._timeout = timeout
        self._ws: Any = None
        self._next_id = 1

    async def __aenter__(self) -> "CoreWebSocket":
        try:
            self._ws = await websockets.connect(
                self._transport.ws_url, open_timeout=self._timeout, max_size=32 * 1024 * 1024,
                ping_interval=20, ping_timeout=20,
            )
            hello = json.loads(await asyncio.wait_for(self._ws.recv(), self._timeout))
            if hello.get("type") != "auth_required":
                raise WsAuthError("unexpected_handshake")
            # The auth frame is part of the protocol, not a command, so it bypasses the command allowlist.
            await self._ws.send(json.dumps({"type": "auth", "access_token": self._transport.token}))
            answer = json.loads(await asyncio.wait_for(self._ws.recv(), self._timeout))
            if answer.get("type") != "auth_ok":
                raise WsAuthError("auth_invalid")
        except BaseException:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    async def subscribe(self, event_type: str) -> None:
        await self.command("subscribe_events", event_type=event_type)

    async def next_event(self, timeout: float) -> dict | None:
        """Wait for one event message; None on timeout. Only call after all commands are done."""
        try:
            raw = await asyncio.wait_for(self._ws.recv(), timeout)
        except asyncio.TimeoutError:
            return None
        message = json.loads(raw)
        return message if message.get("type") == "event" else {}

    async def command(self, command: str, **fields: Any) -> Any:
        message = {"type": command, **fields}
        check_ws_command(message)  # raises before anything is sent
        message["id"] = self._next_id
        self._next_id += 1
        await self._ws.send(json.dumps(message))
        while True:
            raw = await asyncio.wait_for(self._ws.recv(), self._timeout)
            reply = json.loads(raw)
            if reply.get("id") != message["id"] or reply.get("type") != "result":
                continue
            if reply.get("success"):
                return reply.get("result")
            error = reply.get("error") or {}
            raise WsCommandError(str(error.get("code", "unknown_error")), str(error.get("message", "")))
