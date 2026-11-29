"""Release gates F10 (privacy), F18 (security) and F20 (power loss): checks that cut across modules."""
import json
import multiprocessing
import os
import re
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

import pytest

from storybook import api, api_extra, api_ops
from storybook.engines import notify, rescan, transfer
from storybook.storage import db
from test_sprint_d import q, request_for, run_env

CANARIES = ("SN-CANARY-123", "SECRET-ID-CANARY", "aa:bb:cc:dd:ee:ff", "hunter2", "192.168.1.5", "HOME-CANARY")
TOKENS = ("SUPERVISOR-TOKEN-CANARY", "NTFY-TOKEN-CANARY")


def test_secrets_never_appear_in_any_stored_place_export_or_api_answer(db_path, run, monkeypatch, caplog):
    """F10 and the secrets half of F18 in one sweep: canary values go in, and are searched for everywhere."""
    monkeypatch.setenv("SUPERVISOR_TOKEN", TOKENS[0])
    caplog.set_level("DEBUG")

    async def scenario(env, transport):
        notify.configure(notify.NtfyConfig(True, "https://ntfy.example.org", "topic-one", TOKENS[1]))
        request = request_for(db_path, transport)
        request.app.state.data_dir = db_path.parent
        notify.save_rules(db_path, {"events": {"change": True, "critical": True, "info": True}})
        # change the world so journal, diff and notifications all have something to hold
        env.core.devices[0]["name_by_user"] = "Lamp token=abc123 192.168.1.5"
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        await api_extra.create_page(request, api_extra.PageIn(doc_type="custom", title="Plain page", user_markdown="nothing secret here"))
        full = transfer.create_export(db_path, db_path.parent, "user_content")
        restricted = transfer.create_export(db_path, db_path.parent, "restricted")
        answers = []
        for call in (api.capabilities_report(request), api.inventory(request, kind="device"), api.inventory(request, kind="entity"), api.documents(request),
                     api.changes(request), api.snapshots(request), api_extra.health_documentation(request), api_extra.health_findings(request),
                     api_extra.system_overview(request), api_extra.inventory_summary(request), api_ops.notifications_config(request),
                     api_ops.notifications_history(request), api_ops.maintenance_status(request), api_ops.search_all(request, q="lamp"),
                     api_ops.list_exports(request), api_extra.get_relations(request, key="ha:device:dev1"), api_extra.get_impact(request, key="ha:device:dev1")):
            answers.append(json.dumps(await call, default=str))
        for doc in (await api.documents(request))["items"]:
            answers.append(json.dumps(await api.document(request, doc["id"])))
        return answers, [db_path.parent / "exports" / full["filename"], db_path.parent / "exports" / restricted["filename"]]

    answers, packages = run(run_env(db_path, scenario))
    notify.configure(notify.NtfyConfig())
    haystacks = {"api answers": "\n".join(answers), "log": caplog.text}
    conn = sqlite3.connect(db_path)
    try:
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'search_index_%'").fetchall():
            haystacks["db:" + table] = json.dumps(conn.execute(f"SELECT * FROM {table}").fetchall(), default=str)
    finally:
        conn.close()
    for package in packages:
        with zipfile.ZipFile(package) as archive:
            haystacks["export:" + package.name] = b"\n".join(archive.read(n) for n in archive.namelist()).decode("utf-8")
    raw_db = db_path.read_bytes()
    for needle in CANARIES + TOKENS + ("abc123",):
        for place, text in haystacks.items():
            assert needle not in text, f"{needle!r} found in {place}"
        assert needle.encode() not in raw_db, f"{needle!r} found in the raw database file"


def test_no_route_accepts_a_write_without_the_csrf_header_or_from_outside():
    from fastapi.testclient import TestClient
    from storybook import main

    from storybook.api import router as r1
    from storybook.api_extra import router as r2
    from storybook.api_ops import router as r3

    mutating = []
    for router in (r1, r2, r3):  # the routers hold the real paths (the app wraps them lazily)
        for route in router.routes:
            for method in getattr(route, "methods", None) or ():
                if method in ("POST", "PATCH", "PUT", "DELETE"):
                    mutating.append((method, route.path))
    assert len(mutating) >= 20
    with TestClient(main.app, client=("172.30.32.2", 1)) as inside, TestClient(main.app, client=("203.0.113.9", 1)) as outside:
        for method, path in mutating:
            url = re.sub(r"\{[^}]+\}", "1", path)
            assert inside.request(method, url).status_code == 403, (method, path)  # no header: refused
            assert outside.request(method, url, headers={"X-Storybook-Request": "1"}).status_code == 403, (method, path)  # not from Ingress


