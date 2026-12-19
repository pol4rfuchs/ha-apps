"""Release integrity checks for the manually versioned Unbound app."""
import base64
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

IMAGE = "pol4rfuchs/unbound"
REGISTRY = "https://ghcr.io"
ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))
NUM = r"(?:0|[1-9]\d*)"  # no leading zeros: "01" must not equal "1"
VERSION_PATTERN = rf"({NUM}\.{NUM}\.{NUM})-ha[1-9]\d*-pol4r[1-9]\d*"


def app_version(config):
    matches = re.findall(r'(?m)^version:\s*["\']?([^"\'\s#]+)["\']?\s*(?:#.*)?$', config)
    if len(matches) != 1 or not re.fullmatch(VERSION_PATTERN, matches[0]):
        raise ValueError("Missing or invalid Unbound app version")
    return matches[0]


def parse_version(version):
    """Split <upstream>-haNN-pol4rN into (upstream tuple, ha, pol4r) integers."""
    match = re.fullmatch(rf"({NUM})\.({NUM})\.({NUM})-ha([1-9]\d*)-pol4r([1-9]\d*)", version)
    if not match:
        raise ValueError("Invalid Unbound app version")
    numbers = tuple(int(part) for part in match.groups())
    return numbers[:3], numbers[3], numbers[4]


def validate_version_bump(old_config, new_config):
    """Reject version changes that Home Assistant would not offer as an update.

    Home Assistant compares versions with AwesomeVersion: at an unchanged upstream
    part only a higher haNN is offered as an update, a higher pol4rN alone is not.
    """
    old = parse_version(app_version(old_config))
    new = parse_version(app_version(new_config))
    old_upstream, old_ha, _ = old
    new_upstream, new_ha, new_pol4r = new
    if new_upstream > old_upstream:
        return
    if new_upstream < old_upstream:
        raise ValueError("The upstream part of the Unbound version must not decrease")
    if new == old:
        return
    if new_ha <= old_ha or new_pol4r != 1:
        raise ValueError(
            "At an unchanged upstream version raise haNN and reset pol4rN to 1; "
            "raising only pol4rN is not offered as an update by Home Assistant"
        )


def should_publish(before_config, after_config):
    """A main-branch change is a release only if the app version changes."""
    return app_version(before_config) != app_version(after_config)


def validate_release(config, dockerfile, version):
    cfg = app_version(config)
    upstream = re.findall(r"(?m)^ARG UNBOUND_VERSION=(\d+\.\d+\.\d+)\s*$", dockerfile)
    if version != cfg or upstream != [re.fullmatch(VERSION_PATTERN, cfg).group(1)]:
        raise ValueError("Unbound Dockerfile, config and publish version must match")


def registry_token(actor, password):
    if not actor or not password:
        raise ValueError("GHCR credentials are required")
    query = urlencode({"service": "ghcr.io", "scope": f"repository:{IMAGE}:pull"})
    credentials = base64.b64encode(f"{actor}:{password}".encode()).decode()
    request = Request(f"{REGISTRY}/token?{query}", headers={"Authorization": f"Basic {credentials}"})
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    token = payload.get("token") or payload.get("access_token")
    if not token:
        raise ValueError("GHCR returned no registry token")
    return token


def manifest_exists(tag, token):
    request = Request(
        f"{REGISTRY}/v2/{IMAGE}/manifests/{tag}",
        headers={"Authorization": f"Bearer {token}", "Accept": ACCEPT},
    )
    try:
        with urlopen(request, timeout=30) as response:
            if response.status != 200:
                raise ValueError(f"Unexpected GHCR status: {response.status}")
            return True
    except HTTPError as exc:
        # Only an explicit MANIFEST_UNKNOWN is proof of absence. Authentication,
        # rate limits, registry outages and unknown repositories must fail closed.
        if exc.code == 404:
            try:
                errors = json.load(exc).get("errors", [])
                if errors and all(error.get("code") == "MANIFEST_UNKNOWN" for error in errors):
                    return False
            except (ValueError, AttributeError, TypeError):
                pass
        raise


def assert_new_version(version, token):
    if not re.fullmatch(VERSION_PATTERN, version):
        raise ValueError("Invalid Unbound release version")
    # Verify the token can actually see the existing package before trusting a 404.
    if not manifest_exists("latest", token):
        raise ValueError("Cannot verify the existing Unbound package via its latest tag")
    if manifest_exists(version, token):
        raise ValueError(f"Refusing to overwrite published Unbound version {version}")


def main():
    version = os.environ["RELEASE_VERSION"]
    validate_release(
        Path("unbound/config.yaml").read_text(encoding="utf-8"),
        Path("unbound/Dockerfile").read_text(encoding="utf-8"),
        version,
    )
    assert_new_version(version, registry_token(os.environ["GHCR_ACTOR"], os.environ["GHCR_TOKEN"]))
    print(f"Unbound release preflight passed: {version}")


def check_bump(base_config_file, config_file="unbound/config.yaml"):
    """Offline check of the app version change against a base config.yaml (no network)."""
    old = Path(base_config_file).read_text(encoding="utf-8")
    new = Path(config_file).read_text(encoding="utf-8")
    validate_version_bump(old, new)
    print(f"Unbound version change accepted: {app_version(old)} -> {app_version(new)}")


def cli(argv):
    if argv and argv[0] == "--check-bump":
        if len(argv) not in (2, 3):
            print("usage: unbound_release_guard.py --check-bump <base-config.yaml> [config.yaml]", file=sys.stderr)
            return 2
        try:
            check_bump(*argv[1:])
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        return 0
    main()
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
