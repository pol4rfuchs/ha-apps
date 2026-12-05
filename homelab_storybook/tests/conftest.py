import asyncio
import copy
import json
import os
import sys
import tempfile
from pathlib import Path

import httpx
import pytest
import websockets

os.environ.setdefault("STORYBOOK_DISABLE_SCHEDULER", "1")
os.environ.setdefault("APP_DATA_DIR", tempfile.mkdtemp(prefix="sb-data-"))
os.environ.setdefault("APP_OPTIONS_PATH", os.path.join(os.environ["APP_DATA_DIR"], "options.json"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from storybook.security.allowlist import ReadOnlyTransport  # noqa: E402
from storybook.storage import db  # noqa: E402

DEVICES = [
    {"id": "dev1", "name": "Lamp", "name_by_user": None, "manufacturer": "Acme", "model": "L1",
     "area_id": "living", "serial_number": "SN-CANARY-123", "connections": [["mac", "aa:bb:cc:dd:ee:ff"]],
     "identifiers": [["acme", "SECRET-ID-CANARY"]], "config_entries": ["ce1"], "via_device_id": None, "labels": []},
    {"id": "dev2", "name": "Hub password=hunter2 192.168.1.5", "manufacturer": "Acme", "model": "H1",
     "area_id": None, "config_entries": [], "labels": []},
]
ENTITIES = [
    {"entity_id": "light.lamp", "platform": "acme", "device_id": "dev1", "name": "Lamp light"},
    {"entity_id": "person.fox", "platform": "person", "device_id": None},
    {"entity_id": "device_tracker.phone", "platform": "mobile_app", "device_id": None},
]


class FakeCore:
    """Minimal Home Assistant WebSocket server. `errors` maps command -> error code."""

    def __init__(self):
        self.errors: dict[str, str] = {}
        self.received: list[dict] = []
        self.devices = copy.deepcopy(DEVICES)
        self.entities = copy.deepcopy(ENTITIES)
        self.areas = [{"area_id": "living", "name": "Living room", "floor_id": None},
                      {"area_id": "kitchen", "name": "Kitchen", "floor_id": None}]
        self.version = "2026.11.0"
        self.floors: list = []
        self.labels: list = []
        self.subscribers: list[tuple] = []
        self.malformed: dict[str, object] = {}   # command -> raw result to send instead of the real one
        self.drop_after: int | None = None       # close the connection after this many commands
        self.commands_seen = 0
        self.auth_ok = True
        self.server = None
        self.port = 0

    async def _handler(self, ws):
        await ws.send(json.dumps({"type": "auth_required"}))
        auth = json.loads(await ws.recv())
        assert auth["type"] == "auth"
        if not self.auth_ok:
            await ws.send(json.dumps({"type": "auth_invalid"}))
            return
        await ws.send(json.dumps({"type": "auth_ok"}))
        async for raw in ws:
            msg = json.loads(raw)
            self.received.append(msg)
            command = msg["type"]
            self.commands_seen += 1
            if self.drop_after is not None and self.commands_seen > self.drop_after:
                await ws.close()  # a dropped connection in the middle of a run
                return
            if command in self.malformed:
                await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": self.malformed[command]}))
                continue
            if command == "subscribe_events":
                self.subscribers.append((ws, msg["id"]))
                await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": None}))
                continue
            if command in self.errors:
                reply = {"id": msg["id"], "type": "result", "success": False,
                         "error": {"code": self.errors[command], "message": "x"}}
            else:
                result = {
                    "get_config": {"version": self.version, "components": ["light", "person"], "location_name": "HOME-CANARY"},
                    "config/area_registry/list": self.areas,
                    "config/floor_registry/list": self.floors,
                    "config/label_registry/list": self.labels,
                    "config/device_registry/list": self.devices,
                    "config/entity_registry/list": self.entities,
                }.get(command, [])
                reply = {"id": msg["id"], "type": "result", "success": True, "result": result}
            await ws.send(json.dumps(reply))

    async def push_event(self, event_type: str):
        for ws, sub_id in list(self.subscribers):
            await ws.send(json.dumps({"id": sub_id, "type": "event", "event": {"event_type": event_type, "data": {}}}))

    async def start(self):
        self.server = await websockets.serve(self._handler, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()


def http_handler(denied=("/apps", "/addons", "/backups", "/host/info", "/network/info")):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in denied:
            return httpx.Response(403, json={"result": "error"})
        return httpx.Response(200, json={"result": "ok", "data": {}})
    return handler


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "storybook.db"
    db.migrate(path)
    return path


@pytest.fixture
def run():
    def _run(coro):
        return asyncio.run(coro)
    return _run


def make_transport(core: FakeCore, handler=None) -> ReadOnlyTransport:
    return ReadOnlyTransport(token="tok", base_url=f"http://127.0.0.1:{core.port}",
                             http_transport=httpx.MockTransport(handler or http_handler()))
