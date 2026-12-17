"""Regression tests for the Unbound two-PR release workflow."""
import io
import unittest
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


if __name__ == "__main__":
    unittest.main()
