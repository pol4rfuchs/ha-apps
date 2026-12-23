"""Tests for scripts/upstream_candidate.py, without network access."""
import contextlib
import io
import json
import tempfile
import unittest
import urllib.request
import urllib.response
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from scripts import upstream_candidate as uc

TOKEN = "test-token"
OLD_SHA = "a" * 40
NEW_SHA = "b" * 40


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Api:
    """Injected opener: answers by URL substring and checks where the token goes."""

    def __init__(self, test, answers):
        self.test = test
        self.answers = answers
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        headers = {key.lower() for key in (*request.headers, *request.unredirected_hdrs)}
        if urlsplit(request.full_url).netloc == "api.github.com":
            # Never as a normal header: urllib would forward it on a redirect.
            self.test.assertNotIn("authorization", {key.lower() for key in request.headers})
            self.test.assertIn("authorization", headers)
        else:
            self.test.assertNotIn("authorization", headers)
        for part, answer in self.answers.items():
            if part in request.full_url:
                if isinstance(answer, Exception):
                    raise answer
                return Response(json.dumps(answer).encode())
        raise AssertionError(f"unexpected request: {request.full_url}")


def release(tag, **flags):
    return {"tag_name": tag, **flags}


def hub(*tags, next_url=None):
    """Docker Hub page; a tag is a name or (name, last_updated)."""
    results = [tag if isinstance(tag, tuple) else (tag, "2026-01-01T00:00:00Z") for tag in tags]
    return {"next": next_url, "results": [{"name": name, "last_updated": stamp} for name, stamp in results]}


def http_error(code):
    return HTTPError("https://api.github.com/x", code, "error", {}, None)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "github_output"
        (self.root / "app").mkdir()
        self.dockerfile = self.root / "app" / "Dockerfile"

    def resolve(self, mode, dockerfile, answers=None, ls_remote="", dry_run=False, **extra):
        self.dockerfile.write_bytes(dockerfile.encode())
        self.output.write_text("")
        env = {
            "ADDON": "app", "MODE": mode, "ARG_NAME": "APP_VERSION", "TAG_PREFIX": "app",
            "UPSTREAM_REPO": "owner/app", "UPSTREAM_BRANCH": "main", "CODEBERG_REPO": "owner/app",
            "DOCKERHUB_REPO": "owner/app", "IMAGE_PREFIX": "owner/app", "MANUAL_ADDON": "all",
            "GITHUB_OUTPUT": str(self.output), **extra,
        }
        self.api = Api(self, answers or {})
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            outputs = uc.run(env, uc.Client(TOKEN, self.api), lambda repo, branch: ls_remote, self.root, dry_run)
        self.log = log.getvalue()
        return outputs

    def text(self):
        return self.dockerfile.read_bytes().decode()


MODES = {
    # mode: (Dockerfile template, current, lower, higher, answers(candidate))
    "github_latest_release_arg": (
        "ARG APP_VERSION={}\nFROM x:${{APP_VERSION}}\n", "2.0.0", "1.9.0", "2.1.0",
        lambda value: {"/repos/owner/app/releases": [release("v" + value)]}),
    "codeberg_latest_release_arg": (
        "ARG APP_VERSION={}\nFROM x:${{APP_VERSION}}\n", "17.0.4", "15.0.14", "17.0.5",
        lambda value: {"/api/v1/repos/owner/app/releases": [release("v" + value)]}),
    "dockerhub_from_tag": (
        "ARG BUILD_VERSION\nFROM owner/app:{}\nRUN true\n", "2.17.1", "2.17.0", "2.18.0",
        lambda value: {"/tags": hub("latest", "2", value)}),
    "dockerhub_arg_tag": (
        "ARG APP_VERSION={}\nFROM owner/app:${{APP_VERSION}}\nARG APP_VERSION\n", "1.2.3", "1.2.2", "1.3.0",
        lambda value: {"/tags": hub("latest", value)}),
}


