"""Runs one contract fixture against the app: a fake Core and Supervisor behave like the described version."""
from __future__ import annotations

import copy
import json
import tempfile
from pathlib import Path

import httpx

from conftest import FakeCore
from storybook.engines import onboarding
from storybook.security.allowlist import ReadOnlyTransport
from storybook.storage import db

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "contract"


def load_profiles() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURES.glob("*.json"))]


def make_handler(profile: dict, requests: list[str]):
    sup = profile["supervisor"]
    denied = set(sup["denied"])
    malformed = set(sup["malformed_rest"])

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        requests.append(f"{request.method} {path}")
        if path in malformed or path.replace("/core", "", 1) in malformed:
            return httpx.Response(200, text="<html>this is not json</html>")
        if path in denied:
            return httpx.Response(403, json={"result": "error", "message": "forbidden"})
        if path == "/apps":  # not a route: the real Supervisor refuses it for every role below admin
            return httpx.Response(403, json={"result": "error", "message": "forbidden"})
        if path == "/addons" and sup["api"] == "v2":
            return httpx.Response(404, json={})
        if "/api/config/automation/config/" in path or "/api/config/script/config/" in path:
            return httpx.Response(404, json={"message": "Resource not found"})
        return httpx.Response(200, json={"result": "ok", "data": {}})

    return handler


async def run_profile(profile: dict, db_path: Path | None = None) -> dict:
    db_path = db_path or Path(tempfile.mkdtemp(prefix="contract-")) / "storybook.db"
    db.migrate(db_path)
    core = FakeCore()
    core.version = profile["core_version"]
    reg = copy.deepcopy(profile["registries"])
    core.devices, core.entities, core.areas, core.floors, core.labels = reg["devices"], reg["entities"], reg["areas"], reg["floors"], reg["labels"]
    core.errors = dict(profile["ws"]["errors"])
    core.malformed = dict(profile["ws"]["malformed"])
    core.drop_after = profile["ws"]["drop_after_commands"]
    await core.start()
    requests: list[str] = []
    try:
        transport = ReadOnlyTransport(token="t", base_url=f"http://127.0.0.1:{core.port}", timeout=5,
                                      http_transport=httpx.MockTransport(make_handler(profile, requests)))
        result = await onboarding.run(transport, db_path, privacy_ack=True)
    finally:
        await core.stop()
    conn = db.connect(db_path)
    try:
        caps = {f"{s}/{c}": (st, d) for s, c, st, d in conn.execute(
            "SELECT s.kind, c.capability, c.status, c.detail_safe FROM source_capabilities c JOIN sources s ON s.id=c.source_id")}
        objects = dict(conn.execute("SELECT kind, COUNT(*) FROM inventory_objects GROUP BY kind"))
        excluded = conn.execute("SELECT value_redacted_json FROM settings WHERE key='counts:entity'").fetchone()
        devices = {json.loads(r[0])["id"]: json.loads(r[0]) for r in conn.execute(
            "SELECT v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id AND v.snapshot_id="
            "(SELECT MAX(snapshot_id) FROM inventory_versions WHERE object_id=o.id) WHERE o.kind='device'")}
        dump = json.dumps(conn.execute("SELECT redacted_json FROM inventory_versions").fetchall()) + json.dumps(
            conn.execute("SELECT generated_markdown FROM documents").fetchall()) + json.dumps(conn.execute("SELECT * FROM search_index").fetchall())
    finally:
        conn.close()
    return {"db_path": db_path, "state": result["state"], "domains": result.get("domains", {}), "capabilities": caps,
            "objects": {k: objects.get(k, 0) for k in ("device", "entity", "area", "floor", "label", "system")},
            "excluded_sensitive": json.loads(excluded[0]).get("excluded_sensitive") if excluded else None,
            "devices": devices, "requests": requests, "stored_text": dump}
