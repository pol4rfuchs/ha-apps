"""Regression tests for the Unbound two-PR release workflow."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError

from scripts import unbound_release_guard as guard


def config(version):
    return f'---\nversion: "{version}"\n'


OLD = config("1.26.2-ha10-pol4r1")
NEW = config("1.26.3-ha1-pol4r1")
DOCKERFILE = "ARG UNBOUND_VERSION=1.26.3\n"


class ReleaseGuardTests(unittest.TestCase):
    def test_renovate_merge_does_not_publish(self):
        self.assertFalse(guard.should_publish(OLD, OLD))

    def test_auto_bump_merge_publishes(self):
        self.assertTrue(guard.should_publish(OLD, NEW))

    def test_consistent_version_passes(self):
        guard.validate_release(NEW, DOCKERFILE, "1.26.3-ha1-pol4r1")

    def test_renovate_version_mismatch_blocks_manual_publish(self):
        with self.assertRaises(ValueError):
            guard.validate_release(OLD, DOCKERFILE, "1.26.2-ha10-pol4r1")

    def test_tag_override_mismatch_blocks_publish(self):
        with self.assertRaises(ValueError):
            guard.validate_release(NEW, DOCKERFILE, "1.26.3-ha2-pol4r1")

    def test_missing_and_duplicate_versions_fail_closed(self):
        for bad in ("---\n", NEW + NEW, config("latest")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                guard.app_version(bad)

    def test_duplicate_docker_arg_fails_closed(self):
        with self.assertRaises(ValueError):
            guard.validate_release(NEW, DOCKERFILE + DOCKERFILE, "1.26.3-ha1-pol4r1")

    @patch.object(guard, "manifest_exists", side_effect=[True, False])
    def test_new_registry_tag_allowed(self, exists):
        guard.assert_new_version("1.26.3-ha1-pol4r1", "dummy")
        self.assertEqual(exists.call_count, 2)

    @patch.object(guard, "manifest_exists", side_effect=[True, True])
    def test_existing_registry_tag_rejected(self, exists):
        with self.assertRaises(ValueError):
            guard.assert_new_version("1.26.3-ha1-pol4r1", "dummy")

    @patch.object(guard, "manifest_exists", return_value=False)
    def test_inaccessible_package_rejected(self, exists):
        with self.assertRaises(ValueError):
            guard.assert_new_version("1.26.3-ha1-pol4r1", "dummy")

    @patch.object(guard, "urlopen")
    def test_manifest_found(self, request):
        response = MagicMock(status=200)
        request.return_value.__enter__.return_value = response
        self.assertTrue(guard.manifest_exists("latest", "dummy"))

    @patch.object(guard, "urlopen")
    def test_only_explicit_manifest_unknown_allows_publish(self, request):
        for status, body, missing in (
            (404, b'{"errors":[{"code":"MANIFEST_UNKNOWN"}]}', True),
            (404, b'{"errors":[{"code":"NAME_UNKNOWN"}]}', False),
            (404, b"not-json", False),
            (401, b"unauthorized", False),
            (403, b"forbidden", False),
            (429, b"rate-limited", False),
            (503, b"unavailable", False),
        ):
            with self.subTest(status=status, body=body):
                request.side_effect = HTTPError("https://ghcr.io", status, "test", {}, io.BytesIO(body))
                if missing:
                    self.assertFalse(guard.manifest_exists("1.26.3-ha1-pol4r1", "dummy"))
                else:
                    with self.assertRaises(HTTPError):
                        guard.manifest_exists("1.26.3-ha1-pol4r1", "dummy")


class VersionBumpTests(unittest.TestCase):
    def accepted(self, old, new):
        guard.validate_version_bump(config(old), config(new))

    def rejected(self, old, new):
        with self.assertRaises(ValueError):
            guard.validate_version_bump(config(old), config(new))

    def test_leading_zero_upstream_rejected(self):
        for bad in ("01.26.3-ha3-pol4r1", "1.026.3-ha3-pol4r1", "1.26.03-ha3-pol4r1"):
            with self.assertRaises(ValueError):
                guard.parse_version(bad)
            self.rejected("1.26.3-ha3-pol4r1", bad)

    def test_leading_zero_ha_pol4r_rejected(self):
        for bad in ("1.26.3-ha03-pol4r1", "1.26.3-ha3-pol4r01"):
            with self.assertRaises(ValueError):
                guard.parse_version(bad)
            self.rejected("1.26.3-ha3-pol4r1", bad)

    def test_zero_upstream_part_accepted(self):
        self.accepted("1.0.0-ha1-pol4r1", "1.0.0-ha2-pol4r1")

    def test_pol4r_only_raise_rejected(self):
        self.rejected("1.26.3-ha2-pol4r1", "1.26.3-ha2-pol4r2")

    def test_pol4r_reset_without_ha_raise_rejected(self):
        self.rejected("1.26.3-ha2-pol4r2", "1.26.3-ha2-pol4r1")

    def test_ha_raise_with_pol4r_reset_accepted(self):
        self.accepted("1.26.3-ha2-pol4r2", "1.26.3-ha3-pol4r1")

    def test_ha_raise_without_pol4r_reset_rejected(self):
        self.rejected("1.26.3-ha2-pol4r2", "1.26.3-ha3-pol4r2")

    def test_falling_ha_rejected(self):
        self.rejected("1.26.3-ha3-pol4r1", "1.26.3-ha2-pol4r1")

    def test_ha_compared_numerically(self):
        self.accepted("1.26.3-ha9-pol4r1", "1.26.3-ha10-pol4r1")
        self.rejected("1.26.3-ha10-pol4r1", "1.26.3-ha9-pol4r1")

    def test_new_upstream_accepted(self):
        self.accepted("1.26.2-ha10-pol4r1", "1.26.3-ha1-pol4r1")
        self.accepted("1.26.3-ha3-pol4r1", "1.27.0-ha1-pol4r1")

    def test_falling_upstream_rejected(self):
        self.rejected("1.26.3-ha1-pol4r1", "1.26.2-ha10-pol4r1")

    def test_identical_version_accepted(self):
        self.accepted("1.26.3-ha3-pol4r1", "1.26.3-ha3-pol4r1")

    def test_invalid_versions_fail_closed(self):
        for old, new in ((config("latest"), NEW), (OLD, config("latest")), ("---\n", NEW), (OLD, "---\n")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                guard.validate_version_bump(old, new)

    def test_cli_check_bump_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp, "base.yaml")
            head = Path(tmp, "head.yaml")
            base.write_text(config("1.26.3-ha2-pol4r1"), encoding="utf-8")
            head.write_text(config("1.26.3-ha2-pol4r2"), encoding="utf-8")
            self.assertEqual(guard.cli(["--check-bump", str(base), str(head)]), 1)
            head.write_text(config("1.26.3-ha3-pol4r1"), encoding="utf-8")
            self.assertEqual(guard.cli(["--check-bump", str(base), str(head)]), 0)
            self.assertEqual(guard.cli(["--check-bump"]), 2)


if __name__ == "__main__":
    unittest.main()
