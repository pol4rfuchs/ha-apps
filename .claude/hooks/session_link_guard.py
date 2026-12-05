"""PreToolUse hook: block tool calls that would write a Claude session link.

Session links must never reach commits, PR descriptions, comments or files.
The environment can inject one into commit messages on its own, so this
guard checks every Bash command and every file write before it runs.
"""

import json
import re
import sys

# Split so this file does not match itself.
PATTERN = re.compile(r"claude" r"\.ai/code/session", re.IGNORECASE)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    tool_input = payload.get("tool_input") or {}
    text = json.dumps(tool_input)
    if PATTERN.search(text):
        print(
            "Blocked: the call contains a Claude session link. Session links are "
            "not allowed in commits, PR text, comments or files. Remove the "
            "line (e.g. the Claude-Session trailer) and try again.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
