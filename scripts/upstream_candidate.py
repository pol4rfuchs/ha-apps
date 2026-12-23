#!/usr/bin/env python3
"""Pick an upstream candidate and patch <ADDON>/Dockerfile, never with an older value.

Used by workflows 07 and 23. The guard sits in the only place that writes: when the candidate is not
provably newer than the value in the Dockerfile, the file stays untouched, so the workflow ends with
"No update required". An explicit target_version/target_ref skips the guard only when exactly this
app was selected (MANUAL_ADDON == ADDON).

Input is read from the environment (ADDON, MODE, UPSTREAM_REPO, UPSTREAM_BRANCH, DOCKERHUB_REPO,
CODEBERG_REPO, CHANGELOG_REPO, TAG_PREFIX, TAG_FILTER, ARG_NAME, IMAGE_PREFIX, TARGET_VERSION,
TARGET_REF, MANUAL_ADDON, GH_TOKEN, GITHUB_OUTPUT). Run it from the repository root.

Usage:
    python3 scripts/upstream_candidate.py            # patch the Dockerfile, write the step outputs
    python3 scripts/upstream_candidate.py --dry-run  # resolve and report only, write nothing
"""
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.parse import urlsplit

GITHUB_API = "https://api.github.com"
DOCKERHUB_HOST = "registry.hub.docker.com"
CODEBERG_API = "https://codeberg.org/api/v1"  # forge-check:allow
CODEBERG_WEB = "https://codeberg.org"  # forge-check:allow
DOCKERHUB_MAX_PAGES = 5

# Everything that ends up in the Dockerfile, GITHUB_OUTPUT, a branch name or a URL.
SAFE_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
RELEASE_TAG = re.compile(r"v?[0-9]+(\.[0-9]+){1,3}")
NUMERIC_TAG = re.compile(r"v?([0-9]+(?:\.[0-9]+){1,3})(?:-([0-9A-Za-z.]+))?")
DATED_TAG = re.compile(r"([0-9]{4})\.([0-9]{1,2})\.([0-9]{1,2})-[0-9a-f]{7,40}")
BETA_SUFFIX = re.compile(r"beta([0-9]+(?:\.[0-9]+)*)")
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
TIMED_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}")

DOCKERHUB_MODES = ("dockerhub_from_tag", "dockerhub_arg_tag")
RELEASE_MODES = ("github_latest_release_arg", "codeberg_latest_release_arg")
MODES = ("github_branch_ref", *DOCKERHUB_MODES, *RELEASE_MODES)

# Verdicts of a comparison "candidate against current".
HIGHER, EQUAL, LOWER, SAME_DATE, INCOMPARABLE = "higher", "equal", "lower", "same date", "not comparable"


class CandidateError(Exception):
    """Anything that must turn the job red."""


class Version(NamedTuple):
    dated: bool
    release: tuple  # four numbers, or (year, month, day) for dated tags
    variant: str  # "apache"; empty for plain versions and betas
    beta: tuple  # empty for a final version
    parts: int  # number of written components, tie-break between "2.18" and "2.18.0"

    def order(self):
        return (self.release, 0 if self.beta else 1, self.beta)


def parse_version(tag):
    """Return the Version of a tag, or None when the format is unknown."""
    match = DATED_TAG.fullmatch(tag)
    if match:
        return Version(True, tuple(int(part) for part in match.groups()), "", (), 3)
    match = NUMERIC_TAG.fullmatch(tag)
    if not match:
        return None
    numbers = [int(part) for part in match.group(1).split(".")]
    release = tuple(numbers + [0] * (4 - len(numbers)))
    suffix = match.group(2) or ""
    beta = BETA_SUFFIX.fullmatch(suffix)
    if beta:
        return Version(False, release, "", tuple(int(part) for part in beta.group(1).split(".")), len(numbers))
    return Version(False, release, suffix, (), len(numbers))