class GuardTests(Base):
    def test_lower_keeps_the_dockerfile_bytes(self):
        for mode, (template, current, lower, _, answers) in MODES.items():
            with self.subTest(mode=mode):
                before = template.format(current)
                self.resolve(mode, before, answers(lower))
                self.assertEqual(self.text(), before)
                self.assertIn("::notice::", self.log)
                self.assertIn(f"current {current}", self.log)

    def test_higher_changes_exactly_one_line(self):
        for mode, (template, current, _, higher, answers) in MODES.items():
            with self.subTest(mode=mode):
                outputs = self.resolve(mode, template.format(current), answers(higher))
                self.assertEqual(self.text(), template.format(higher))
                self.assertEqual(outputs["value"], higher)

    def test_equal_is_no_change_and_no_warning(self):
        for mode, (template, current, _, _, answers) in MODES.items():
            with self.subTest(mode=mode):
                before = template.format(current)
                self.resolve(mode, before, answers(current))
                self.assertEqual(self.text(), before)
                self.assertNotIn("::", self.log)

    def test_git_ref(self):
        before = f"ARG APP_VERSION={OLD_SHA}\nFROM x\nARG APP_VERSION\n"
        cases = [({"status": "ahead"}, True), ({"status": "identical"}, False), ({"status": "behind"}, False),
                 ({"status": "diverged"}, False), (http_error(404), False)]
        for answer, writes in cases:
            with self.subTest(answer=str(answer)):
                self.resolve("github_branch_ref", before, {f"/compare/{OLD_SHA}...{NEW_SHA}": answer}, ls_remote=NEW_SHA)
                self.assertEqual(self.text(), before.replace(OLD_SHA, NEW_SHA) if writes else before)
        self.resolve("github_branch_ref", before, ls_remote=OLD_SHA)
        self.assertEqual(self.api.requests, [])
        self.assertEqual(self.text(), before)

    def test_git_ref_api_error_is_fatal(self):
        with self.assertRaises(HTTPError):
            self.resolve("github_branch_ref", f"ARG APP_VERSION={OLD_SHA}\n", {"/compare/": http_error(500)},
                         ls_remote=NEW_SHA)


