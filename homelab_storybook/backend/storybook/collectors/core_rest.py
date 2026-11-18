"""Read-only collection of automation and script configs through the Core REST API."""
from __future__ import annotations

import asyncio
import re

import httpx

from ..engines import normalize as n
from ..engines.analyze import analyze_config
from ..security.allowlist import ReadOnlyTransport

MAX_CONFIGS_PER_SCAN = 500
_AUTOMATION_ID = re.compile(r"[A-Za-z0-9_\-]{1,100}")
_SCRIPT_ID = re.compile(r"[a-z0-9_]{1,100}")


async def collect_configs(transport: ReadOnlyTransport, entities: list[dict],
                          previous: dict[str, dict]) -> tuple[list[dict], list[dict], dict]:
    """Build automation and script items from the entity registry plus their config where readable.

    Returns (automations, scripts, stats). Per item `config` is one of:
    collected, not_available (404: YAML or no config id), permission_denied, invalid_id.
    A transient failure keeps the previous stored item so a flaky request does not look like a change.
    """
    stats = {"collected": 0, "not_available": 0, "permission_denied": 0, "invalid_id": 0, "transient": 0}
    out: dict[str, list[dict]] = {"automation": [], "script": []}
    fetched = 0
    denied = False
    for entity in entities:
        domain = entity["id"].split(".", 1)[0]
        if domain not in out:
            continue
        item = {"id": entity["id"], "name": entity.get("name"), "unique_id": entity.get("unique_id"),
                "config": "not_available", "refs": {"trigger": [], "condition": [], "action": []},
                "devices": [], "areas": [], "services": [], "unresolved": 0}
        config_id = entity.get("unique_id") if domain == "automation" else entity["id"].split(".", 1)[1]
        pattern = _AUTOMATION_ID if domain == "automation" else _SCRIPT_ID
        if not config_id or not pattern.fullmatch(str(config_id)):
            item["config"] = "invalid_id"
            stats["invalid_id"] += 1
        elif denied:
            item["config"] = "permission_denied"
            stats["permission_denied"] += 1
        elif fetched >= MAX_CONFIGS_PER_SCAN:
            item = previous.get(entity["id"], item)
        else:
            fetched += 1
            path = f"/api/config/{domain}/config/{config_id}"
            try:
                response = await transport.get("core", path)
                await asyncio.sleep(0.02)  # gentle on the Core
                if response.status_code == 200:
                    item.update(analyze_config(response.json()))
                    item["config"] = "collected"
                    stats["collected"] += 1
                elif response.status_code in (401, 403):
                    denied = True
                    item["config"] = "permission_denied"
                    stats["permission_denied"] += 1
                elif response.status_code == 404:
                    stats["not_available"] += 1
                else:
                    raise httpx.HTTPError(f"status {response.status_code}")
            except (httpx.HTTPError, ValueError, OSError):
                stats["transient"] += 1
                item = previous.get(entity["id"], {**item, "config": "not_available"})
        item["name"] = n.redact_text(item.get("name"))
        out[domain].append(item)
    return out["automation"], out["script"], stats


def capability_from_stats(stats: dict, automations: int) -> tuple[str, str]:
    if automations == 0 and stats["collected"] == 0:
        return "not_collected", "no_automations"
    if stats["permission_denied"]:
        return "permission_denied", "http_403"
    if stats["collected"] and (stats["not_available"] or stats["invalid_id"]):
        return "partial", "ui_managed_only"
    if stats["collected"]:
        return "supported", "ok"
    if stats["transient"]:
        return "unavailable", "network_error"
    return "unsupported", "yaml_or_no_config_api"
