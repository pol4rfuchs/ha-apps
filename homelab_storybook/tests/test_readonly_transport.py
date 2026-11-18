import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from storybook.security import allowlist  # noqa: E402
from storybook.security.allowlist import ForbiddenRequest, ReadOnlyTransport, check_http, check_ws_command  # noqa: E402


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_write_methods_blocked(method):
    with pytest.raises(ForbiddenRequest):
        check_http("core", method, "/api/states")
    with pytest.raises(ForbiddenRequest):
        check_http("supervisor", method, "/info")


@pytest.mark.parametrize("path", ["/api/services/light/turn_on", "/api/states/x", "/api/config?x=1",
                                   "/api/../api/config", "//api/config", "/backups"])
def test_unlisted_paths_blocked(path):
    with pytest.raises(ForbiddenRequest):
        check_http("core", "GET", path)


@pytest.mark.parametrize("command", ["call_service", "fire_event", "render_template", "execute_script",
                                      "config/entity_registry/update", "config/entity_registry/remove", None])
def test_ws_write_commands_blocked(command):
    with pytest.raises(ForbiddenRequest):
        check_ws_command({"type": command})


def test_ws_read_commands_allowed():
    for command in ("get_states", "config/device_registry/list", "subscribe_events"):
        check_ws_command({"type": command})


def test_blocked_write_opens_no_connection(monkeypatch):
    created = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: created.append(1))
    transport = ReadOnlyTransport(token="t")
    with pytest.raises(ForbiddenRequest):
        asyncio.run(transport.request("core", "POST", "/api/services/light/turn_on"))
    assert created == []


def test_allowed_get_uses_core_prefix(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(handler), **k))
    transport = ReadOnlyTransport(token="secret")
    response = asyncio.run(transport.get("core", "/api/config"))
    assert response.status_code == 200
    assert seen["url"] == "http://supervisor/core/api/config"
    assert seen["auth"] == "Bearer secret"
    assert allowlist.SUPERVISOR_URL == "http://supervisor"