class SelectionTests(Base):
    def test_forgejo_patch_release_published_last(self):
        before = "ARG APP_VERSION=17.0.4\n"
        answers = {"/releases": [release("v15.0.14"), release("v17.0.4"), release("v16.0.5")]}
        outputs = self.resolve("codeberg_latest_release_arg", before, answers)
        self.assertEqual(outputs["value"], "17.0.4")
        self.assertEqual(self.text(), before)
        self.assertIn("limit=50&type=releases", self.api.requests[0].full_url)

    def test_github_backport_drafts_and_prereleases(self):
        answers = {"/releases?per_page=100": [
            release("v1.9.9"), release("v3.0.0", draft=True), release("v2.1.0-beta.6", prerelease=True),
            release("v2.0.1-rc1"), release("v.2.11.0"), release("v2.0.0"),
        ]}
        outputs = self.resolve("github_latest_release_arg", "ARG APP_VERSION=1.0.0\n", answers)
        self.assertEqual(outputs["value"], "2.0.0")
        self.assertEqual(outputs["changelog_url"], "https://github.com/owner/app/releases/tag/v2.0.0")

    def test_no_stable_release_and_network_error_are_fatal(self):
        with self.assertRaises(uc.CandidateError):
            self.resolve("github_latest_release_arg", "ARG APP_VERSION=1.0.0\n",
                         {"/releases": [release("nightly")]})
        with self.assertRaises(URLError):
            self.resolve("github_latest_release_arg", "ARG APP_VERSION=1.0.0\n", {"/releases": URLError("down")})

    def test_teamspeak_betas(self):
        cases = [
            ("6.0.0-beta15.1", "6.0.0-beta16", uc.HIGHER), ("6.0.0-beta15.1", "6.0.0", uc.HIGHER),
            ("6.0.0-beta15", "6.0.0-beta15.1", uc.HIGHER), ("6.0.0-beta15.1", "6.0.0-beta15", uc.LOWER),
            ("6.0.0", "6.0.0-beta16", uc.LOWER), ("6.0.0", "6.1.0-beta1", uc.INCOMPARABLE),
        ]
        for current, candidate, verdict in cases:
            with self.subTest(current=current, candidate=candidate):
                self.assertEqual(uc.compare_versions(current, candidate), verdict)

    def test_teamspeak_final_beats_beta_and_both_arg_lines_change(self):
        before = "ARG APP_VERSION=6.0.0-beta15.1\nFROM owner/app:${APP_VERSION}\nARG APP_VERSION=6.0.0-beta15.1\n"
        outputs = self.resolve("dockerhub_arg_tag", before,
                               {"/tags": hub("6.0.0-beta16", "6.0.0", "6.0.0-beta15.1")})
        self.assertEqual(outputs["value"], "6.0.0")
        self.assertEqual(self.text(), before.replace("6.0.0-beta15.1", "6.0.0"))

    def test_stable_never_moves_to_a_beta(self):
        before = "ARG APP_VERSION=6.0.0\n"
        outputs = self.resolve("dockerhub_arg_tag", before, {"/tags": hub("6.1.0-beta1", "6.0.0")})
        self.assertEqual(outputs["value"], "6.0.0")
        self.assertEqual(self.text(), before)

    def test_searxng_older_date_is_blocked(self):
        before = "ARG APP_VERSION=2026.12.20-7338ddb46\n"
        self.resolve("dockerhub_arg_tag", before, {"/tags": hub("2026.12.19-999999999")})
        self.assertEqual(self.text(), before)

    def test_searxng_same_date_takes_the_later_push_not_the_bigger_digits(self):
        current = "2026.12.23-999999999"
        tags = hub((current, "2026-12-23T08:00:00.18058Z"), ("2026.12.23-aaaaaaaa1", "2026-12-23T08:00:00.180585Z"))
        outputs = self.resolve("dockerhub_arg_tag", f"ARG APP_VERSION={current}\n", {"/tags": tags})
        self.assertEqual(outputs["value"], "2026.12.23-aaaaaaaa1")
        self.assertEqual(self.text(), "ARG APP_VERSION=2026.12.23-aaaaaaaa1\n")
        self.assertEqual(outputs["branch"], "auto/app-2026.12.23-a")

    def test_searxng_same_date_without_the_current_tag_is_not_proven_newer(self):
        before = "ARG APP_VERSION=2026.12.23-999999999\n"
        self.resolve("dockerhub_arg_tag", before, {"/tags": hub("2026.12.23-aaaaaaaa1")})
        self.assertEqual(self.text(), before)
        self.assertIn("::warning::", self.log)

    def test_searxng_same_date_without_a_push_time_is_skipped_with_a_warning(self):
        current, other = "2026.12.23-999999999", "2026.12.23-aaaaaaaa1"
        stamp = "2026-12-23T08:00:00Z"
        before = f"ARG APP_VERSION={current}\n"
        for bad in ("", None, "yesterday", 1700000000):
            for stamps in ((bad, stamp), (stamp, bad), (bad, bad)):
                for order in (1, -1):
                    with self.subTest(stamps=stamps, order=order):
                        tags = hub(*[(current, stamps[0]), (other, stamps[1])][::order])
                        outputs = self.resolve("dockerhub_arg_tag", before, {"/tags": tags})
                        self.assertEqual(self.text(), before)
                        self.assertEqual(outputs["value"], other)
                        self.assertIn("::warning::", self.log)

    def test_searxng_date_without_a_time_is_not_a_push_time(self):
        # Read as midnight, a bare date would "prove" that the other tag was pushed later.
        current, other = "2026.12.23-999999999", "2026.12.23-aaaaaaaa1"
        stamp = "2026-12-23T01:00:00Z"
        before = f"ARG APP_VERSION={current}\n"
        for bare in ("2026-12-23", "20261223", "2026-W52-3", "2026-12-23+01:00"):
            for own, theirs in ((bare, stamp), (stamp, bare.replace("23", "24"))):
                with self.subTest(own=own, theirs=theirs):
                    self.assertIsNone(uc.pushed_at(bare))
                    self.resolve("dockerhub_arg_tag", before, {"/tags": hub((current, own), (other, theirs))})
                    self.assertEqual(self.text(), before)
                    self.assertIn("::warning::", self.log)

    def test_searxng_proven_later_push_wins_over_an_unstamped_peer(self):
        current = "2026.12.23-999999999"
        tags = hub((current, "2026-12-23T08:00:00Z"), ("2026.12.23-aaaaaaaa1", ""),
                   ("2026.12.23-bbbbbbbb1", "2026-12-23T09:00:00Z"))
        outputs = self.resolve("dockerhub_arg_tag", f"ARG APP_VERSION={current}\n", {"/tags": tags})
        self.assertEqual(outputs["value"], "2026.12.23-bbbbbbbb1")
        self.assertEqual(self.text(), "ARG APP_VERSION=2026.12.23-bbbbbbbb1\n")

    def test_searxng_stamps_with_and_without_zone_compare_as_utc(self):
        current, other = "2026.12.23-999999999", "2026.12.23-aaaaaaaa1"
        cases = [("2026-12-23T08:00:00", "2026-12-23T09:00:00Z", True),
                 ("2026-12-23T08:00:00Z", "2026-12-23T09:00:00", True),
                 ("2026-12-23T09:00:00", "2026-12-23T08:00:00+00:00", False),
                 ("2026-12-23T09:00:00+02:00", "2026-12-23T08:00:00", True)]
        for own, theirs, writes in cases:
            with self.subTest(own=own, theirs=theirs):
                before = f"ARG APP_VERSION={current}\n"
                self.resolve("dockerhub_arg_tag", before, {"/tags": hub((current, own), (other, theirs))})
                self.assertEqual(self.text(), before.replace(current, other) if writes else before)

    def test_searxng_newer_date_needs_no_push_time(self):
        tags = hub(("2026.12.20-7338ddb46", ""), ("2026.12.23-83df62b08", ""))
        self.resolve("dockerhub_arg_tag", "ARG APP_VERSION=2026.12.20-7338ddb46\n", {"/tags": tags})
        self.assertEqual(self.text(), "ARG APP_VERSION=2026.12.23-83df62b08\n")

    def test_nextcloud_variant(self):
        for candidate, verdict in (("35.0.5-apache", uc.HIGHER), ("35.0.3-apache", uc.LOWER),
                                   ("36.0.0-fpm", uc.INCOMPARABLE), ("35.0.5", uc.INCOMPARABLE)):
            with self.subTest(candidate=candidate):
                self.assertEqual(uc.compare_versions("35.0.4-apache", candidate), verdict)
        tags = hub("36.0.0-fpm", "35.0.6", "36.0.0-apache", "35.0.5-apache", "35.0.4-apache")
        outputs = self.resolve("dockerhub_arg_tag", "ARG APP_VERSION=35.0.4-apache\n", {"/tags": tags},
                               TAG_FILTER=r"^35\.\d+\.\d+-apache$", TAG_PREFIX="nextcloud")
        self.assertEqual(outputs["value"], "35.0.5-apache")
        self.assertEqual(outputs["short"], "35.0.5-apach")
        self.assertEqual(outputs["branch"], "auto/nextcloud-35.0.5-apach")

    def test_dockerhub_follows_next_on_the_same_host_only(self):
        same = "https://registry.hub.docker.com/v2/repositories/owner/app/tags?page=2&page_size=100"
        answers = {"page=2": hub("1.1.0", next_url="https://elsewhere.example/tags"), "page_size=100": hub("1.0.0", next_url=same)}
        outputs = self.resolve("dockerhub_arg_tag", "ARG APP_VERSION=1.0.0\n", answers)
        self.assertEqual(outputs["value"], "1.1.0")
        self.assertEqual(len(self.api.requests), 2)

    def test_dockerhub_stops_after_five_pages(self):
        url = "https://registry.hub.docker.com/v2/repositories/owner/app/tags?page=9"
        self.resolve("dockerhub_arg_tag", "ARG APP_VERSION=1.0.0\n",
                     {"/tags": hub("1.0.0", next_url=url)})
        self.assertEqual(len(self.api.requests), 5)


