"""Normalization, sensitivity filtering, redaction and fingerprints for registry data.

Only allowlisted fields survive. Unknown fields are dropped, never persisted blindly.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

# Bump when the stored shape of an object changes. Older versions are then refreshed silently:
# a schema migration is an internal step and must not appear in the change journal.
SCHEMA_VERSION = 3

# Entities of these domains are excluded by default (privacy profile "restricted").
SENSITIVE_ENTITY_DOMAINS = frozenset({"person", "device_tracker", "camera", "alarm_control_panel", "lock", "geo_location"})

_SECRET_PATTERNS = (
    re.compile(r"(?i)bearer\s+[a-z0-9._\-]+"),
    re.compile(r"(?i)(token|password|passwd|secret|api[_-]?key)\s*[=:]\s*\S+"),
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]*"),
)
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


class SchemaIncompatible(Exception):
    """The payload does not have the expected shape."""


def redact_text(value: Any, mask_network_ids: bool = True) -> str | None:
    if value is None:
        return None
    text = str(value)[:200]
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    if mask_network_ids:
        text = _MAC.sub("[mac]", text)
        text = _IPV4.sub("[ip]", text)
    return text


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(data: Any) -> str:
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


def _require_list(payload: Any) -> list[dict]:
    if not isinstance(payload, list):
        raise SchemaIncompatible("expected a list")
    return [item for item in payload if isinstance(item, dict)]


def normalize_areas(payload: Any) -> list[dict]:
    out = []
    for item in _require_list(payload):
        if not item.get("area_id"):
            continue
        out.append({"id": str(item["area_id"]), "name": redact_text(item.get("name")),
                    "floor_id": item.get("floor_id")})
    return out


def normalize_floors(payload: Any) -> list[dict]:
    out = []
    for item in _require_list(payload):
        if not item.get("floor_id"):
            continue
        out.append({"id": str(item["floor_id"]), "name": redact_text(item.get("name")),
                    "level": item.get("level")})
    return out


def normalize_labels(payload: Any) -> list[dict]:
    out = []
    for item in _require_list(payload):
        if not item.get("label_id"):
            continue
        out.append({"id": str(item["label_id"]), "name": redact_text(item.get("name"))})
    return out


def normalize_system(payload: Any) -> list[dict]:
    """Core version only. Location, coordinates and similar fields are not kept."""
    if not isinstance(payload, dict):
        raise SchemaIncompatible("expected an object")
    return [{"id": "core", "name": "Home Assistant Core", "version": redact_text(payload.get("version"))}]


def normalize_devices(payload: Any) -> list[dict]:
    """Serial numbers, MAC connections and identifiers are intentionally not kept."""
    out = []
    for item in _require_list(payload):
        if not item.get("id"):
            continue
        entries = item.get("config_entries")
        subentries = item.get("config_entries_subentries")
        entry_ids: set[str] = set()
        sub_ids: set[str] = set()
        if isinstance(entries, list):  # older shape, still sent until its announced removal
            entry_ids |= {str(e) for e in entries}
        if isinstance(subentries, dict):  # 2026.8+: {config_entry_id: [subentry_id or null, ...]}
            for entry_id, subs in subentries.items():
                entry_ids.add(str(entry_id))
                for sub_id in subs if isinstance(subs, list) else []:
                    if sub_id is not None:
                        sub_ids.add(f"{entry_id}:{sub_id}")
        out.append({
            "id": str(item["id"]),
            "name": redact_text(item.get("name_by_user") or item.get("name")),
            "manufacturer": redact_text(item.get("manufacturer")),
            "model": redact_text(item.get("model")),
            "area_id": item.get("area_id"),
            "disabled_by": item.get("disabled_by"),
            "parent_device_id": item.get("via_device_id") or item.get("parent_device_id"),
            "config_entry_ids": sorted(entry_ids),
            "config_subentry_ids": sorted(sub_ids),
            "primary_config_entry": item.get("primary_config_entry"),
            "labels": sorted(str(x) for x in item.get("labels") or []),
        })
    return out


def normalize_entities(payload: Any) -> tuple[list[dict], int]:
    """Returns (kept entities, number of entities excluded as sensitive)."""
    kept, excluded = [], 0
    for item in _require_list(payload):
        entity_id = item.get("entity_id") or item.get("ei")
        if not entity_id or "." not in str(entity_id):
            continue
        entity_id = str(entity_id)
        if entity_id.split(".", 1)[0] in SENSITIVE_ENTITY_DOMAINS:
            excluded += 1
            continue
        platform = item.get("platform") or item.get("pl")
        extra = {"unique_id": str(item["unique_id"])[:100]} if platform in ("automation", "script") and item.get("unique_id") else {}
        kept.append({
            **extra,
            "id": entity_id,
            "platform": item.get("platform") or item.get("pl"),
            "device_id": item.get("device_id") or item.get("di"),
            "area_id": item.get("area_id") or item.get("ai"),
            "name": redact_text(item.get("name") or item.get("original_name") or item.get("en")),
            "disabled_by": item.get("disabled_by"),
            "hidden_by": item.get("hidden_by"),
            "entity_category": item.get("entity_category") or item.get("ec"),
        })
    return kept, excluded
