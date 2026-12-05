import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
UI_FILES = ("lib.js", "views_a.js", "views_b.js", "views_c.js", "app.js")

# Keys the code builds at runtime as "prefix." + value. Every value must exist in both languages.
DYNAMIC = {
    "status.": ["supported", "partial", "permission_denied", "unsupported", "unavailable", "stale", "not_collected", "initializing", "unknown"],
    "kind.": ["system", "device", "entity", "area", "floor", "label", "automation", "script", "issue", "project", "document", "network", "app", "recovery", "custom"],
    "change.": ["added", "removed", "renamed", "moved_area", "integration_changed", "version_changed", "entity_disabled",
                "relationship_changed", "automation_modified", "modified"],
    "confidence.": ["direct_registry", "static_reference", "heuristic", "manual"],
    "factor.": ["identity", "fresh_sync", "metadata", "relationships", "note"],
    "issue.status.": ["open", "in_progress", "resolved", "closed"],
    "project.status.": ["idea", "active", "paused", "done"],
    "reason.": ["baseline", "manual", "scheduled", "daily"],
    "relation.": ["has_entity", "contains", "belongs_to_area", "belongs_to_floor", "registered_via", "triggers_from",
                  "reads_state_of", "controls", "invokes_script"],
    "review.": ["proposed", "confirmed", "ignored", "confirm", "ignore"],
    "rule.": ["permission_denied", "missing_source", "stale_source", "orphan_entity", "unresolved_dependency", "unreviewed_change"],
    "finding.": ["permission_denied", "missing_source", "stale_source", "orphan_entity", "unresolved_dependency", "unreviewed_change"],
    "sev.": ["low", "medium", "high", "critical"],
    "severity.": ["warning", "info"],
    "tab.": ["devices", "entities", "areas", "integrations"],
    "auto.cfg.": ["collected", "not_available", "permission_denied", "invalid_id"],
    "onboarding.state.": ["new", "privacy_review", "capability_probe", "collecting_baseline", "generating_docs", "ready", "partial_ready", "failed_retryable"],
    "task.": ["todo", "doing", "done", "to_todo", "to_doing", "to_done"],
    "notif.event.": ["critical", "change", "info", "test"],
    "notif.status.": ["pending", "sent", "failed", "expired", "suppressed"],
    "notif.sev.": ["info", "warning", "critical"],
    "maint.disk.": ["ok", "low", "critical"],
    "transfer.mode.": ["user_content", "restricted"],
    "factor.desc.": ["identity", "fresh_sync", "metadata", "relationships", "note"],
}


def keys(path: Path) -> set[str]:
    return set(re.findall(r'"([a-z0-9_]+(?:\.[a-z0-9_]+)+)":', path.read_text(encoding="utf-8")))


def test_languages_have_identical_keys():
    en, de = keys(DIST / "translations" / "en.js"), keys(DIST / "translations" / "de.js")
    assert en == de, {"only_en": sorted(en - de), "only_de": sorted(de - en)}


def test_every_used_key_exists():
    en = keys(DIST / "translations" / "en.js")
    used = set()
    for name in UI_FILES:
        text = (DIST / name).read_text(encoding="utf-8")
        used |= set(re.findall(r'\bt\("([a-z0-9_]+(?:\.[a-z0-9_]+)+)"[,)]', text))
        used |= set(re.findall(r'capabilityLine\([^,]+,\s*"([a-z0-9_.]+)"\)', text))
    for prefix, values in DYNAMIC.items():
        used |= {prefix + v for v in values}
    missing = sorted(k for k in used if k not in en)
    assert not missing, missing


def test_every_finding_has_a_text_and_its_values():
    """Each {placeholder} of a finding text must be a value the backend sends, in both languages."""
    source = (ROOT / "backend" / "storybook" / "engines" / "health.py").read_text(encoding="utf-8")
    sent = {rule: set(re.findall(r'"(\w+)":', params)) for rule, params in
            re.findall(r'"rule": "(\w+)".*?"params": \{(.*?)\},\n', source, re.S)}
    assert set(sent) == set(DYNAMIC["finding."])
    for lang in ("en", "de"):
        text = (DIST / "translations" / f"{lang}.js").read_text(encoding="utf-8")
        for rule, values in sent.items():
            message = re.search(rf'"finding\.{rule}": "([^"]+)"', text).group(1)
            assert set(re.findall(r"\{(\w+)\}", message)) == values, (lang, rule)


def test_no_raw_html_sinks_in_the_ui():
    for name in UI_FILES:
        text = (DIST / name).read_text(encoding="utf-8")
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            assert sink not in text, f"{name} uses {sink}"


def test_ui_assets_are_relative_and_local():
    page = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'href="style.css"' in page and 'src="app.js"' in page
    for name in ("index.html", "style.css") + UI_FILES:
        text = (DIST / name).read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, name  # no CDN, no external calls
        assert 'fetch("/' not in text and "fetch('/" not in text, name  # relative to the Ingress path


def test_every_error_code_the_backend_can_return_has_a_text():
    """Codes shown to people come from the backend. Each one needs an English and a German text."""
    en = keys(DIST / "translations" / "en.js")
    codes = set()
    patterns = (r'TransferError\("([a-z_]+)"', r'InvalidTarget\("([a-z_]+)"', r'HTTPException\(\d+, "([a-z_]+)"',
                r'RescanRefused\("([a-z_]+)"', r'SendResult\("(?:failed|retry)", "([a-z_]+)"', r'"detail": "([a-z_]+)"')
    for name in ("engines/transfer.py", "engines/notify.py", "engines/rescan.py", "api_ops.py"):
        text = (ROOT / "backend" / "storybook" / name).read_text(encoding="utf-8")
        for pattern in patterns:
            codes |= set(re.findall(pattern, text))
    # codes that the UI never shows as a message on their own
    codes -= {"not_found", "ok", "restricted", "user_content", "onboarding_incomplete", "already_running", "invalid_mode", "rate_limited_manual"}
    missing = sorted(c for c in codes if "err." + c not in en)
    assert not missing, missing