class OverrideTests(Base):
    BEFORE = "ARG APP_VERSION=17.0.4\n"

    def test_lower_override_for_the_selected_app_is_written_with_a_warning(self):
        self.resolve("codeberg_latest_release_arg", self.BEFORE, TARGET_VERSION="15.0.14", MANUAL_ADDON="app")
        self.assertEqual(self.text(), "ARG APP_VERSION=15.0.14\n")
        self.assertIn("::warning::", self.log)

    def test_lower_override_for_all_apps_is_blocked(self):
        self.resolve("codeberg_latest_release_arg", self.BEFORE, TARGET_VERSION="15.0.14")
        self.assertEqual(self.text(), self.BEFORE)

    def test_ref_override(self):
        before = f"ARG APP_VERSION={OLD_SHA}\n"
        answers = {"/compare/": {"status": "behind"}}
        self.resolve("github_branch_ref", before, answers, TARGET_REF=NEW_SHA)
        self.assertEqual(self.text(), before)
        self.resolve("github_branch_ref", before, answers, TARGET_REF=NEW_SHA, MANUAL_ADDON="app")
        self.assertEqual(self.text(), f"ARG APP_VERSION={NEW_SHA}\n")
        self.assertIn("::warning::", self.log)

    def test_invalid_values_are_fatal_and_write_nothing(self):
        for bad in ("1.0 0", "1.0.0\nvalue=x", "1.0.0\n", "1\\g<0>", "../1.0.0", "1/0", "-1.0"):
            for mode, key in (("codeberg_latest_release_arg", "TARGET_VERSION"),
                              ("dockerhub_arg_tag", "TARGET_VERSION"), ("github_branch_ref", "TARGET_REF")):
                with self.subTest(bad=bad, mode=mode):
                    with self.assertRaises(uc.CandidateError):
                        self.resolve(mode, self.BEFORE, MANUAL_ADDON="app", **{key: bad})
                    self.assertEqual(self.text(), self.BEFORE)
                    self.assertEqual(self.output.read_text(), "")


