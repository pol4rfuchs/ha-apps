"""Route checks for the web UI against real Flask.

The other tests replace Flask with a stub (see conftest.py), and that stub is already in
`sys.modules` once any of them ran. So this test starts a fresh interpreter: it needs a real Flask
there and is skipped (not failed) when Flask is not installed, which is the case on the plain
test runner. It runs where Flask exists, for example inside the app image.
"""
import json
import subprocess
import sys

import pytest

from conftest import WEB_DIR

PROBE = r"""
import importlib.util, json, sys
import flask  # noqa: F401  (real Flask or exit code 3)
spec = importlib.util.spec_from_file_location("ui_app", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
sys.modules["ui_app"] = mod  # Flask finds the templates folder through the module
spec.loader.exec_module(mod)
client = mod.app.test_client()
out = {}
opened = []
def hook(event, args):
    if event == "open" and args and isinstance(args[0], str):
        opened.append(args[0])
sys.addaudithook(hook)
ok = client.get("/", environ_overrides={"REMOTE_ADDR": "127.0.0.1"})
out["status"] = ok.status_code
out["type"] = ok.headers.get("Content-Type", "")
out["body"] = ok.get_data(as_text=True)
out["opened"] = list(opened)
gate = client.get("/", environ_overrides={"REMOTE_ADDR": "172.30.32.2"})
out["gateway"] = gate.status_code
other = client.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.77"})
out["other"] = other.status_code
trav = client.get("/../app.py", environ_overrides={"REMOTE_ADDR": "127.0.0.1"})
out["traversal"] = trav.status_code
print(json.dumps(out))
"""


@pytest.fixture(scope="module")
def result():
    proc = subprocess.run(
        [sys.executable, "-c", PROBE, str(WEB_DIR / "app.py")],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0 and "No module named 'flask'" in proc.stderr:
        pytest.skip("Flask is not installed here; the route checks run in the app image")
    assert proc.returncode == 0, proc.stderr[-800:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_index_is_served_as_html(result):
    assert result["status"] == 200
    assert result["type"].startswith("text/html")
    assert "<title>Unbound" in result["body"]
    assert 'data-tab="overview"' in result["body"]
    assert "aria-current" in result["body"]


def test_ingress_guard_unchanged(result):
    assert result["gateway"] == 200
    assert result["other"] == 403


def test_no_file_outside_the_template_is_served(result):
    assert result["traversal"] == 404


def test_get_root_reads_only_the_template(result):
    """While GET / is served, the only file opened below the web folder or /data is the template."""
    web = str(WEB_DIR)
    own = [p for p in result["opened"] if p.startswith(web) and not p.endswith(".pyc")]
    assert own == [str(WEB_DIR / "templates" / "index.html")], own
    assert not [p for p in result["opened"] if p.startswith("/data")], result["opened"]
