"""Structure checks for the web UI template (no Flask needed).

The template is one file with inline CSS and JavaScript. These tests read it as text and catch the
mistakes a large rewrite makes easily: a script that looks up an element that no longer exists, a
fetch that bypasses the ingress path, an external resource, a missing settings field.
"""
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import UNBOUND_DIR, WEB_DIR, install_flask_stub, load_module

TEMPLATE = WEB_DIR / "templates" / "index.html"
REPO_ROOT = UNBOUND_DIR.parent
SIZE_BUDGET = 140 * 1024

PAGES = [
    "overview", "query-log", "performance", "cache", "network",
    "blocklists", "whitelist", "local-records", "stub-zones",
    "security", "advanced",
]

HTML = TEMPLATE.read_text(encoding="utf-8")
SCRIPT = HTML[HTML.rindex("<script>"):]
MARKUP = HTML[:HTML.rindex("<script>")]


def balanced_call_end(text, start):
    """Index after the parenthesis that closes the one at text[start]."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def strip_calls(text, names):
    """Remove name(...) calls (nested parentheses allowed) from a line."""
    out = text
    for name in names:
        while True:
            m = re.search(r"\b" + re.escape(name) + r"\(", out)
            if not m:
                break
            end = balanced_call_end(out, m.end() - 1)
            out = out[:m.start()] + out[end:]
    return out


def test_size_budget():
    assert TEMPLATE.stat().st_size <= SIZE_BUDGET


def test_no_external_resources():
    assert not re.search(r"<link\b", HTML, re.I)
    assert not re.search(r"<script[^>]+\bsrc\s*=", HTML, re.I)
    assert not re.search(r"\b(?:src|href|action|poster|data)\s*=\s*[\"']\s*(?:https?:)?//", HTML, re.I)
    assert not re.search(r"url\(\s*[\"']?\s*(?:https?:)?//", HTML, re.I)
    assert "@import" not in HTML
    assert not re.search(r"\b(?:fetch|open|import)\(\s*[\"'`]https?:", HTML)


def test_csp_allows_only_own_origin():
    csp = re.search(r'Content-Security-Policy"\s+content="([^"]+)"', HTML).group(1)
    assert "default-src 'none'" in csp
    assert "connect-src 'self'" in csp
    assert "base-uri 'none'" in csp
    assert "form-action 'none'" in csp
    assert not re.search(r"https?:", csp)


def test_all_pages_and_navigation():
    for page in PAGES:
        assert f'id="tab-{page}"' in MARKUP, page
        assert f'class="navitem" data-tab="{page}"' in MARKUP, page
    tabs = set(re.findall(r'data-tab="([^"]+)"', MARKUP))
    assert tabs == set(PAGES)
    for tab in tabs:
        assert f'id="tab-{tab}"' in MARKUP, tab
    assert 'aria-label="Main navigation"' in MARKUP
    assert 'id="bottom-nav"' in MARKUP and 'id="more-btn"' in MARKUP
    for group in ("Monitoring", "DNS management", "System"):
        assert f'class="navlabel" aria-hidden="true">{group}<' in MARKUP, group


def test_script_element_ids_exist_in_markup():
    ids = set(re.findall(r'\bid="([^"]+)"', MARKUP))
    used = set()
    for pattern in (
        r'getElementById\(\s*["\']([^"\']+)["\']',
        r'\b_bind\(\s*["\']([^"\']+)["\']',
        r'\b_enter\(\s*["\']([^"\']+)["\']',
        r'\bshowSectionStatus\(\s*["\']([^"\']+)["\']',
        r'\brenderBarRows\(\s*["\']([^"\']+)["\']',
        r'\brenderDonutChart\([^,]+,\s*["\']([^"\']+)["\']',
    ):
        used.update(re.findall(pattern, SCRIPT))
    assert used, "no ids found, the pattern is wrong"
    # ids built at run time ("cfg-" + key, "tab-" + id, "new-" + prefix) are checked by their own tests
    used = {u for u in used if not u.endswith("-")}
    assert sorted(used - ids) == []


def test_bound_values_have_an_element():
    keys = set(re.findall(r'\bdata-k="([^"]+)"', MARKUP))
    bound = set(re.findall(r'\bbind\(\s*["\']([^"\']+)["\']', SCRIPT))
    assert bound, "no bind() calls found"
    assert sorted(bound - keys) == []
    # Elements nobody fills would show "--" forever.
    assert sorted(keys - bound) == []


def test_all_fetches_use_apiurl():
    calls = re.findall(r"\bfetch\(([^)]*)\)?", SCRIPT)
    assert len(calls) >= 15
    for call in calls:
        assert call.lstrip().startswith("apiUrl("), call
    assert not re.search(r"fetch\(\s*[\"'`]/", SCRIPT)
    # No absolute path to the host in markup (ingress serves the page below a token path).
    assert not re.search(r'(?:href|src)="/', MARKUP)
    assert "const BASE = window.location.pathname" in SCRIPT


def test_settings_fields_present():
    bools = re.search(r"var BOOL_KEYS = \[(.*?)\];", SCRIPT, re.S).group(1)
    ints = re.search(r"var INT_KEYS = \[(.*?)\];", SCRIPT, re.S).group(1)
    bool_keys = re.findall(r'"(\w+)"', bools)
    int_keys = re.findall(r'"(\w+)"', ints)
    assert len(bool_keys) == 28 and len(int_keys) == 15
    for key in bool_keys:
        assert re.search(r'<input type="checkbox" id="cfg-%s">' % key, MARKUP), key
    for key in int_keys:
        assert re.search(r'<input type="number" id="cfg-%s"' % key, MARKUP), key
    # The two list settings keep their editors and the Quad9 shortcut.
    for ident in ("acl-list", "new-acl", "add-acl-btn", "forward-list", "new-forward",
                  "add-forward-btn", "quad9-dot-btn"):
        assert f'id="{ident}"' in MARKUP, ident
    # Every key must be one the backend schema knows (no phantom fields).
    install_flask_stub()
    config_gen = load_module("config_gen_for_ui_test", WEB_DIR / "config_gen.py")
    unknown = [k for k in bool_keys + int_keys if k not in config_gen.CONFIG_SCHEMA]
    assert unknown == []


def test_save_and_reset_on_every_settings_page():
    for page in ("network", "performance", "cache", "security", "advanced"):
        start = MARKUP.index(f'id="tab-{page}"')
        nxt = MARKUP.find('class="tab-content', start + 10)
        section = MARKUP[start:nxt if nxt != -1 else len(MARKUP)]
        assert 'data-action="saveSettings"' in section, page
        assert 'data-action="resetSettings"' in section, page


def test_functions_kept():
    for name in ("showTab", "showToast", "apiUrl", "escapeHtml", "collectSettings", "saveSettings",
                 "resetSettings", "exportSettings", "importSettings", "validateCustomConfig",
                 "flushDomain", "flushAllCache", "clearQueryLog", "toggleAcme"):
        assert re.search(r"function %s\(" % name, SCRIPT), name
    assert "confirm(" in SCRIPT


def test_no_inline_event_handlers():
    assert not re.search(r"\son[a-z]+\s*=", MARKUP, re.I)
    assert not re.search(r"""['"]\s+on[a-z]+\s*=""", SCRIPT)
    assert "javascript:" not in HTML.lower()


def test_no_demo_leftovers():
    low = HTML.lower()
    for word in ("simulation", "demo", "prototype", "beispiel", "offline"):
        assert word not in low, word


def test_english_only():
    spec = importlib.util.spec_from_file_location("check_english_only", REPO_ROOT / "scripts" / "check_english_only.py")
    if not (REPO_ROOT / "scripts" / "check_english_only.py").exists():
        pytest.skip("scripts/check_english_only.py not found")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.check_text(HTML) == []


def test_theme_follows_system_unless_saved():
    assert '"unbound-theme"' in SCRIPT or "'unbound-theme'" in HTML
    assert "(prefers-color-scheme: light)" in HTML
    assert "function savedTheme()" in HTML
    # The saved value wins, the system value is the fallback.
    assert re.search(r'setAttribute\("data-theme", savedTheme\(\) \|\| systemTheme\(\)\)', HTML)
    # A change of the system setting is followed only while nothing is saved.
    assert re.search(r"if \(!savedTheme\(\)\)", SCRIPT)
    # The page stays usable without localStorage.
    assert "var mem = {}" in HTML
    assert "unbound-active-tab" in SCRIPT


def test_polling_unchanged():
    assert SCRIPT.count("setInterval(") == 1
    assert re.search(r"setInterval\(function\(\) \{ if \(!document\.hidden\) fetchStats\(\); \}, 10000\);", SCRIPT)
    assert "upstreamTick++ % 3 === 0" in SCRIPT
    assert "requestAnimationFrame" not in HTML
    assert "setTimeout(" in SCRIPT  # only for toasts, status messages and object URLs
    assert "@keyframes" not in HTML


def test_activity_history_is_bounded_and_in_memory_only():
    assert re.search(r"var ACTIVITY_MAX = \d+;", SCRIPT)
    limit = int(re.search(r"var ACTIVITY_MAX = (\d+);", SCRIPT).group(1))
    assert limit <= 120
    assert "activity.shift()" in SCRIPT
    assert "since this page was opened" in MARKUP
    # Nothing about the history is written to storage.
    body = SCRIPT[SCRIPT.index("function recordActivity"):SCRIPT.index("function renderActivity")]
    assert "_store" not in body and "localStorage" not in body


def function_source(name):
    start = SCRIPT.index(f"function {name}(")
    end = balanced_call_end(SCRIPT, SCRIPT.index("{", start) - 1) if False else None
    depth = 0
    for i in range(SCRIPT.index("{", start), len(SCRIPT)):
        if SCRIPT[i] == "{":
            depth += 1
        elif SCRIPT[i] == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    return SCRIPT[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_csv_cells_are_quoted_and_formula_safe():
    program = function_source("csvCell") + "\n" + function_source("buildQueryLogCsv") + r"""
const cases = ['example.org', '=cmd|calc', '+1', '-1', '@sum', 'a"b', 'a,b', 'two\nlines', '', null, '\tx'];
console.log(JSON.stringify(cases.map(csvCell)));
console.log(JSON.stringify(buildQueryLogCsv([{timestamp: 0, client: '192.0.2.1', domain: '=evil.example', type: 'A'}])));
"""
    out = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout.splitlines()
    import json
    cells = json.loads(out[0])
    assert cells[0] == '"example.org"'
    assert cells[1] == '"\'=cmd|calc"'
    assert cells[2] == '"\'+1"' and cells[3] == '"\'-1"' and cells[4] == '"\'@sum"'
    assert cells[5] == '"a""b"'
    assert cells[6] == '"a,b"'
    assert cells[7] == '"two\nlines"'
    assert cells[8] == '""' and cells[9] == '""'
    assert cells[10] == '"\'\tx"'
    csv_text = json.loads(out[1])
    lines = csv_text.split("\r\n")
    assert lines[0] == '"time","client","domain","type"'
    assert lines[1] == '"1970-01-01T00:00:00.000Z","192.0.2.1","\'=evil.example","A"'
    assert lines[2] == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_csv_export_takes_all_loaded_rows_even_with_a_filter_active():
    program = function_source("csvCell") + "\n" + function_source("buildQueryLogCsv") + "\n" + function_source("stampedName") + "\n" + function_source("exportQueryLog") + r"""
var queryLogData = [
  {timestamp: 0, client: '192.0.2.1', domain: 'a.example', type: 'A'},
  {timestamp: 1, client: '192.0.2.2', domain: 'b.example', type: 'AAAA'}];
// a type filter for A is active: the view would show one row
function filteredQueryLog() { return queryLogData.filter(function(e) { return e.type === 'A'; }); }
var saved = null, savedName = null;
function showSectionStatus() {}
function downloadBlob(blob, name) { saved = blob; savedName = name; }
function Blob(parts) { this.text = parts[0]; }
exportQueryLog();
console.log(JSON.stringify(saved.text));
console.log(JSON.stringify(savedName));
"""
    out = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout
    import json
    text, name = out.splitlines()
    assert re.fullmatch(r"unbound-query-log-\d{4}-\d{2}-\d{2}_\d{4}\.csv", json.loads(name))
    lines = json.loads(text).split("\r\n")
    assert len(lines) == 4  # header, two rows, trailing empty
    assert "a.example" in lines[1] and "b.example" in lines[2]


# Callback variables that hold API data in the builders below.
DATA_NAMES = r"\b(?:item|rec|zone|srv|entry|it|e|raw)\.[A-Za-z_]"
SAFE_WRAPPERS = ["escapeHtml", "fmtInt", "fmtMs", "formatTime", "formatDate", "formatBytes", "barWidth", "pctText", "chartColor"]


def test_api_data_is_escaped_before_it_becomes_html():
    """Every line that builds HTML uses API fields only inside escapeHtml() or a number formatter.

    A pragmatic check, not a parser: lines that really are safe for another reason carry
    the marker "xss-ok" and a reason (they appear in build.md as hand-checked).
    """
    problems = []
    for number, line in enumerate(SCRIPT.split("\n"), 1):
        if "xss-ok" in line:
            continue
        if not re.search(r"""['"]<[a-z/]""", line):
            continue
        code = strip_calls(line, SAFE_WRAPPERS)
        code = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", code)  # string literals
        if re.search(DATA_NAMES, code):
            problems.append((number, line.strip()))
    assert problems == []


DUAL_DOT = [
    "9.9.9.9@853#dns.quad9.net", "149.112.112.112@853#dns.quad9.net",
    "1.1.1.2@853#security.cloudflare-dns.com", "1.0.0.2@853#security.cloudflare-dns.com",
]


def test_dual_dot_button_asks_before_it_fills_the_form():
    assert 'id="dual-dot-btn"' in MARKUP
    assert "Each provider sees part of your queries" in MARKUP
    body = function_source("applyDualDot")
    assert body.index("if (!confirm(text)) return;") < body.index("settingsForward = DUAL_DOT_SERVERS")
    listed = re.search(r"var DUAL_DOT_SERVERS = \[(.*?)\];", SCRIPT, re.S).group(1)
    assert re.findall(r'"([^"]+)"', listed) == DUAL_DOT
    # The Quad9 button is unchanged and needs no confirmation.
    quad9 = SCRIPT[SCRIPT.index("_bind('quad9-dot-btn'"):SCRIPT.index("_bind('dual-dot-btn'")]
    assert "confirm(" not in quad9


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_dual_dot_cancel_changes_nothing_and_ok_fills():
    servers = re.search(r"var DUAL_DOT_SERVERS = \[.*?\];", SCRIPT, re.S).group(0)
    program = servers + "\n" + function_source("applyDualDot") + r"""
var answer = false, asked = '', rendered = null, toasts = 0;
var settingsForward = ['192.0.2.53', '9.9.9.9@853#dns.quad9.net'];
var boxes = {'cfg-forward_tls': {checked: false}, 'cfg-forward_first': {checked: true}, 'cfg-serve_expired': {checked: false}};
var document = {getElementById: function(id) { return boxes[id]; }};
function confirm(text) { asked = text; return answer; }
function renderListItems(kind, items) { rendered = items.slice(); }
function showToast() { toasts++; }
applyDualDot();
var cancelled = JSON.stringify([settingsForward, boxes, rendered, toasts]);
answer = true;
applyDualDot();
console.log(JSON.stringify({asked: asked, cancelled: JSON.parse(cancelled), list: settingsForward, boxes: boxes, rendered: rendered}));
"""
    out = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout
    import json
    result = json.loads(out)
    assert result["cancelled"] == [
        ["192.0.2.53", DUAL_DOT[0]],
        {"cfg-forward_tls": {"checked": False}, "cfg-forward_first": {"checked": True},
         "cfg-serve_expired": {"checked": False}},
        None, 0]
    assert "These current entries are removed:\n192.0.2.53\n" in result["asked"]
    for part in DUAL_DOT + ["DNS-over-TLS: on", "Fallback to Recursion: off", "Serve Expired: on (Cache page)", "Privacy:"]:
        assert part in result["asked"], part
    assert result["list"] == DUAL_DOT and result["rendered"] == DUAL_DOT
    assert result["boxes"] == {"cfg-forward_tls": {"checked": True}, "cfg-forward_first": {"checked": False},
                               "cfg-serve_expired": {"checked": True}}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_quad9_button_still_sets_its_two_servers_and_dot_only():
    handler = SCRIPT[SCRIPT.index("_bind('quad9-dot-btn'"):SCRIPT.index("_bind('dual-dot-btn'")]
    program = r"""
var click, asked = 0, rendered = null;
var settingsForward = ['192.0.2.53'];
var boxes = {'cfg-forward_tls': {checked: false}, 'cfg-forward_first': {checked: true}, 'cfg-serve_expired': {checked: false}};
var document = {getElementById: function(id) { return boxes[id]; }};
function confirm() { asked++; return true; }
function renderListItems(kind, items) { rendered = [kind, items.slice()]; }
function _bind(id, fn) { click = fn; }
""" + handler + r"""
click();
console.log(JSON.stringify({asked: asked, list: settingsForward, rendered: rendered, boxes: boxes}));
"""
    out = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout
    import json
    assert json.loads(out) == {
        "asked": 0, "list": DUAL_DOT[:2], "rendered": ["forward", DUAL_DOT[:2]],
        "boxes": {"cfg-forward_tls": {"checked": True}, "cfg-forward_first": {"checked": True},
                  "cfg-serve_expired": {"checked": False}}}


def test_narrow_tooltips_are_placed_in_the_viewport():
    narrow = HTML[HTML.index("@media (max-width: 760px)"):HTML.index("@media (max-width: 360px)")]
    rule = re.search(r"\.tooltip-icon \.tooltip-text \{([^}]*)\}", narrow).group(1)
    for part in ("position: fixed", "bottom: calc(var(--bnav-h)", "left: 12px", "right: 12px"):
        assert part in rule, part


def test_tooltips_flip_above_when_they_would_leave_the_window():
    start = HTML.index("function placeTooltip(el)")
    func = HTML[start:HTML.index('["mouseover", "focusin"]', start)]
    program = func + r"""
var window = {innerHeight: 800};
function place(y) {
  var set = new Set(["above"]);
  var t = {classList: {add: function(c) { set.add(c); }, remove: function(c) { set.delete(c); }},
    getBoundingClientRect: function() { return {bottom: y + 18 + 8 + 100}; }};
  var icon = {querySelector: function() { return t; },
    getBoundingClientRect: function() { return {top: y, bottom: y + 18}; }};
  placeTooltip({closest: function() { return icon; }});
  return set.has("above");
}
console.log(JSON.stringify([place(100), place(780)]));
"""
    out = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[false,true]"
    assert ".tooltip-text.above { top: auto; bottom: calc(100% + 8px); }" in HTML