def test_responses_carry_security_headers_and_no_wildcard_cors():
    from fastapi.testclient import TestClient
    from storybook import main

    with TestClient(main.app, client=("172.30.32.2", 1)) as client:
        reply = client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
        assert reply.headers["X-Content-Type-Options"] == "nosniff"
        csp = reply.headers["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0] and "frame-ancestors 'self'" in csp
        assert "access-control-allow-origin" not in {k.lower() for k in reply.headers}
        assert reply.headers["Cache-Control"] == "no-store"  # API answers are never cached
        for page in ("/", "/app.js", "/style.css", "/translations/en.js"):
            assert client.get(page).headers["Cache-Control"] == "no-cache", page  # UI files are revalidated after an update
        assert client.get("/../../etc/passwd").status_code in (200, 404)  # served as the SPA fallback, never a file outside the UI folder
        assert "root:" not in client.get("/%2e%2e/%2e%2e/etc/passwd").text


def test_markdown_and_uploads_are_text_only(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        hostile = "<img src=x onerror=alert(1)> [x](javascript:alert(2)) <script>alert(3)</script> ![i](http://evil.example/p.png)"
        page = await api_extra.create_page(request, api_extra.PageIn(doc_type="custom", title="<b>title</b>", user_markdown=hostile))
        return await api.document(request, page["id"])

    doc = run(run_env(db_path, scenario))
    assert doc["user_markdown"].startswith("<img")  # stored as plain text, rendered only by the DOM based renderer (no HTML sinks, tested separately)
    assert doc["title"] == "<b>title</b>"


# ---- F20: a killed process must not lose notes or corrupt the database

def _writer(path: str, ready, stop_after: float) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from storybook.storage import db as dbm
    conn = dbm.connect(Path(path))
    ready.set()
    end = time.time() + stop_after
    n = 0
    while time.time() < end:
        conn.execute("BEGIN IMMEDIATE")
        for i in range(50):
            conn.execute("INSERT INTO app_audit(action, object_type, object_id, timestamp) VALUES ('stress','x',?,'t')", (f"{n}-{i}",))
        if n == 40:
            time.sleep(60)  # a transaction that is still open when the kill arrives
        conn.execute("COMMIT")
        n += 1


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX process kill; runs in the Linux test container")
def test_kill_during_writes_keeps_committed_data_and_integrity(db_path):
    conn = db.connect(db_path)
    conn.execute("INSERT INTO documents(doc_type, title, slug, user_markdown, template_version, generated_at, updated_at, origin) "
                 "VALUES ('custom','Notes','manual-x','precious note text',0,'t','t','manual')")
    conn.close()
    for _ in range(5):  # five hard kills in a row, like repeated power cuts
        ctx = multiprocessing.get_context("fork")
        ready = ctx.Event()
        process = ctx.Process(target=_writer, args=(str(db_path), ready, 30))
        process.start()
        ready.wait(5)
        time.sleep(0.4)
        os.kill(process.pid, 9)  # SIGKILL: no cleanup, no checkpoint
        process.join()
        assert process.exitcode == -9
        check = db.connect(db_path)
        try:
            assert check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert check.execute("SELECT user_markdown FROM documents WHERE slug='manual-x'").fetchone()[0] == "precious note text"
        finally:
            check.close()
    assert db.migrate(db_path) == db.MIGRATIONS[-1][0]  # still opens and migrates cleanly
    assert q(db_path, "SELECT COUNT(*) FROM app_audit WHERE action='stress'")[0][0] % 50 == 0  # only whole transactions survived


def test_daily_prune_uses_the_guard_module_not_the_middleware():
    # found on the TestPi4: the middleware function `guard` shadowed the module, so the first prune raised AttributeError
    from storybook import main
    from storybook.engines import guard as module
    assert main.resource_guard is module and callable(main.resource_guard.prune)


def test_only_successful_health_checks_are_dropped_from_the_access_log():
    import logging
    from storybook.settings import HealthCheckFilter, Settings

    def shown(path, status):
        record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                   ("127.0.0.1:1", "GET", path, "1.1", status), None)
        return HealthCheckFilter().filter(record)

    assert not shown("/api/v1/health", 200)
    assert shown("/api/v1/health", 500)
    assert shown("/api/v1/health/documentation", 200)
    Settings().configure_logging()
    Settings().configure_logging()
    assert sum(isinstance(f, HealthCheckFilter) for f in logging.getLogger("uvicorn.access").filters) == 1