class FakeTransport(urllib.request.HTTPSHandler, urllib.request.HTTPHandler):
    """Real urllib opener without a network: the first URL answers with a redirect."""

    def __init__(self, start, location):
        super().__init__()
        self.start = start
        self.location = location
        self.seen = []

    def _answer(self, request):
        self.seen.append(request)
        headers = Message()
        code, body = 200, b'{"ok": true}'
        if request.full_url == self.start:
            code, body = 302, b""
            headers["Location"] = self.location
        response = urllib.response.addinfourl(io.BytesIO(body), headers, request.full_url, code)
        response.msg = "test"
        return response

    https_open = http_open = _answer


class RedirectTests(unittest.TestCase):
    API = "https://api.github.com/repos/owner/app/releases"
    HUB = "https://registry.hub.docker.com/v2/repositories/owner/app/tags"

    def get(self, start, location):
        transport = FakeTransport(start, location)
        client = uc.Client(TOKEN, uc.build_opener(transport))
        return transport, lambda: client.get_json(start)

    def test_redirect_to_another_host_or_scheme_is_never_requested(self):
        for start in (self.API, self.HUB):
            for location in ("https://elsewhere.example/x", "http://" + start.removeprefix("https://"),
                             "//elsewhere.example/x", "ftp://elsewhere.example/x"):
                with self.subTest(start=start, location=location):
                    transport, get = self.get(start, location)
                    with self.assertRaises((uc.CandidateError, HTTPError)):
                        get()
                    self.assertEqual([request.full_url for request in transport.seen], [start])

    def test_redirect_on_the_same_host_is_followed_without_the_token(self):
        transport, get = self.get(self.API, "/repositories/1/releases")
        self.assertEqual(get(), {"ok": True})
        self.assertEqual([request.full_url for request in transport.seen],
                         [self.API, "https://api.github.com/repositories/1/releases"])
        self.assertIsNone(transport.seen[1].get_header("Authorization"))

    def test_default_opener_checks_redirects(self):
        handlers = uc.Client().opener.__self__.handlers
        self.assertTrue(any(isinstance(handler, uc.SameHostRedirect) for handler in handlers))


class WorkflowTextTests(unittest.TestCase):
    def test_input_descriptions_match_the_selection_rules(self):
        for name in ("07-update-upstream-candidate.yml", "23-fast-image-watch.yml"):
            with self.subTest(workflow=name):
                text = Path(__file__).parents[2].joinpath(".github", "workflows", name).read_text(encoding="utf-8")
                inputs = text.split("\npermissions:")[0].split("workflow_dispatch:")[1]
                self.assertIn("highest stable version", inputs)
                self.assertEqual(inputs.count("Downgrade only for a single selected app."), 2)
                self.assertNotIn("Add-on", inputs)


class OutputTests(Base):
    def test_outputs_and_searxng_branch_name(self):
        tags = hub("2026.12.23-83df62b08", "2026.12.20-7338ddb46")
        self.resolve("dockerhub_arg_tag", "ARG APP_VERSION=2026.12.20-7338ddb46\n", {"/tags": tags},
                     TAG_PREFIX="searxng", CHANGELOG_REPO="searxng/searxng")
        self.assertEqual(self.output.read_text(), (
            "value=2026.12.23-83df62b08\nshort=2026.12.23-8\nbranch=auto/searxng-2026.12.23-8\n"
            "changelog_url=https://github.com/searxng/searxng/releases\n"))

    def test_dry_run_writes_nothing(self):
        before = "ARG APP_VERSION=1.0.0\n"
        self.resolve("github_latest_release_arg", before, {"/releases": [release("v2.0.0")]}, dry_run=True)
        self.assertEqual(self.text(), before)
        self.assertEqual(self.output.read_text(), "")
        self.assertIn("would update", self.log)

    def test_missing_or_conflicting_current_value_is_fatal(self):
        for dockerfile in ("FROM x\n", "ARG APP_VERSION=1.0.0\nARG APP_VERSION=2.0.0\n"):
            with self.subTest(dockerfile=dockerfile), self.assertRaises(uc.CandidateError):
                self.resolve("github_latest_release_arg", dockerfile)

    def test_main_reports_errors_with_exit_1(self):
        with patch.dict("os.environ", {"ADDON": "app", "MODE": "nope"}, clear=True), \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(uc.main([]), 1)
        self.assertIn("unsupported mode", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
