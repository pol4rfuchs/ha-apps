"""Tests for the fast-lane gate of workflow 32 (auto-merge)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from scripts import auto_merge_gate as gate

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = ["searxng"]
MANUAL = ["ts6_manager", "ntfy", "navidrome", "nginx_proxy_manager", "teamspeak6"]


def payload(*names, status="modified"):
    return json.dumps([{"filename": name, "status": status} for name in names])


def workflow_apps():
    text = (ROOT / ".github/workflows/32-auto-merge.yml").read_text(encoding="utf-8")
    return re.search(r'^\s*FASTLANE_APPS:\s*"([^"]*)"\s*$', text, re.MULTILINE).group(1).split()


class GateTests(unittest.TestCase):
    def assert_rejected(self, data, reason, allowed=ALLOWED):
        with self.assertRaisesRegex(ValueError, reason):
            gate.fastlane_app(data, allowed)

    def test_listed_app_passes(self):
        self.assertEqual(gate.fastlane_app(payload("searxng/Dockerfile"), ALLOWED), "searxng")

    def test_unlisted_apps_are_rejected(self):
        for app in MANUAL + ["nextcloud", "matrix_synapse", "netbox", "unbound", "unknown", "searx", "searxng2"]:
            with self.subTest(app=app):
                self.assert_rejected(payload(f"{app}/Dockerfile"), "not in FASTLANE_APPS")

    def test_two_files_are_rejected(self):
        self.assert_rejected(payload("searxng/Dockerfile", "searxng/config.yaml"), "exactly one")

    def test_full_page_of_files_is_rejected(self):
        # The compare API returns at most 300 files.
        self.assert_rejected(payload(*["searxng/Dockerfile"] * 300), "exactly one")

    def test_missing_file_list_is_rejected(self):
        self.assert_rejected("null", "not a list")

    def test_other_paths_are_rejected(self):
        for name in ("searxng/config.yaml", "Dockerfile", "searxng/rootfs/Dockerfile", "a/searxng/Dockerfile"):
            with self.subTest(name=name):
                self.assert_rejected(payload(name), "is not <app>/Dockerfile")

    def test_other_status_is_rejected(self):
        for status in ("added", "renamed", "removed"):
            with self.subTest(status=status):
                self.assert_rejected(payload("searxng/Dockerfile", status=status), "expected 'modified'")

    def test_unusable_input_is_rejected(self):
        self.assert_rejected("[]", "exactly one")
        self.assert_rejected("", "not valid JSON")
        self.assert_rejected("{broken", "not valid JSON")
        self.assert_rejected('{"message": "Not Found"}', "not a list")
        self.assert_rejected("[1]", "no filename")

    def test_empty_allow_list_is_rejected(self):
        self.assert_rejected(payload("searxng/Dockerfile"), "is empty", allowed=[])

    def test_command_line_contract(self):
        def run(data):
            return subprocess.run(
                [sys.executable, str(ROOT / "scripts/auto_merge_gate.py")],
                input=data, capture_output=True, text=True, env={**os.environ, "FASTLANE_APPS": "searxng"},
            )

        ok = run(payload("searxng/Dockerfile"))
        self.assertEqual((ok.returncode, ok.stdout), (0, "searxng\n"))
        bad = run(payload("nextcloud/Dockerfile"))
        self.assertEqual((bad.returncode, bad.stdout), (1, ""))
        self.assertIn("nextcloud", bad.stderr)


class WorkflowListTests(unittest.TestCase):
    def test_only_searxng_is_listed(self):
        self.assertEqual(workflow_apps(), ALLOWED)

    def test_listed_apps_are_registered(self):
        addons = json.loads((ROOT / "addons.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(workflow_apps()), set(addons))

    def test_listed_apps_are_not_excluded_in_renovate(self):
        rules = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))["packageRules"]
        excluded = {
            match.group(1)
            for rule in rules
            if rule.get("automerge") is False
            for name in rule.get("matchFileNames", [])
            if (match := re.fullmatch(r"([^/]+)/\*\*", name))
        }
        self.assertIn("nextcloud", excluded)
        self.assertEqual(set(workflow_apps()) & excluded, set())


FAKE_GH = """#!/usr/bin/env bash
# Stand-in for gh: PR 1 to 4 each fail in one call, PR 5 is fine, PR 6 reports no head, PR 7 and 9 cannot read the head
# of main, PR 8 and 10 have another base branch. The baseRefOid of every PR is stale and must not be used.
# "pr view" and the ref call run the real --jq filter of the workflow. Every call is recorded in CALLS.
echo "$*" >>"${CALLS}"
fail() { echo "gh: HTTP 502" >&2; exit 1; }
case "$1 $2" in
  "pr list") for n in 1 2 3 4 5 6 7 8 9 10; do echo "$n auto/searxng-$n false"; done ;;
  "pr view")
    [[ "$3" == 1 ]] && fail
    head="oid$3" name=main
    [[ "$3" == 6 ]] && head=""
    [[ "$3" == 8 ]] && name=other
    [[ "$3" == 10 ]] && name="main|"
    jq -n --arg head "$head" --arg base "stale$3" --arg name "$name" '{mergeable: "MERGEABLE",
      mergeStateStatus: "CLEAN", commits: [{committedDate: "2000-01-01T00:00:00Z"}],
      headRefOid: $head, baseRefOid: $base, baseRefName: $name}' | jq -r "${@: -1}" ;;
  "api repos/{owner}/{repo}/git/ref/heads/main")
    pr="$(grep '^pr view ' "${CALLS}" | tail -n 1 | cut -d ' ' -f 3)"
    [[ "$pr" == 7 ]] && fail
    sha=mainsha
    [[ "$pr" == 9 ]] && sha=""
    jq -n --arg sha "$sha" '{ref: "refs/heads/main", object: (if $sha == "" then {} else {sha: $sha} end)}' \\
      | jq -r "${@: -1}" ;;
  "api "*)
    [[ "$2" == *...oid2 ]] && fail
    echo '[{"filename": "searxng/Dockerfile", "status": "modified"}]' ;;
  "pr checks")
    echo '[{"name": "A", "bucket": "pass"}]'
    [[ "$3" == 3 ]] && fail
    exit 0 ;;
  "pr merge") [[ "$3" == 4 ]] && fail; exit 0 ;;
  *) fail ;;
