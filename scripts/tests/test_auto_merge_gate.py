"""Tests for the fast-lane gate of workflow 32 (auto-merge)."""
import json
import os
import re
import subprocess
import sys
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


if __name__ == "__main__":
    unittest.main()
