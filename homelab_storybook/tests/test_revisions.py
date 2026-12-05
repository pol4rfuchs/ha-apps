import json
import zipfile

import pytest
from fastapi import HTTPException

from storybook import api, api_extra
from storybook.engines import docs, transfer
from storybook.storage import db
from test_sprint_d import q, request_for, run_env


async def save(request, doc_id, text):
    detail = await api.document(request, doc_id)
    return await api.save_notes(request, doc_id, api.NotesBody(user_markdown=text, etag=detail["etag"]))


def test_every_save_adds_a_revision_and_old_text_can_be_read(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        doc_id = q(db_path, "SELECT id FROM documents WHERE slug='device-dev1'")[0][0]
        for text in ("first", "second", "third " + "x" * 300):
            await save(request, doc_id, text)
        listing = await api.revisions(request, doc_id)
        one = await api.revision(request, doc_id, 2)
        with pytest.raises(HTTPException) as err:
            await api.revision(request, doc_id, 99)
        with pytest.raises(HTTPException) as err2:
            await api.revisions(request, 424242)
        # "restoring" an old text is just saving it again: history only grows, nothing is overwritten
        await save(request, doc_id, one["user_markdown"])
        return listing, one, err.value.status_code, err2.value.status_code, await api.revisions(request, doc_id)

    listing, one, code, code2, after = run(run_env(db_path, scenario))
    assert [r["revision_no"] for r in listing["items"]] == [3, 2, 1]
    assert len(listing["items"][0]["preview"]) == 120 and listing["items"][0]["size"] > 300
    assert one["user_markdown"] == "second"
    assert (code, code2) == (404, 404)
    assert [r["revision_no"] for r in after["items"]] == [4, 3, 2, 1] and after["items"][0]["preview"] == "second"


def test_only_the_newest_revisions_are_kept(db_path, run, monkeypatch):
    monkeypatch.setattr(api, "KEEP_REVISIONS", 3)

    async def scenario(env, transport):
        request = request_for(db_path, transport)
        doc_id = q(db_path, "SELECT id FROM documents WHERE slug='system'")[0][0]
        for i in range(6):
            await save(request, doc_id, f"text {i}")
        return [r["revision_no"] for r in (await api.revisions(request, doc_id))["items"]]

    assert run(run_env(db_path, scenario)) == [6, 5, 4]


def test_new_own_page_starts_its_history_and_scans_do_not_touch_it(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        page = await api_extra.create_page(request, api_extra.PageIn(doc_type="recovery", title="Runbook", user_markdown="step one"))
        empty = await api_extra.create_page(request, api_extra.PageIn(doc_type="custom", title="Blank"))
        docs.generate(db_path)  # a scan regenerates the generated parts: no revision for that
        docs.generate(db_path)
        return (await api.revisions(request, page["id"]))["items"], (await api.revisions(request, empty["id"]))["items"]

    first, blank = run(run_env(db_path, scenario))
    assert [r["revision_no"] for r in first] == [1] and blank == []
    assert q(db_path, "SELECT COUNT(*) FROM document_revisions WHERE document_id IN (SELECT id FROM documents WHERE origin='generated')") == [(0,)]


def test_history_survives_export_and_restore_but_not_the_restricted_export(db_path, run):
    from test_transfer import ops_request, register
    from storybook.engines.state import maintenance
    from storybook import api_ops

    async def scenario(env, transport):
        request = request_for(db_path, transport)
        doc_id = q(db_path, "SELECT id FROM documents WHERE slug='device-dev1'")[0][0]
        for text in ("alpha", "beta", "gamma"):
            await save(request, doc_id, text)
        full = transfer.create_export(db_path, db_path.parent, "user_content")
        restricted = transfer.create_export(db_path, db_path.parent, "restricted")
        before = q(db_path, "SELECT document_id, revision_no, user_markdown FROM document_revisions ORDER BY 1,2")
        conn = db.connect(db_path)
        conn.execute("DELETE FROM document_revisions")
        conn.execute("UPDATE documents SET user_markdown='overwritten'")
        conn.close()
        package = db_path.parent / "exports" / full["filename"]
        import_id = register(db_path, package)
        await api_ops.import_apply(ops_request(db_path), import_id, api_ops.ApplyIn(confirm_text="RESTORE"))
        return before, restricted

    before, restricted = run(run_env(db_path, scenario))
    assert len(before) == 3
    assert q(db_path, "SELECT document_id, revision_no, user_markdown FROM document_revisions ORDER BY 1,2") == before
    assert q(db_path, "SELECT user_markdown FROM documents WHERE slug='device-dev1'") == [("gamma",)]
    with zipfile.ZipFile(db_path.parent / "exports" / restricted["filename"]) as z:
        assert "content/document_revisions.jsonl" not in z.namelist()  # the history is the person's own content
    assert maintenance.on is False


def test_migration_gives_existing_notes_a_first_revision(tmp_path, monkeypatch):
    path = tmp_path / "storybook.db"
    full = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", full[:5])
    assert db.migrate(path) == 5
    conn = db.connect(path)
    conn.execute("INSERT INTO documents(doc_type, title, slug, user_markdown, template_version, generated_at, updated_at) VALUES ('custom','A','a','kept note',0,'t','2026-01-01T00:00:00Z')")
    conn.execute("INSERT INTO documents(doc_type, title, slug, user_markdown, template_version, generated_at, updated_at) VALUES ('custom','B','b','   ',0,'t','t')")
    conn.close()
    monkeypatch.setattr(db, "MIGRATIONS", full)
    assert db.migrate(path) == 6
    rows = q(path, "SELECT d.slug, r.revision_no, r.user_markdown FROM document_revisions r JOIN documents d ON d.id=r.document_id")
    assert rows == [("a", 1, "kept note")]  # blank notes get no revision
