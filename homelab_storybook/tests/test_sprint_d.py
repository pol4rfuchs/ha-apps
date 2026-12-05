import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from conftest import FakeCore, http_handler
from storybook import api, api_extra
from storybook.engines import health, onboarding, relations, rescan
from storybook.engines.analyze import analyze_config
from storybook.security.allowlist import ReadOnlyTransport
from storybook.storage import db

AUTO_CONFIG = {
    "id": "auto1", "alias": "Night light", "mode": "single",
    "triggers": [{"trigger": "state", "entity_id": "sensor.motion"}, {"platform": "time", "at": "22:00:00"}],
    "conditions": [{"condition": "state", "entity_id": ["light.lamp", "sensor.missing"], "state": "off"},
                   {"condition": "template", "value_template": "{{ is_state('binary_sensor.dark', 'on') }}"}],
    "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.lamp", "device_id": "0123456789abcdef0123456789abcdef"}},
                {"action": "script.say"},
                {"action": "notify.mobile", "data": {"message": "token=SUPERSECRETCANARY {{ states(my_var) }}"}}],
}


def q(db_path, sql, args=()):
    conn = db.connect(db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


class Env:
    """Fake Core plus fake config API for automations and scripts."""

    def __init__(self):
        self.core = FakeCore()
        self.configs = {"auto1": json.loads(json.dumps(AUTO_CONFIG))}
        self.script_configs = {"say": {"sequence": [{"action": "light.turn_off", "target": {"entity_id": "light.lamp"}}]}}
        self.config_status = None  # force one status for all config requests

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        for prefix, store in (("/core/api/config/automation/config/", self.configs), ("/core/api/config/script/config/", self.script_configs)):
            if path.startswith(prefix):
                if self.config_status:
                    return httpx.Response(self.config_status, json={})
                cid = path[len(prefix):]
                return httpx.Response(200, json=store[cid]) if cid in store else httpx.Response(404, json={"message": "Resource not found"})
        return http_handler()(request)

    def transport(self):
        return ReadOnlyTransport(token="t", base_url=f"http://127.0.0.1:{self.core.port}",
                                 http_transport=httpx.MockTransport(self.handler))


async def run_env(db_path, scenario, errors=None):
    env = Env()
    env.core.errors = errors or {}
    env.core.entities += [
        {"entity_id": "automation.night", "platform": "automation", "unique_id": "auto1", "name": "Night light", "device_id": None},
        {"entity_id": "automation.yaml_one", "platform": "automation", "unique_id": "yaml1", "name": "From YAML", "device_id": None},
        {"entity_id": "script.say", "platform": "script", "unique_id": "say", "name": "Say it", "device_id": None},
        {"entity_id": "sensor.motion", "platform": "demo", "device_id": "dev1"},
        {"entity_id": "binary_sensor.dark", "platform": "demo", "device_id": None},
    ]
    await env.core.start()
    try:
        transport = env.transport()
        state = await onboarding.run(transport, db_path, privacy_ack=True)
        assert state["state"] == "ready"
        return await scenario(env, transport)
    finally:
        await env.core.stop()


def request_for(db_path, transport):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(db_path=db_path, transport=transport)))


def test_analyzer_extracts_references_only():
    result = analyze_config(AUTO_CONFIG)
    assert result["refs"]["trigger"] == ["sensor.motion"]
    assert result["refs"]["condition"] == ["binary_sensor.dark", "light.lamp", "sensor.missing"]
    assert result["refs"]["action"] == ["light.lamp"]
    assert result["devices"] == ["0123456789abcdef0123456789abcdef"]
    assert result["services"] == ["light.turn_on", "notify.mobile", "script.say"]
    assert result["unresolved"] == 1  # states(my_var) is dynamic
    assert "SUPERSECRETCANARY" not in json.dumps(result)


def test_analyzer_handles_garbage():
    assert analyze_config(None)["unresolved"] == 0
    assert analyze_config({"actions": "not a list", "triggers": [1, None, {"entity_id": 5}]})["refs"]["trigger"] == []
    deep = current = {}
    for _ in range(60):
        current["x"] = {}
        current = current["x"]
    analyze_config({"actions": deep})  # must not recurse forever


