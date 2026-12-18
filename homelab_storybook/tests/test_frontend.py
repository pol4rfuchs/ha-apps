import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
UI_FILES = ("lib.js", "views_a.js", "views_b.js", "views_c.js", "app.js", "theme.js")
# The one URL-shaped string the UI may contain: the SVG namespace identifier that createElementNS needs. It is a name, not a request.
SVG_NS = "http://www.w3.org/2000/svg"

# Keys the code builds at runtime as "prefix." + value. Every value must exist in both languages.
DYNAMIC = {
    "nav.": ["overview", "network", "devices", "automations", "apps", "journal", "issues", "recovery", "projects"],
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
        text = (DIST / name).read_text(encoding="utf-8").replace(SVG_NS, "")
        assert "http://" not in text and "https://" not in text, name  # no CDN, no external calls
        assert 'fetch("/' not in text and "fetch('/" not in text, name  # relative to the Ingress path
        assert "@import" not in text and "@font-face" not in text, name  # no web fonts, no imported sheets


def test_svg_namespace_is_the_only_url_shaped_string():
    """The exception above must stay that narrow: the namespace is allowed in lib.js only, and only for createElementNS."""
    for name in ("index.html", "style.css") + UI_FILES:
        text = (DIST / name).read_text(encoding="utf-8")
        if name != "lib.js":
            assert SVG_NS not in text, name
    lib = (DIST / "lib.js").read_text(encoding="utf-8")
    assert lib.count(SVG_NS) == 1 and "createElementNS(SVG_NS" in lib


ALLOWED_RESOURCES = {"data:,", "theme.js", "style.css", "app.js"}


class _PageScan(HTMLParser):
    """Collect what the CSP cares about. The parser lower-cases tag and attribute names and hands script content over as raw data."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts = []  # one dict per <script>: {"attrs": {...}, "body": str}
        self.styles = 0
        self.handlers = []  # names of on...= attributes
        self.resources = []  # every src/href value
        self._open = None

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name.startswith("on"):
                self.handlers.append(name)
            if name in ("src", "href") and value is not None:
                self.resources.append(value)
        if tag == "style":
            self.styles += 1
        if tag == "script":
            self._open = {"attrs": dict(attrs), "body": ""}
            self.scripts.append(self._open)

    def handle_endtag(self, tag):
        if tag == "script":
            self._open = None

    def handle_data(self, data):
        if self._open is not None:
            self._open["body"] += data

    def unknown_decl(self, data):
        if self._open is not None:
            self._open["body"] += data


def csp_problems(page):
    """Return the reasons a page breaks the CSP promises (empty list = fine)."""
    scan = _PageScan()
    scan.feed(page)
    scan.close()
    problems = []
    for script in scan.scripts:
        src = script["attrs"].get("src") or ""
        if not src or src.startswith("/") or ":" in src:
            problems.append("script without a relative src: %r" % (script["attrs"],))  # no leading slash, no scheme
        if script["body"].strip():
            problems.append("inline script body")
    problems += ["event handler attribute: " + name for name in scan.handlers]
    if scan.styles:
        problems.append("style block")
    for url in scan.resources:
        if not url.startswith("#") and url not in ALLOWED_RESOURCES:
            problems.append("resource outside the allowlist: " + url)
    return problems


def test_index_html_has_no_inline_code():
    """The CSP allows scripts from the app itself only: no inline script, no on...= attribute, no <style> block."""
    page = (DIST / "index.html").read_text(encoding="utf-8")
    assert csp_problems(page) == []
    assert "app.js" in page  # the scan really saw the scripts


@pytest.mark.parametrize("page", [
    "<SCRIPT>alert(1)</SCRIPT>",
    '<script data-src="app.js"></script>',
    '<script src="app.js"><!-- x --> alert(1)</script>',
    '<link HREF="/outside.css">',
    '<script src="/abs.js"></script>',
    '<script src="https://example.com/x.js"></script>',
    '<img SRC="x.png" onerror="alert(1)">',
    "<STYLE>body{}</STYLE>",
])
def test_csp_check_rejects_bad_pages(page):
    assert csp_problems(page)


def test_dark_is_the_default_theme():
    """No saved choice means dark. A saved choice uses the same keys as before (sb-theme)."""
    css = (DIST / "style.css").read_text(encoding="utf-8")
    assert "prefers-color-scheme" not in css
    root = css[css.index(":root {"):]
    assert "--bg: #0b1120" in root[: root.index("}")]
    assert 'data-theme="light"' in css
    page = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'data-theme="dark"' in page and 'src="theme.js"' in page
    assert '"sb-theme"' in (DIST / "theme.js").read_text(encoding="utf-8")
    assert '"sb-theme"' in (DIST / "app.js").read_text(encoding="utf-8") and '"sb-lang"' in (DIST / "lib.js").read_text(encoding="utf-8")


def test_svg_is_built_with_create_element_ns():
    """h() makes HTML elements only. Every SVG node goes through svg(), which uses the namespace."""
    for name in UI_FILES:
        text = (DIST / name).read_text(encoding="utf-8")
        assert 'h("svg"' not in text and "h('svg'" not in text, name
        assert "createElement(\"svg\"" not in text and "DOMParser" not in text, name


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
