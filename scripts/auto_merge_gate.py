#!/usr/bin/env python3
"""Decide from the changed files whether a fast-lane PR may be merged automatically (workflow 32).

stdin: the ``.files`` array of ``repos/{owner}/{repo}/compare/main...<head commit>``.
env FASTLANE_APPS: space-separated app folders that may be merged automatically.

Prints the app and exits 0 only if the PR modifies exactly ``<app>/Dockerfile`` of a listed app.
Every other case, including unreadable input, prints the reason to stderr and exits 1 (fail closed).
The app is never taken from the branch name: tag prefixes and tags contain hyphens and do not map to folders.
"""
import json
import os
import sys


def fastlane_app(payload: str, allowed: list[str]) -> str:
    """Return the app of an eligible PR, raise ValueError with the reason otherwise."""
    if not allowed:
        raise ValueError("FASTLANE_APPS is empty")
    try:
        files = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("the file list is not valid JSON") from exc
    if not isinstance(files, list):
        raise ValueError("the file list is not a list")
    if len(files) != 1:
        raise ValueError(f"expected exactly one changed file, got {len(files)}")
    entry = files[0]
    if not isinstance(entry, dict) or not isinstance(entry.get("filename"), str):
        raise ValueError("the changed file has no filename")
    filename = entry["filename"]
    status = entry.get("status")
    if status != "modified":
        raise ValueError(f"{filename!r} has status {status!r}, expected 'modified'")
    parts = filename.split("/")
    if len(parts) != 2 or parts[1] != "Dockerfile":
        raise ValueError(f"{filename!r} is not <app>/Dockerfile")
    app = parts[0]
    if app not in allowed:
        raise ValueError(f"{app!r} is not in FASTLANE_APPS, merge manually")
    return app


def main() -> int:
    try:
        app = fastlane_app(sys.stdin.read(), os.environ.get("FASTLANE_APPS", "").split())
    except ValueError as exc:
        print(f"auto-merge gate: {exc}", file=sys.stderr)
        return 1
    print(app)
    return 0


if __name__ == "__main__":
    sys.exit(main())