def test_collection_relations_pages_and_impact(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        impact = await api_extra.get_impact(request, "ha:entity:light.lamp")
        rel = await api_extra.get_relations(request, "ha:automation:automation.night")
        return impact, rel

    impact, rel = run(run_env(db_path, scenario))
    items = {r[0]: json.loads(r[1]) for r in q(db_path, "SELECT o.stable_key, v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id WHERE o.kind IN ('automation','script')")}
    assert items["ha:automation:automation.night"]["config"] == "collected"
    assert items["ha:automation:automation.yaml_one"]["config"] == "not_available"
    assert items["ha:script:script.say"]["config"] == "collected"
    cap = q(db_path, "SELECT status FROM source_capabilities c JOIN sources s ON s.id=c.source_id WHERE s.kind='core_rest' AND c.capability='automation_config'")
    assert cap == [("partial",)]
    edges = {(a, b, r, c) for a, b, r, _, c in q(db_path, "SELECT from_key, to_key, relation, evidence_type, confidence FROM relationships")}
    assert ("ha:automation:automation.night", "ha:entity:sensor.motion", "triggers_from", "static_reference") in edges
    assert ("ha:automation:automation.night", "ha:entity:light.lamp", "controls", "static_reference") in edges
    assert ("ha:automation:automation.night", "ha:script:script.say", "invokes_script", "static_reference") in edges
    assert ("ha:device:dev1", "ha:entity:light.lamp", "has_entity", "direct_registry") in edges
    assert ("ha:entity:light.lamp", "ha:integration:acme", "registered_via", "direct_registry") in edges
    # YAML automations create no edges and are never reported as "unaffected"
    assert not [e for e in edges if e[0] == "ha:automation:automation.yaml_one"]
    assert impact["unverified_automations"] == 1
    users = {a["key"] for a in impact["affected"] if a["direction"] == "uses_this"}
    assert "ha:automation:automation.night" in users and "ha:script:script.say" in users
    assert {e["relation"] for e in rel["outgoing"]} >= {"triggers_from", "reads_state_of", "controls", "invokes_script"}
    # the raw config (canary) is nowhere in the database
    dump = json.dumps([r[0] for r in q(db_path, "SELECT redacted_json FROM inventory_versions")]) + json.dumps(
        [r[0] for r in q(db_path, "SELECT generated_markdown FROM documents")])
    assert "SUPERSECRETCANARY" not in dump
    pages = {r[0]: r[1] for r in q(db_path, "SELECT slug, generated_markdown FROM documents")}
    assert "not readable through the API" in pages["automation-automation.yaml_one"]
    assert "- sensor.motion" in pages["automation-automation.night"]
    assert "automation.night" in pages["device-dev1"]


def test_config_change_is_an_automation_modification(db_path, run):
    async def scenario(env, transport):
        env.configs["auto1"]["actions"][0]["target"]["entity_id"] = "light.other"
        await rescan.rescan(transport, db_path, "manual", min_interval=0)

    run(run_env(db_path, scenario))
    changes = q(db_path, "SELECT type, stable_key FROM changes")
    assert ("automation_modified", "ha:automation:automation.night") in changes
    stale = q(db_path, "SELECT COUNT(*) FROM relationships WHERE to_key='ha:entity:light.other' AND relation='controls'")[0][0]
    assert stale == 1
    assert q(db_path, "SELECT COUNT(*) FROM relationships WHERE from_key='ha:automation:automation.night' AND to_key='ha:entity:light.lamp' AND relation='controls'")[0][0] == 0


def test_denied_config_api_is_reported_not_hidden(db_path, run):
    async def scenario(env, transport):
        return None

    async def go():
        env_status = 403

        async def scen(env, transport):
            return None
        # a fresh DB where the config API is denied from the start
        env = Env()
        env.config_status = env_status
        env.core.entities += [{"entity_id": "automation.night", "platform": "automation", "unique_id": "auto1", "device_id": None}]
        await env.core.start()
        try:
            await onboarding.run(env.transport(), db_path, privacy_ack=True)
        finally:
            await env.core.stop()

    run(go())
    assert q(db_path, "SELECT status FROM source_capabilities c JOIN sources s ON s.id=c.source_id WHERE c.capability='automation_config'") == [("permission_denied",)]
    item = json.loads(q(db_path, "SELECT v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id WHERE o.stable_key='ha:automation:automation.night'")[0][0])
    assert item["config"] == "permission_denied" and item["refs"]["trigger"] == []


def test_transient_error_keeps_previous_item(db_path, run):
    async def scenario(env, transport):
        env.config_status = 500
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        env.config_status = None

    run(run_env(db_path, scenario))
    assert q(db_path, "SELECT COUNT(*) FROM changes")[0][0] == 0  # a flaky request is not a change
    item = json.loads(q(db_path, "SELECT v.redacted_json FROM inventory_objects o JOIN inventory_versions v ON v.object_id=o.id WHERE o.stable_key='ha:automation:automation.night'")[0][0])
    assert item["config"] == "collected"


def test_health_two_numbers_and_notes(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        before = await api_extra.health_documentation(request)
        doc_id = q(db_path, "SELECT id FROM documents WHERE slug='device-dev1'")[0][0]
        etag = q(db_path, "SELECT updated_at FROM documents WHERE id=?", (doc_id,))[0][0]
        await api.save_notes(request, doc_id, api.NotesBody(user_markdown="Mounted behind the sofa.", etag=etag))
        after = await api_extra.health_documentation(request)
        findings = await api_extra.health_findings(request)
        return before, after, findings

    before, after, findings = run(run_env(db_path, scenario))
    assert before["coverage"]["percent"] < 100  # denied sources stay in the denominator
    assert before["quality"]["n"] >= 5 and before["quality"]["percent"] is not None
    assert after["quality"]["percent"] > before["quality"]["percent"]  # a note improves the score
    assert after["coverage"] == before["coverage"]  # ...and does not touch coverage
    assert {f["id"] for f in after["factors"]} == {"identity", "fresh_sync", "metadata", "relationships", "note"}
    rules = {f["rule"] for f in findings["items"]}
    assert {"permission_denied", "unresolved_dependency"} <= rules
    unresolved = [f for f in findings["items"] if f["rule"] == "unresolved_dependency"]
    assert unresolved and "sensor.missing" in json.dumps(unresolved[0]["evidence"])


def test_yaml_only_automations_are_a_note_and_real_failures_stay_warnings(db_path):
    from storybook.engines.capability import ProbeResult, save_probes
    save_probes(db_path, [ProbeResult("core_rest", "automation_config", "unsupported", "yaml_or_no_config_api"),
                          ProbeResult("core_rest", "states", "unavailable", "network_error"),
                          ProbeResult("core_ws", "label_registry", "unsupported", "ws_unknown_command")])
    severity = {f["title"].split()[0]: f["severity"] for f in health.findings(db_path)}
    assert severity == {"core_rest/automation_config": "info", "core_rest/states": "warning", "core_ws/label_registry": "warning"}


def test_not_applicable_factor_is_left_out():
    score, factors = health.score_object("system", {"version": "2026.1"}, "2999-01-01T00:00:00Z", False, False, False)
    assert "relationships" not in factors
    assert sum(f["max"] for f in factors.values()) == 85
    full, _ = health.score_object("device", {"name": "x", "manufacturer": "y", "model": "z", "area_id": "a"},
                                  "2999-01-01T00:00:00Z", True, True, True)
    assert full == 100.0


def test_stale_objects_score_lower_and_are_reported(db_path, run):
    async def scenario(env, transport):
        conn = db.connect(db_path)
        conn.execute("UPDATE inventory_objects SET last_seen_at='2020-01-01T00:00:00Z' WHERE kind='device'")
        conn.close()
        await asyncio.to_thread(health.recompute, db_path)
        return await api_extra.health_findings(request_for(db_path, transport))

    findings = run(run_env(db_path, scenario))
    assert any(f["rule"] == "stale_source" for f in findings["items"])
    scores = q(db_path, "SELECT json_extract(factors_json,'$.fresh_sync.earned') FROM document_health h JOIN documents d ON d.id=h.document_id WHERE d.doc_type='device'")
    assert {s[0] for s in scores} == {0}


def test_own_pages_issues_projects_and_links(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        page = await api_extra.create_page(request, api_extra.PageIn(doc_type="network", title="VLAN plan", user_markdown="10 = IoT"))
        listing = await api.documents(request, type="network")
        detail = await api.document(request, page["id"])
        saved = await api.save_notes(request, page["id"], api.NotesBody(user_markdown="10 = IoT, 20 = Guest", etag=detail["etag"]))
        generated = q(db_path, "SELECT id FROM documents WHERE slug='system'")[0][0]
        with pytest.raises(HTTPException) as err:
            await api_extra.delete_page(request, generated, confirm=True)
        assert err.value.status_code == 409
        with pytest.raises(HTTPException) as err:
            await api_extra.delete_page(request, page["id"], confirm=False)
        assert err.value.status_code == 409
        issue = await api_extra.create_issue(request, api_extra.IssueIn(title="Lamp flickers", severity="high"))
        await api_extra.patch_issue(request, issue["id"], api_extra.IssuePatch(status="resolved", resolution_md="New driver"))
        reopened = (await api_extra.get_issue(request, issue["id"]))
        await api_extra.create_link(request, api_extra.LinkIn(source_kind="issue", source_id=issue["id"], target_key="ha:device:dev1", relation="related_to_issue"))
        with pytest.raises(HTTPException) as err:
            await api_extra.create_link(request, api_extra.LinkIn(source_kind="issue", source_id=issue["id"], target_key="ha:device:nope"))
        assert err.value.status_code == 422
        rel = await api_extra.get_relations(request, "ha:device:dev1")
        project = await api_extra.create_project(request, api_extra.ProjectIn(title="Garden lights"))
        await api_extra.add_item(request, project["id"], api_extra.ItemIn(kind="task", title="Buy cable"))
        await api_extra.add_item(request, project["id"], api_extra.ItemIn(kind="decision", title="Use Zigbee", body_md="Why: range"))
        task_id = (await api_extra.get_project(request, project["id"]))["items"][0]["id"]
        await api_extra.patch_item(request, project["id"], task_id, api_extra.ItemPatch(state="done"))
        await api_extra.patch_project(request, project["id"], api_extra.ProjectPatch(status="active"))
        projects = await api_extra.list_projects(request)
        await api_extra.delete_page(request, page["id"], confirm=True)
        return listing, saved, reopened, rel, projects

    listing, saved, reopened, rel, projects = run(run_env(db_path, scenario))
    assert [i["title"] for i in listing["items"]] == ["VLAN plan"] and listing["items"][0]["origin"] == "manual"
    assert saved["etag"]
    assert reopened["status"] == "resolved" and reopened["closed_at"]
    assert {"source_kind": "issue", "source_id": reopened["id"], "relation": "related_to_issue"} in rel["links"]
    assert projects["items"][0]["status"] == "active" and projects["items"][0]["tasks"] == 1 and projects["items"][0]["tasks_done"] == 1
    assert q(db_path, "SELECT COUNT(*) FROM documents WHERE origin='manual'")[0][0] == 0
    assert q(db_path, "SELECT COUNT(*) FROM app_audit WHERE action='page_deleted'")[0][0] == 1


def test_manual_pages_survive_rescans(db_path, run):
    async def scenario(env, transport):
        request = request_for(db_path, transport)
        await api_extra.create_page(request, api_extra.PageIn(doc_type="recovery", title="Restore runbook", user_markdown="Step 1"))
        env.core.devices.pop(1)
        for _ in range(2):
            await rescan.rescan(transport, db_path, "manual", min_interval=0)

    run(run_env(db_path, scenario))
    assert q(db_path, "SELECT user_markdown FROM documents WHERE origin='manual'") == [("Step 1",)]


def test_relations_are_stable_across_identical_rescans(db_path, run):
    async def scenario(env, transport):
        first = q(db_path, "SELECT from_key, to_key, relation, first_seen_at FROM relationships ORDER BY 1,2,3")
        await asyncio.sleep(1.1)
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        return first

    first = run(run_env(db_path, scenario))
    second = q(db_path, "SELECT from_key, to_key, relation, first_seen_at FROM relationships ORDER BY 1,2,3")
    assert first == second  # same edges, first_seen preserved
    assert q(db_path, "SELECT COUNT(*) FROM relationships WHERE last_seen_at > first_seen_at")[0][0] > 0
