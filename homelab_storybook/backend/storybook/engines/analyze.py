"""Static analysis of automation and script configs.

Only references are extracted (entity, device, area ids and service names). The raw config is
never stored. Templates are tokenized with regular expressions and never executed; dynamic
references are counted as `unresolved`.
"""
from __future__ import annotations

import re
from typing import Any

ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
SERVICE_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_TEMPLATE_MARK = re.compile(r"\{\{|\{%")
_STATIC_CALL = re.compile(
    r"""(?:states|is_state|state_attr|is_state_attr|has_value|state_translated)\(\s*['"]([a-z0-9_]+\.[a-z0-9_]+)['"]""")
_STATES_DOT = re.compile(r"\bstates\.([a-z0-9_]+)\.([a-z0-9_]+)")
_DYNAMIC = re.compile(r"""(?:states|is_state|state_attr|is_state_attr|has_value)\(\s*[^'"\s)]|\bstates\s*\[|\bexpand\(|~""")

SECTIONS = {
    "trigger": "trigger", "triggers": "trigger",
    "condition": "condition", "conditions": "condition",
    "action": "action", "actions": "action", "sequence": "action",
}
MAX_REFS = 500


class _Ctx:
    def __init__(self) -> None:
        self.refs: dict[str, set[str]] = {"trigger": set(), "condition": set(), "action": set()}
        self.devices: set[str] = set()
        self.areas: set[str] = set()
        self.services: set[str] = set()
        self.unresolved = 0


def _handle_template(text: str, section: str, ctx: _Ctx) -> None:
    found = set(_STATIC_CALL.findall(text)) | {f"{d}.{o}" for d, o in _STATES_DOT.findall(text)}
    if section in ctx.refs:
        ctx.refs[section].update(found)
    if _DYNAMIC.search(text):
        ctx.unresolved += 1


def _handle_value(key: str, value: Any, section: str, ctx: _Ctx) -> None:
    items = value if isinstance(value, list) else [value]
    for item in items:
        if not isinstance(item, str):
            continue
        if _TEMPLATE_MARK.search(item):
            _handle_template(item, section, ctx)
            if key in ("entity_id", "device_id", "area_id"):
                ctx.unresolved += 1
        elif key == "entity_id" and ENTITY_RE.match(item):
            if section in ctx.refs:
                ctx.refs[section].add(item)
        elif key == "device_id" and re.fullmatch(r"[a-f0-9]{32}", item):
            ctx.devices.add(item)
        elif key == "area_id" and re.fullmatch(r"[a-z0-9_]{1,100}", item):
            ctx.areas.add(item)


def _walk(node: Any, section: str, ctx: _Ctx, depth: int = 0) -> None:
    if depth > 30:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("entity_id", "device_id", "area_id"):
                _handle_value(key, value, section, ctx)
            elif key in ("service", "action") and isinstance(value, str):
                if SERVICE_RE.match(value):
                    ctx.services.add(value)
                elif _TEMPLATE_MARK.search(value):
                    ctx.unresolved += 1
            elif isinstance(value, str) and _TEMPLATE_MARK.search(value):
                _handle_template(value, section, ctx)
            if isinstance(value, (dict, list)):
                _walk(value, section, ctx, depth + 1)
    elif isinstance(node, list):
        for item in node:
            _walk(item, section, ctx, depth + 1)
    elif isinstance(node, str) and _TEMPLATE_MARK.search(node):
        _handle_template(node, section, ctx)


def analyze_config(config: Any) -> dict:
    """Returns the reference summary of one automation/script config."""
    ctx = _Ctx()
    if isinstance(config, dict):
        for key, value in config.items():
            section = SECTIONS.get(key)
            if section:
                _walk(value, section, ctx)
    cap = lambda s: sorted(s)[:MAX_REFS]  # noqa: E731
    return {
        "refs": {name: cap(values) for name, values in ctx.refs.items()},
        "devices": cap(ctx.devices),
        "areas": cap(ctx.areas),
        "services": cap(ctx.services),
        "unresolved": ctx.unresolved,
    }
