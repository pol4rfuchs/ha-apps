import asyncio
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi import HTTPException

from conftest import FakeCore
from storybook import api, api_extra, api_ops
from storybook.engines import guard, rescan, search, transfer
from storybook.engines.state import maintenance, scan_lock
from storybook.storage import db
from test_sprint_d import q, request_for, run_env


def ops_request(db_path):
    request = request_for(db_path, None)
    request.app.state.data_dir = db_path.parent
    return request


async def populated(db_path, extra=None):
    """Onboarded database plus some of the person's own content."""
    async def scenario(env, transport):
        request = ops_request(db_path)
        page = await api_extra.create_page(request, api_extra.PageIn(doc_type="recovery", title="Restore runbook", user_markdown="Step one: breathe"))
        issue = await api_extra.create_issue(request, api_extra.IssueIn(title="Lamp flickers", description_md="needs-a-new-driver"))
        await api_extra.create_link(request, api_extra.LinkIn(source_kind="issue", source_id=issue["id"], target_key="ha:device:dev1", relation="related_to_issue"))
        project = await api_extra.create_project(request, api_extra.ProjectIn(title="Garden lights"))
        await api_extra.add_item(request, project["id"], api_extra.ItemIn(kind="decision", title="Use Zigbee", body_md="range"))
        doc_id = q(db_path, "SELECT id FROM documents WHERE slug='device-dev1'")[0][0]
        etag = q(db_path, "SELECT updated_at FROM documents WHERE id=?", (doc_id,))[0][0]
        await api.save_notes(request, doc_id, api.NotesBody(user_markdown="behind the sofa", etag=etag))
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        if extra:
            await extra(env, transport)
    await run_env(db_path, scenario)


def table_dump(db_path, tables):
    out = {}
    conn = db.connect(db_path)
    try:
        for t in tables:
            cols = transfer.table_columns(conn, t)
            out[t] = sorted(json.dumps(dict(zip(cols, row)), sort_keys=True, default=str) for row in conn.execute(f"SELECT {', '.join(cols)} FROM {t}"))
    finally:
        conn.close()
    return out


