import re
from pathlib import Path

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"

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
    "sev.": ["low", "medium", "high", "critical"],
    "severity.": ["warning", "info"],
    "tab.": ["devices", "entities", "areas", "integrations"],
    "auto.cfg.": ["collected", "not_available", "permission_denied", "invalid_id"],
    "onboarding.state.": ["new", "privacy_review", "capability_probe", "collecting_baseline", "generating_docs", "ready", "partial_ready", "failed_retryable"],
    "task.": ["todo", "doing", "done", "to_todo", "to_doing", "to_done"],
}


def keys(path: Path) -> set[str]:
    return set(re.findall(r'"([a-z0-9_]+(?:\.[a-z0-9_]+)+)":', path.read_text(encoding="utf-8")))


def test_languages_have_identical_keys():
    en, de = keys(DIST / "translations" / "en.js"), keys(DIST / "translations" / "de.js")
    assert en == de, {"only_en": sorted(en - de), "only_de": sorted(de - en)}


def test_every_used_key_exists():
    en = keys(DIST / "translations" / "en.js")
    used = set()
    for name in ("lib.js", "views_a.js", "views_b.js", "app.js"):
        text = (DIST / name).read_text(encoding="utf-8")
        used |= set(re.findall(r'\bt\("([a-z0-9_]+(?:\.[a-z0-9_]+)+)"[,)]', text))
        used |= set(re.findall(r'capabilityLine\([^,]+,\s*"([a-z0-9_.]+)"\)', text))
    for prefix, values in DYNAMIC.items():
        used |= {prefix + v for v in values}
    missing = sorted(k for k in used if k not in en)
    assert not missing, missing


def test_no_raw_html_sinks_in_the_ui():
    for name in ("lib.js", "views_a.js", "views_b.js", "app.js"):
        text = (DIST / name).read_text(encoding="utf-8")
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            assert sink not in text, f"{name} uses {sink}"


def test_ui_assets_are_relative_and_local():
    page = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'href="style.css"' in page and 'src="app.js"' in page
    for name in ("index.html", "style.css", "lib.js", "views_a.js", "views_b.js", "app.js"):
        text = (DIST / name).read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, name  # no CDN, no external calls
        assert 'fetch("/' not in text and "fetch('/" not in text, name  # relative to the Ingress path