def compare_versions(current, candidate):
    if current == candidate:
        return EQUAL
    old, new = parse_version(current), parse_version(candidate)
    if old is None or new is None or old.dated != new.dated or old.variant != new.variant:
        return INCOMPARABLE
    if old.dated:
        if new.release == old.release:
            return SAME_DATE  # the commit hash has no order
        return HIGHER if new.release > old.release else LOWER
    # Never from a final version to a pre-release, not even to the one of a later version.
    if new.beta and not old.beta and new.release > old.release:
        return INCOMPARABLE
    if new.order() == old.order():
        return EQUAL
    return HIGHER if new.order() > old.order() else LOWER


def checked(value, what):
    if not isinstance(value, str) or not SAFE_VALUE.fullmatch(value):
        raise CandidateError(f"invalid {what}: {value!r}")
    return value


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Check every redirect before it is requested: HTTPS only and never to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc != urlsplit(req.full_url).netloc:
            raise CandidateError(f"refusing redirect from {req.full_url!r} to {newurl!r}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_opener(*handlers):
    return urllib.request.build_opener(SameHostRedirect, *handlers).open


class Client:
    """Read-only JSON GETs. The token is only ever sent to api.github.com."""

    def __init__(self, token="", opener=None):
        self.token = token
        self.opener = opener or build_opener()

    def get_json(self, url):
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise CandidateError(f"refusing non-HTTPS URL: {url!r}")
        request = urllib.request.Request(url, headers={"User-Agent": "upstream-candidate", "Accept": "application/json"})
        if self.token and parts.netloc == urlsplit(GITHUB_API).netloc:
            # Unredirected: urllib must not carry the token along to a redirect target.
            request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        with self.opener(request, timeout=30) as response:
            return json.load(response)


def git_ls_remote(repo, branch):
    result = subprocess.run(
        ["git", "ls-remote", f"https://github.com/{repo}.git", f"refs/heads/{branch}"],
        check=True, capture_output=True, text=True, timeout=60,
    )
    fields = result.stdout.split()
    return fields[0] if fields else ""


def read_current(text, mode, arg_name, image_prefix, dockerfile):
    """The value the Dockerfile builds with: the FROM tag or the ARG default."""
    if mode == "dockerhub_from_tag":
        label = f"FROM {image_prefix}:..."
        pattern = rf"(?m)^FROM\s+{re.escape(image_prefix)}:(\S+)"
    else:
        label = f"ARG {arg_name}=..."
        pattern = rf"(?m)^ARG[ \t]+{re.escape(arg_name)}[ \t]*=[ \t]*(\S+)"
    found = sorted(set(re.findall(pattern, text)))
    if not found:
        raise CandidateError(f"{label} not found in {dockerfile}")
    if len(found) > 1:
        raise CandidateError(f"{label} has different values in {dockerfile}: {found}")
    return found[0]


def patch_dockerfile(text, mode, arg_name, image_prefix, value):
    # Function replacements: the value is never read as a replacement template.
    def keep_prefix(match):
        return match.group(1) + value

    if mode == "dockerhub_from_tag":
        text = re.sub(rf"(?m)^(FROM\s+{re.escape(image_prefix)}:)\S+", keep_prefix, text)
        # ARG *VERSION=<image name>... lines that literally repeat this image's own name.
        name = re.escape(image_prefix.split("/")[-1])
        return re.sub(rf"(?m)^(ARG\s+\w*VERSION\s*=\s*){name}[^\n]*$", keep_prefix, text)
    return re.sub(rf"(?m)^(ARG[ \t]+{re.escape(arg_name)}[ \t]*=[ \t]*)\S+", keep_prefix, text)


def latest_release(client, url):
    """Highest stable release of one page of a GitHub or Codeberg release list, as raw tag."""
    releases = client.get_json(url)
    if not isinstance(releases, list):
        raise CandidateError("release list has an unexpected format")
    tags = [
        item["tag_name"] for item in releases
        if not item.get("draft") and not item.get("prerelease") and RELEASE_TAG.fullmatch(item.get("tag_name") or "")
    ]
    if not tags:
        raise CandidateError("no stable release found")
    return max(tags, key=lambda tag: (parse_version(tag).release, parse_version(tag).parts))


def dockerhub_tags(client, repo):
    """(name, last_updated) of up to DOCKERHUB_MAX_PAGES pages."""
    url = f"https://{DOCKERHUB_HOST}/v2/repositories/{repo}/tags?page_size=100"
    tags = []
    for _ in range(DOCKERHUB_MAX_PAGES):
        data = client.get_json(url)
        tags += [(item.get("name") or "", item.get("last_updated") or "") for item in data.get("results", [])]
        url = data.get("next")
        if not url or urlsplit(url).scheme != "https" or urlsplit(url).netloc != DOCKERHUB_HOST:
            break
    return tags


def pushed_at(stamp):
    """Push time as an aware datetime, or None when it is missing, unreadable or a date without a time."""
    try:
        # fromisoformat() alone would read a bare date as midnight and claim an order nobody knows.
        if not TIMED_STAMP.match(stamp):
            return None
        pushed = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    # A stamp without zone is taken as UTC, so that it can be compared with the others.
    return pushed if pushed.tzinfo else pushed.replace(tzinfo=timezone.utc)


def select_dated(matches, current):
    """(tag, proven) of the newest date. proven: the tag was demonstrably pushed after the current one.

    matches are (release, name, stamp). Tags of one date have no order but their push time. When the
    current tag has that date and a missing push time leaves the order open, another tag is returned
    unproven, so that the caller skips it with a warning.
    """
    newest = max(release for release, _, _ in matches)
    peers = {name: pushed_at(stamp) for release, name, stamp in matches if release == newest}
    oldest = datetime.min.replace(tzinfo=timezone.utc)

    def latest(names):
        return max(names, key=lambda name: (peers[name] or oldest, name))

    if current not in peers:
        return latest(peers), False
    own = peers.pop(current)
    later = [name for name, pushed in peers.items() if own and pushed and pushed > own]
    if later:
        return latest(later), True
    unknown = [name for name, pushed in peers.items() if not own or not pushed]
    return (latest(unknown) if unknown else current), False


def select_dockerhub(tags, current, tag_filter):
    """(tag, proven): highest tag of the same family as the current one, which takes part in the selection.

    proven only matters for a dated tag of the current date, see select_dated.
    """
    family = parse_version(current)
    matches = []
    for name, stamp in tags:
        version = parse_version(name)
        if version is None or name.startswith("v") or (tag_filter and not re.fullmatch(tag_filter, name)):
            continue
        if version.dated != family.dated or version.variant != family.variant:
            continue
        if version.beta and not family.beta:
            continue
        if version.dated:
            matches.append((version.release, name, stamp))
        else:
            matches.append(((*version.order(), version.parts), name))
    if not matches:
        raise CandidateError(f"no Docker Hub tag of the same family as {current!r} found")
    if family.dated:
        return select_dated(matches, current)
    return max(matches, key=lambda match: match[0])[1], False


def compare_refs(client, repo, current, candidate):
    """Order two commits by ancestry."""
    if current == candidate:
        return EQUAL
    if not COMMIT_SHA.fullmatch(current) or not COMMIT_SHA.fullmatch(candidate):
        return INCOMPARABLE
    try:
        data = client.get_json(f"{GITHUB_API}/repos/{repo}/compare/{current}...{candidate}?per_page=1")
    except HTTPError as error:
        if error.code == 404:
            return INCOMPARABLE
        raise
    status = data.get("status")
    return {"ahead": HIGHER, "identical": EQUAL, "behind": LOWER}.get(status, INCOMPARABLE)


def run(env, client, ls_remote=git_ls_remote, root=Path("."), dry_run=False):
    addon = env["ADDON"]
    mode = env["MODE"]
    if mode not in MODES:
        raise CandidateError(f"unsupported mode {mode}")
    arg_name = env.get("ARG_NAME", "")
    image_prefix = env.get("IMAGE_PREFIX", "")
    repo = env.get("UPSTREAM_REPO", "")
    dockerfile = Path(root, addon, "Dockerfile")
    if not dockerfile.is_file():
        raise CandidateError(f"missing {dockerfile}")
    # Bytes, so that line endings stay as they are.
    text = dockerfile.read_bytes().decode("utf-8")
    current = read_current(text, mode, arg_name, image_prefix, dockerfile)

    is_ref = mode == "github_branch_ref"
    override = env.get("TARGET_REF" if is_ref else "TARGET_VERSION", "")
    forced = bool(override) and env.get("MANUAL_ADDON", "all") == addon
    pushed_later = False
    changelog_url = ""

    if is_ref:
        value = checked(override or ls_remote(repo, env.get("UPSTREAM_BRANCH", "")), "upstream ref")
        changelog_url = f"https://github.com/{repo}/commit/{value}"
    elif mode in RELEASE_MODES:
        source = env.get("CODEBERG_REPO", "") if mode == "codeberg_latest_release_arg" else repo
        if override:
            value = raw_tag = checked(override, "target_version")
        elif mode == "codeberg_latest_release_arg":
            raw_tag = latest_release(client, f"{CODEBERG_API}/repos/{source}/releases?limit=50&type=releases")
            value = raw_tag.removeprefix("v")
        else:
            raw_tag = latest_release(client, f"{GITHUB_API}/repos/{source}/releases?per_page=100")
            value = raw_tag.removeprefix("v")
        checked(value, "release version")
        checked(raw_tag, "release tag")
        if mode == "codeberg_latest_release_arg":
            changelog_url = f"{CODEBERG_WEB}/{source}/releases/tag/{raw_tag}"
        else:
            changelog_url = f"https://github.com/{source}/releases/tag/{raw_tag}"
    else:
        if override:
            value = checked(override, "target_version")
        elif parse_version(current) is None:
            value = current  # unknown family: nothing to select from, reported below
        else:
            tags = dockerhub_tags(client, env.get("DOCKERHUB_REPO", ""))
            value, pushed_later = select_dockerhub(tags, current, env.get("TAG_FILTER", ""))
        checked(value, "Docker Hub tag")
        # Docker Hub tags do not reliably match the release tags, so link the releases page only.
        if env.get("CHANGELOG_REPO"):
            changelog_url = f"https://github.com/{env['CHANGELOG_REPO']}/releases"

    if is_ref:
        try:
            verdict = compare_refs(client, repo, current, value)
        except (OSError, ValueError):
            if not forced:
                raise
            verdict = INCOMPARABLE
    else:
        verdict = compare_versions(current, value)
        if parse_version(current) is None and not override:
            verdict = INCOMPARABLE
        if verdict == SAME_DATE:
            # Only the automatic selection can prove that this tag was pushed after the current one.
            verdict = HIGHER if pushed_later else INCOMPARABLE

    write = verdict == HIGHER or (forced and value != current)
    status = f"{addon}: current {current}, candidate {value} ({verdict})"
    manual = "To set it anyway, run this workflow with addon=" + addon + (" and target_ref." if is_ref else " and target_version.")
    if forced and verdict not in (HIGHER, EQUAL):
        print(f"::warning::{status}. Writing it because it was requested explicitly for this app.")
    elif not write and verdict == LOWER:
        print(f"::notice::{status}. Skipped, the Dockerfile stays unchanged. {manual}")
    elif not write and verdict == INCOMPARABLE:
        print(f"::warning::{status}. Skipped, the Dockerfile stays unchanged. {manual}")
    else:
        print(f"{status}.")

    updated = patch_dockerfile(text, mode, arg_name, image_prefix, value) if write else text
    short = value[:12]
    outputs = {
        "value": value,
        "short": short,
        "branch": f"auto/{env.get('TAG_PREFIX', '')}-{short}",
        "changelog_url": changelog_url,
    }

    if dry_run:
        print(f"DRY-RUN: {'would update' if updated != text else 'would not change'} {dockerfile}; "
              + " ".join(f"{key}={val}" for key, val in outputs.items()))
        return outputs

    if updated != text:
        dockerfile.write_bytes(updated.encode("utf-8"))
        # Release Please owns config.yaml, CHANGELOG.md and the release tag.
        print("Release Please will bump config.yaml in the release PR.")
    else:
        print("No Dockerfile change required.")
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={val}\n" for key, val in outputs.items())
    return outputs


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in ([], ["--dry-run"]):
        print("usage: upstream_candidate.py [--dry-run]", file=sys.stderr)
        return 2
    try:
        run(os.environ, Client(os.environ.get("GH_TOKEN", "")), dry_run=bool(argv))
    except (CandidateError, OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
