#!/usr/bin/env python3
"""Fail if a pull request credits Claude or Anthropic (workflow 33).

Checked are the commit messages, the PR title and the PR description, plus
name and e-mail of every commit author and committer. The squash merge copies
this text to main, so there is no allow marker and no exception for bots.
Mentioning Claude or Anthropic as a subject (a provider option, a thank-you)
stays allowed; only credit is rejected. See "Using Claude Code" in
CONTRIBUTING.md.

The output names the place and the rule, never the matched text or an address:
a line starting with "::" would be read as a workflow command.

Usage:
    python scripts/check_claude_credit.py --pr pr.json --commits commits.json

Both inputs are GitHub REST API answers (the pull request, and its commits as
arrays or one object per line); one of them may be "-" for stdin.
Exit codes: 0 clean, 1 credit found or commits missing, 2 unreadable input.
"""
import argparse
import json
import re
import sys

ADDRESS = re.compile(r"noreply@anthropic\.com", re.IGNORECASE)
TEXT_RULES = (
    ("A (Anthropic no-reply address)", ADDRESS),
    (
        "B (credit trailer)",
        re.compile(
            r"^[\s>*-]*(co-authored-by|co-developed-by|signed-off-by|assisted-by|generated-by|reviewed-by)"
            r"\s*:.*(\bclaude(?:_?code)?\b|anthropic)",
            re.IGNORECASE,
        ),
    ),
    (
        "C (session trailer)",
        re.compile(r"^[\s>*-]*claude(?:[-_]?code)?[-_]?session(?:[-_]?id)?\s*:\s*\S", re.IGNORECASE),
    ),
    (
        "D (credit line)",
        re.compile(
            r"^[^a-z0-9]*(?:this (?:pr|pull request|commit|change) (?:was )?)?"
            r"(?:generated|created|written|authored|assisted|made) (?:with|by|using) (?:the help of )?"
            r"\[?(?:anthropic'?s )?claude(?: (?:code|opus|sonnet|haiku|fable)(?: [0-9.]+)?)?"
            r"(?:\]\([^)\s]*\)|\])?(?:\([^)\s]*\)|\s+\(<?https?://[^)\s]*\))?"
            r"(?:[\s:,–—-]*<?https?://\S+)?[^a-z0-9]*$",
            re.IGNORECASE,
        ),
    ),
)
IDENTITY_EMAIL = re.compile(r"@anthropic\.com$|claude\[bot\]", re.IGNORECASE)
IDENTITY_NAME = re.compile(r"^(claude\[bot\]|claude (code|opus|sonnet|haiku|fable)\b.*|anthropic\b.*)$", re.IGNORECASE)
SHA = re.compile(r"[0-9a-f]{7,64}", re.IGNORECASE)
HTML_TAG = re.compile(r"</?[a-z][^<>]*>", re.IGNORECASE)


class InputError(Exception):
    """The input cannot be checked; the message never contains input text."""


def parse_values(text: str) -> list:
    """All JSON values in text (one document, JSON lines or concatenated pages), arrays flattened."""
    decoder = json.JSONDecoder()
    values: list = []
    position = 0
    text = text.strip()
    while position < len(text):
        try:
            value, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            raise InputError("input is not valid JSON") from None
        values.extend(value if isinstance(value, list) else [value])
        while position < len(text) and text[position].isspace():
            position += 1
    return values


def require(value, kind: type, what: str):
    if not isinstance(value, kind) or isinstance(value, bool):
        raise InputError(f"{what} is missing or has the wrong type")
    return value


def check_text(where: str, text: str) -> list[str]:
    lines = text.replace("\r", "").split("\n")
    # A credit wrapped in HTML (<sub>, <a href>) is still a credit. Only added as a second form of each line,
    # because removing tags would also remove the <address> of a trailer.
    lines += [HTML_TAG.sub("", line) for line in lines if "<" in line]
    return [f"{where}: rule {rule}" for rule, pattern in TEXT_RULES if any(pattern.search(line) for line in lines)]


def check_identity(where: str, person: dict) -> list[str]:
    name = require(person.get("name"), str, f"{where} name").strip()
    email = require(person.get("email"), str, f"{where} e-mail").strip()
    findings = []
    if ADDRESS.search(name) or ADDRESS.search(email):
        findings.append(f"{where}: rule A (Anthropic no-reply address)")
    if IDENTITY_EMAIL.search(email) or IDENTITY_NAME.search(name):
        findings.append(f"{where}: rule E (Claude identity)")
    return findings


def check(pr_text: str, commits_text: str) -> list[str]:
    """Returns the findings; raises InputError if the input cannot be checked."""
    documents = parse_values(pr_text)
    if len(documents) != 1:
        raise InputError("pull request input must be one JSON object")
    pr = require(documents[0], dict, "pull request")
    title = require(pr.get("title"), str, "pull request title")
    if "body" not in pr:
        raise InputError("pull request description is missing")
    body = pr["body"] if pr["body"] is None else require(pr["body"], str, "pull request description")
    expected = require(pr.get("commits"), int, "pull request commit count")

    commits = parse_values(commits_text)
    if not commits:
        raise InputError("no commits in the input")

    findings = check_text("PR title", title) + check_text("PR description", body or "")
    for entry in commits:
        entry = require(entry, dict, "commit entry")
        sha = require(entry.get("sha"), str, "commit sha")
        if not SHA.fullmatch(sha):
            raise InputError("commit sha has an unexpected form")
        where = f"commit {sha[:7]}"
        commit = require(entry.get("commit"), dict, f"{where} data")
        findings += check_text(f"{where} message", require(commit.get("message"), str, f"{where} message"))
        for role in ("author", "committer"):
            findings += check_identity(f"{where} {role}", require(commit.get(role), dict, f"{where} {role}"))

    # The API lists at most 250 commits of a pull request: what was not fetched was not checked.
    if expected > len(commits):
        findings.append(f"pull request has {expected} commits, only {len(commits)} could be checked")
    return findings


def read(path: str) -> str:
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        raise InputError("input cannot be read") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail if a pull request credits Claude or Anthropic.")
    parser.add_argument("--pr", required=True, help="pull request JSON, file or -")
    parser.add_argument("--commits", required=True, help="commits JSON, file or -")
    args = parser.parse_args(argv)
    try:
        findings = check(read(args.pr), read(args.commits))
    except InputError as error:
        print(f"ERROR: {error}; nothing was verified.", file=sys.stderr)
        return 2
    if not findings:
        print("No Claude or Anthropic credit found.")
        return 0
    for finding in findings:
        print(finding)
    print(
        "\nERROR: Claude/Anthropic credit is not allowed in commits or pull request text.\n"
        "PR title or description: edit it, the check runs again.\n"
        "Commit message: reword the commit and push again. Author or committer: set your own identity,\n"
        "run 'git commit --amend --reset-author' (or rebase) and push again.\n"
        "See the section 'Using Claude Code' in CONTRIBUTING.md.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
