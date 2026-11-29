"""Writes docs/testing/contract-matrix.md from the contract fixtures.

Usage (inside the test environment): python tests/contract_report.py > docs/testing/contract-matrix.md
The matrix is generated from synthetic fixtures. It shows how the app behaves for each described API version,
not what any real installation returns.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STORYBOOK_DISABLE_SCHEDULER", "1")
os.environ.setdefault("APP_DATA_DIR", tempfile.mkdtemp(prefix="sb-report-"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from contract_runner import load_profiles, run_profile  # noqa: E402

CAPS = ["supervisor/app_list", "supervisor/backup_list", "supervisor/host_info", "core_rest/config", "core_ws/device_registry",
        "core_ws/entity_registry", "core_ws/area_registry", "core_ws/floor_registry", "core_ws/label_registry"]
DOMAINS = ["system", "floor", "area", "label", "device", "entity", "automation", "script"]


async def main() -> None:
    rows = []
    for profile in load_profiles():
        rows.append((profile, await run_profile(profile)))
    print("# Contract matrix\n")
    print("Generated from synthetic fixtures in `tests/fixtures/contract/`. Each fixture describes how a Home Assistant Core and Supervisor")
    print("behave (shapes, refused routes, broken answers). The table shows what this app does with them. It is not a record of a real installation.\n")
    print("## Capabilities per fixture\n")
    print("| Fixture | Onboarding | " + " | ".join(c.split("/")[1] for c in CAPS) + " |")
    print("|---|---|" + "---|" * len(CAPS))
    for profile, r in rows:
        cells = [r["capabilities"].get(c, ("-", ""))[0] for c in CAPS]
        print(f"| {profile['name']} | {r['state']} | " + " | ".join(cells) + " |")
    print("\n## Collection outcome per domain\n")
    print("| Fixture | " + " | ".join(DOMAINS) + " |")
    print("|---|" + "---|" * len(DOMAINS))
    for profile, r in rows:
        print(f"| {profile['name']} | " + " | ".join(r["domains"].get(d, "-") for d in DOMAINS) + " |")
    print("\n## Stored objects per fixture\n")
    print("| Fixture | devices | entities | areas | floors | labels | excluded as sensitive |")
    print("|---|---|---|---|---|---|---|")
    for profile, r in rows:
        o = r["objects"]
        print(f"| {profile['name']} | {o['device']} | {o['entity']} | {o['area']} | {o['floor']} | {o['label']} | {r['excluded_sensitive'] if r['excluded_sensitive'] is not None else '-'} |")
    print("\n## What each fixture covers\n")
    for profile, _ in rows:
        print(f"- **{profile['name']}** (Core {profile['core_version']}): {profile['description']}")
    print("\n## Rules every fixture is checked against\n")
    print("- Only GET requests leave the app; the app list is read from `/addons` once, and a refusal is never answered with a guess on another route.")
    print("- Unknown fields, serial numbers, MAC addresses, identifiers and sensitive entities never reach stored objects, pages or the search index.")
    print("- A refused or broken source marks only its own domain; the others are kept and the state is `partial_ready`.")
    print("- A second identical scan records no change.")


asyncio.run(main())