def rewrite_zip(src: Path, dest: Path, change):
    """Copies a package, letting `change(name, data) -> (name, data) | None` alter or drop members."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            result = change(info.filename, zin.read(info.filename))
            if result:
                zout.writestr(result[0], result[1])
    return dest


def replace_member(src: Path, dest: Path, member: str, data: bytes) -> Path:
    """Replaces one content file and fixes its checksum, so the check that should fire is not the checksum."""
    import hashlib
    with zipfile.ZipFile(src) as z:
        manifest = json.loads(z.read("manifest.json"))
    manifest["checksums_sha256"][member] = hashlib.sha256(data).hexdigest()

    def change(name, old):
        if name == member:
            return (name, data)
        if name == "manifest.json":
            return (name, json.dumps(manifest).encode())
        return (name, old)
    return rewrite_zip(src, dest, change)


def register(db_path, package: Path) -> int:
    """Stands in for the upload route: validates and records the package like import_validate does."""
    dest = db_path.parent / "imports"
    dest.mkdir(exist_ok=True)
    stored = dest / "upload-test.zip"
    stored.write_bytes(package.read_bytes())
    report = transfer.validate_package(stored, db_path)
    conn = db.connect(db_path)
    try:
        return conn.execute("INSERT INTO imports(created_at, dry_run_at, status, report_redacted_json, filename) VALUES ('t','t','validated',?,?)",
                            (json.dumps(report), stored.name)).lastrowid
    finally:
        conn.close()


def test_full_export_restores_everything(db_path, run):
    run(populated(db_path))
    exported = transfer.create_export(db_path, db_path.parent, "user_content")
    package = db_path.parent / "exports" / exported["filename"]
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == "homelab-storybook" and manifest["includes_user_content"] is True and manifest["encrypted"] is False
    assert set(manifest["checksums_sha256"]) == {n for n in zipfile.ZipFile(package).namelist() if n.startswith("content/")}

    keep = ("inventory_objects", "inventory_versions", "changes", "issues", "projects", "project_items", "links", "snapshots", "collection_runs")
    before = table_dump(db_path, keep)
    edges = lambda: q(db_path, "SELECT from_key, to_key, relation, evidence_type, confidence FROM relationships ORDER BY 1,2,3")  # noqa: E731
    edges_before = edges()  # rebuilt after a restore, so only their content (not last_seen_at) is compared
    assert edges_before
    notes_before = q(db_path, "SELECT slug, user_markdown FROM documents ORDER BY slug")
    assert any("breathe" in n[1] for n in notes_before)

    # damage the live data after the export
    conn = db.connect(db_path)
    conn.execute("DELETE FROM issues")
    conn.execute("UPDATE documents SET user_markdown='overwritten'")
    conn.execute("DELETE FROM relationships")
    conn.close()

    import_id = register(db_path, package)
    request = ops_request(db_path)
    result = run(api_ops.import_apply(request, import_id, api_ops.ApplyIn(confirm_text="RESTORE")))
    assert result["status"] == "restored" and Path(db_path.parent / "backups" / result["pre_restore_backup"]).exists()
    assert table_dump(db_path, keep) == before
    assert edges() == edges_before
    assert q(db_path, "SELECT slug, user_markdown FROM documents ORDER BY slug") == notes_before
    assert maintenance.on is False
    assert q(db_path, "SELECT status FROM imports WHERE status='applied'") == [("applied",)]
    # derived data is rebuilt and searchable again
    assert search.query(db_path, "driver")[0]["key"].startswith("issue:")
    # the pre-restore backup holds the damaged state, so a mistaken restore can be undone by hand
    backup = sqlite3.connect(db_path.parent / "backups" / result["pre_restore_backup"])
    assert backup.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 0
    backup.close()


def test_restricted_export_has_no_personal_content_and_cannot_restore(db_path, run):
    run(populated(db_path))
    exported = transfer.create_export(db_path, db_path.parent, "restricted")
    package = db_path.parent / "exports" / exported["filename"]
    with zipfile.ZipFile(package) as archive:
        names = set(archive.namelist())
        docs = [json.loads(line) for line in archive.read("content/documents.jsonl").decode().splitlines()]
    assert "content/issues.jsonl" not in names and "content/projects.jsonl" not in names and "content/links.jsonl" not in names
    assert all(d["origin"] == "generated" and d["user_markdown"] == "" for d in docs)
    blob = b"".join(zipfile.ZipFile(package).read(n) for n in names)
    for secret in (b"breathe", b"needs-a-new-driver", b"behind the sofa", b"SN-CANARY", b"hunter2"):
        assert secret not in blob
    report = transfer.validate_package(package, db_path)
    assert report["can_apply"] is False and report["apply_blocked_reason"] == "no_user_content"
    import_id = register(db_path, package)
    with pytest.raises(HTTPException) as err:
        run(api_ops.import_apply(ops_request(db_path), import_id, api_ops.ApplyIn(confirm_text="RESTORE")))
    assert err.value.status_code == 409 and err.value.detail == "no_user_content"


def test_second_confirmation_is_required(db_path, run):
    run(populated(db_path))
    package = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    import_id = register(db_path, package)
    with pytest.raises(HTTPException) as err:
        run(api_ops.import_apply(ops_request(db_path), import_id, api_ops.ApplyIn(confirm_text="yes")))
    assert err.value.detail == "confirm_text_required"
    assert q(db_path, "SELECT COUNT(*) FROM issues")[0][0] == 1  # nothing happened


@pytest.mark.parametrize("name,change,code", [
    ("tampered", lambda n, d: (n, d + b'{"id":99}\n') if n == "content/issues.jsonl" else (n, d), "checksum_mismatch"),
    ("slip", lambda n, d: ("../evil.jsonl", d) if n == "content/links.jsonl" else (n, d), "unsafe_path"),
    ("absolute", lambda n, d: ("/etc/passwd", d) if n == "content/links.jsonl" else (n, d), "unsafe_path"),
    ("extra_entry", lambda n, d: (n, d) if n != "schema.json" else ("content/other.jsonl", d), "unexpected_entry"),
    ("no_manifest", lambda n, d: None if n == "manifest.json" else (n, d), "manifest_missing"),
    ("bad_manifest", lambda n, d: (n, b"{not json") if n == "manifest.json" else (n, d), "manifest_invalid"),
    ("wrong_format", lambda n, d: (n, json.dumps({**json.loads(d), "format": "other"}).encode()) if n == "manifest.json" else (n, d), "format_unsupported"),
    ("newer_schema", lambda n, d: (n, json.dumps({**json.loads(d), "database_schema_version": 999}).encode()) if n == "manifest.json" else (n, d), "schema_too_new"),
])
def test_tampered_packages_are_rejected(db_path, run, tmp_path, name, change, code):
    run(populated(db_path))
    original = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    bad = rewrite_zip(original, tmp_path / f"{name}.zip", change)
    with pytest.raises(transfer.TransferError) as err:
        transfer.validate_package(bad, db_path)
    assert err.value.code == code


def test_garbage_bombs_and_bad_rows_are_rejected(db_path, run, tmp_path, monkeypatch):
    run(populated(db_path))
    original = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"this is not a zip at all")
    with pytest.raises(transfer.TransferError) as err:
        transfer.validate_package(junk, db_path)
    assert err.value.code == "not_a_zip"
    truncated = tmp_path / "cut.zip"
    truncated.write_bytes(original.read_bytes()[:200])
    with pytest.raises(transfer.TransferError):
        transfer.validate_package(truncated, db_path)
    monkeypatch.setattr(transfer, "MAX_MEMBER_BYTES", 2048)
    bomb = rewrite_zip(original, tmp_path / "bomb.zip", lambda n, d: (n, b"0" * 60000) if n == "content/links.jsonl" else (n, d))
    with pytest.raises(transfer.TransferError) as err:
        transfer.validate_package(bomb, db_path)
    assert err.value.code == "zip_bomb"
    monkeypatch.undo()

    nested = replace_member(original, tmp_path / "row.zip", "content/issues.jsonl", b'{"id": 1, "title": {"nested": "object"}}\n')
    with pytest.raises(transfer.TransferError) as err:
        transfer.validate_package(nested, db_path)
    assert err.value.code == "row_invalid"
    unknown = replace_member(original, tmp_path / "col.zip", "content/issues.jsonl", b'{"id": 1, "not_a_column": 5}\n')
    with pytest.raises(transfer.TransferError) as err:
        transfer.validate_package(unknown, db_path)
    assert err.value.code == "row_invalid"


def test_failed_restore_leaves_the_original_untouched(db_path, run, monkeypatch):
    run(populated(db_path))
    package = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    import_id = register(db_path, package)
    before = table_dump(db_path, ("issues", "documents", "inventory_objects"))

    def broken(package, temp_db):
        temp_db.write_bytes(b"half written")
        raise transfer.TransferError("load_failed", "OSError")

    monkeypatch.setattr(transfer, "build_restore_db", broken)
    with pytest.raises(HTTPException) as err:
        run(api_ops.import_apply(ops_request(db_path), import_id, api_ops.ApplyIn(confirm_text="RESTORE")))
    assert err.value.status_code == 500 and err.value.detail == "load_failed"
    assert table_dump(db_path, ("issues", "documents", "inventory_objects")) == before
    assert not (db_path.parent / "storybook.restore.db").exists()  # no leftover temp database
    assert maintenance.on is False  # the app is writable again
    assert q(db_path, "SELECT status FROM imports WHERE id=?", (import_id,)) == [("failed",)]


def test_swap_failure_puts_the_backup_back(db_path, run, tmp_path):
    run(populated(db_path))
    backup = transfer.backup_current(db_path, db_path.parent)
    good = backup.read_bytes()
    temp = db_path.parent / "storybook.restore.db"
    temp.write_bytes(b"not a database at all, just bytes")
    with pytest.raises(transfer.TransferError) as err:
        transfer.swap_in(db_path, temp, backup)
    assert err.value.code == "swap_failed_rolled_back"
    assert db_path.read_bytes() == good  # byte for byte the pre-restore state
    assert q(db_path, "SELECT COUNT(*) FROM issues") == [(1,)]


def test_broken_constraints_are_caught_before_the_swap(db_path, run, tmp_path):
    run(populated(db_path))
    original = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    # a task that belongs to a project that does not exist: valid JSON, broken foreign key
    row = {"id": 5, "project_id": 999, "kind": "task", "title": "orphan", "body_md": "", "state": "todo", "created_at": "t", "updated_at": "t"}
    broken = replace_member(original, tmp_path / "fk.zip", "content/project_items.jsonl", (json.dumps(row) + "\n").encode())
    transfer.validate_package(broken, db_path)  # the dry run reads rows, constraints are enforced while loading
    temp = db_path.parent / "storybook.restore.db"
    with pytest.raises(transfer.TransferError) as err:
        transfer.build_restore_db(broken, temp)
    assert err.value.code == "foreign_key_violation"
    assert q(db_path, "SELECT COUNT(*) FROM issues") == [(1,)]  # the live database was never touched


def test_restore_refuses_while_a_scan_runs(db_path, run):
    run(populated(db_path))
    package = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    import_id = register(db_path, package)

    async def go():
        async with scan_lock:
            with pytest.raises(HTTPException) as err:
                await api_ops.import_apply(ops_request(db_path), import_id, api_ops.ApplyIn(confirm_text="RESTORE"))
            return err.value.detail

    assert run(go()) == "a_scan_is_running"


def test_disk_full_blocks_export_scan_and_restore(db_path, run, monkeypatch):
    run(populated(db_path))
    monkeypatch.setattr(guard, "free_bytes", lambda path: 10 * guard.MIB)
    with pytest.raises(guard.DiskLow):
        transfer.create_export(db_path, db_path.parent, "restricted")
    result = run(api_ops.create_export(ops_request(db_path), api_ops.ExportIn(mode="restricted")))
    assert result.status_code == 507

    async def scan():
        with pytest.raises(rescan.RescanRefused) as err:
            await rescan.rescan(None, db_path, "manual", min_interval=0)
        return err.value.reason

    assert run(scan()) == "disk_low"
    assert guard.disk_state(db_path.parent) == "critical"


def test_user_content_export_needs_explicit_confirmation(db_path, run):
    with pytest.raises(HTTPException) as err:
        run(api_ops.create_export(ops_request(db_path), api_ops.ExportIn(mode="user_content", confirm_user_content=False)))
    assert err.value.detail == "confirm_user_content_required"


def test_leftover_temp_database_is_removed_at_start(tmp_path):
    for name in ("storybook.restore.db", "storybook.restore.db-wal"):
        (tmp_path / name).write_bytes(b"x")
    transfer.cleanup_leftovers(tmp_path)
    assert list(tmp_path.glob("storybook.restore.db*")) == []


def test_mutating_requests_pause_during_a_restore(db_path):
    from fastapi.testclient import TestClient
    from storybook import main
    with TestClient(main.app, client=("172.30.32.2", 5000)) as client:
        maintenance.on, maintenance.reason = True, "restore"
        try:
            blocked = client.post("/api/v1/projects", json={"title": "x"}, headers={"X-Storybook-Request": "1"})
            assert blocked.status_code == 503 and blocked.json()["reason"] == "restore"
            assert client.get("/api/v1/health").status_code == 200  # reading stays possible
            assert client.get("/api/v1/maintenance/status").json()["maintenance"]["on"] is True
        finally:
            maintenance.on, maintenance.reason = False, None
        assert client.post("/api/v1/projects", json={"title": "after"}, headers={"X-Storybook-Request": "1"}).status_code == 200


def test_damaged_bytes_inside_the_archive_are_a_clean_rejection(db_path, run, tmp_path):
    run(populated(db_path))
    original = db_path.parent / "exports" / transfer.create_export(db_path, db_path.parent, "user_content")["filename"]
    raw = original.read_bytes()
    with zipfile.ZipFile(original) as z:
        expected = {n: z.read(n) for n in z.namelist()}
    rejected = accepted = 0
    for position in range(len(raw) // 4, len(raw) - 40, max(1, len(raw) // 60)):  # damage the file at many places
        damaged = bytearray(raw)
        damaged[position] ^= 0xFF
        path = tmp_path / f"damaged-{position}.zip"
        path.write_bytes(bytes(damaged))
        try:
            transfer.validate_package(path, db_path)
        except transfer.TransferError:
            rejected += 1  # a clean rejection; any other exception type would fail this test
            continue
        accepted += 1
        # damage in bytes that carry no meaning (for example a timestamp in a header) may pass,
        # but then every file inside must still be byte for byte what was exported
        with zipfile.ZipFile(path) as z:
            assert {n: z.read(n) for n in z.namelist()} == expected
    assert rejected >= 20 and rejected + accepted > 40