esac
"""


def merge_script():
    text = (ROOT / ".github/workflows/32-auto-merge.yml").read_text(encoding="utf-8")
    return textwrap.dedent(text.split("        run: |\n", 1)[1])


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "needs bash and jq")
class WorkflowLoopTests(unittest.TestCase):
    def test_api_errors_skip_only_their_pr(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp, "gh")
            fake.write_text(FAKE_GH, encoding="utf-8")
            fake.chmod(0o755)
            calls = Path(tmp, "calls")
            env = {
                **os.environ, "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}", "CALLS": str(calls),
                "REQUIRED_CHECKS": "A", "FASTLANE_APPS": "searxng", "MIN_AGE_MINUTES": "45",
                "FASTLANE_MIN_AGE_HOURS": "24", "RELEASE_MIN_AGE_HOURS": "12",
            }
            run = subprocess.run(
                ["bash", "-c", merge_script()], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
            )
            log = calls.read_text(encoding="utf-8")
        merges = [line for line in log.splitlines() if line.startswith("pr merge")]
        self.assertEqual(
            merges, [f"pr merge {n} --squash --match-head-commit oid{n}" for n in (4, 5)], run.stdout + run.stderr,
        )
        self.assertIn("api repos/{owner}/{repo}/compare/mainsha...oid5 --jq .files", log)
        self.assertNotIn("compare/main...", log)
        self.assertNotIn("compare/stale", log)
        for number, reason in ((6, "#6: head commit unknown"),
                               (7, "#7 (auto/searxng-7): reading the head of main failed"),
                               (8, "#8: base branch is not main"),
                               (9, "#9 (auto/searxng-9): reading the head of main failed"),
                               (10, "#10: base branch is not main")):
            self.assertIn(reason, run.stdout)
            self.assertNotIn(f"pr checks {number} ", log)
        self.assertIn("#1 (auto/searxng-1): reading the pull request failed", run.stdout)
        self.assertIn("#2 (auto/searxng-2): reading the changed files failed", run.stdout)
        self.assertIn("#3: checks not reported yet or not readable", run.stdout)
        self.assertIn("::warning::#4", run.stdout)
        self.assertEqual(run.returncode, 1, "a failed merge must fail the step")


if __name__ == "__main__":
    unittest.main()
