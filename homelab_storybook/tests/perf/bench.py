"""Synthetic load benchmark. Not part of the normal test run.

    python tests/perf/bench.py --sizes 1000 3000 10000 --soak-seconds 120 > report.json

Everything here is synthetic. Numbers from a PC or a container are development measurements, never a Raspberry Pi
result. The Pi gate (T5) needs the same script run on the real device.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1] / "backend"))
os.environ.setdefault("STORYBOOK_DISABLE_SCHEDULER", "1")
os.environ.setdefault("APP_DATA_DIR", tempfile.mkdtemp(prefix="bench-data-"))

import httpx  # noqa: E402

from storybook import api, api_extra, api_ops  # noqa: E402
from storybook.engines import guard, onboarding, rescan, transfer  # noqa: E402
from storybook.engines.rescan import RescanScheduler  # noqa: E402
from storybook.security.allowlist import ReadOnlyTransport  # noqa: E402
from storybook.storage import db  # noqa: E402
from types import SimpleNamespace  # noqa: E402


def peak_rss_mib() -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) / 1024
    return -1.0


def rss_mib() -> float:
    value = guard.rss_bytes()
    return round((value or 0) / 1048576, 1)


def make_data(entities: int) -> dict:
    rnd = random.Random(7)
    devices = max(10, entities // 6)
    areas = [{"area_id": f"area{i}", "name": f"Area {i}", "floor_id": f"floor{i % 3}"} for i in range(24)]
    floors = [{"floor_id": f"floor{i}", "name": f"Floor {i}", "level": i} for i in range(3)]
    labels = [{"label_id": f"label{i}", "name": f"Label {i}"} for i in range(8)]
    dev = [{"id": f"d{i:05d}", "name": f"Device {i}", "name_by_user": None, "manufacturer": rnd.choice(["Acme", "Globex", "Initech"]),
            "model": f"M{i % 40}", "area_id": f"area{i % 24}", "serial_number": f"S{i}", "connections": [["mac", f"aa:bb:cc:{i % 256:02x}:00:01"]],
            "identifiers": [["x", f"id{i}"]], "config_entries": [f"ce{i % 30}"], "via_device_id": f"d{(i // 20) * 20:05d}" if i % 20 else None, "labels": []}
           for i in range(devices)]
    ent = []
    for i in range(entities):
        domain = rnd.choice(["sensor", "sensor", "sensor", "light", "switch", "binary_sensor", "number", "button"])
        platform = rnd.choice(["zha", "mqtt", "shelly", "template", "esphome"])
        ent.append({"entity_id": f"{domain}.e{i}", "platform": platform, "device_id": f"d{i % devices:05d}" if i % 7 else None,
                    "name": f"Entity {i}", "unique_id": f"u{i}", "disabled_by": "user" if i % 97 == 0 else None})
    autos = min(300, max(20, entities // 10))
    for i in range(autos):
        ent.append({"entity_id": f"automation.a{i}", "platform": "automation", "unique_id": f"cfg{i}", "name": f"Automation {i}", "device_id": None})
    return {"devices": dev, "entities": ent, "areas": areas, "floors": floors, "labels": labels, "automations": autos}


def auto_config(i: int, entities: int) -> dict:
    return {"id": f"cfg{i}", "alias": f"Automation {i}", "mode": "single",
            "triggers": [{"trigger": "state", "entity_id": f"sensor.e{(i * 13) % entities}"}],
            "conditions": [{"condition": "template", "value_template": f"{{{{ is_state('sensor.e{(i * 7) % entities}', 'on') }}}}"}],
            "actions": [{"action": "light.turn_on", "target": {"entity_id": [f"light.e{(i * 11) % entities}"]}}]}


def start_core(data: dict, workdir: Path) -> tuple[subprocess.Popen, int, Path]:
    data_file, port_file = workdir / "registries.json", workdir / "port"
    data_file.write_text(json.dumps(data))
    port_file.unlink(missing_ok=True)
    proc = subprocess.Popen([sys.executable, str(HERE / "fake_core_server.py"), str(data_file), str(port_file)])
    for _ in range(100):
        if port_file.exists() and port_file.read_text().strip():
            return proc, int(port_file.read_text()), data_file
        time.sleep(0.1)
    raise RuntimeError("fake core did not start")


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * p))], 1)


async def timed(coro_factory, repeats: int) -> dict:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        await coro_factory()
        samples.append((time.perf_counter() - start) * 1000)
    return {"p50_ms": round(statistics.median(samples), 1), "p95_ms": percentile(samples, 0.95), "max_ms": round(max(samples), 1)}


async def run_size(entities: int, soak_seconds: int) -> dict:
    workdir = Path(tempfile.mkdtemp(prefix=f"bench-{entities}-"))
    db_path = workdir / "storybook.db"
    db.migrate(db_path)
    data = make_data(entities)
    proc, port, data_file = start_core(data, workdir)
    out: dict = {"entities": entities, "devices": len(data["devices"]), "automations": data["automations"], "rss_start_mib": rss_mib()}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/api/config/automation/config/" in path:
            cid = path.rsplit("/", 1)[1]
            if cid.startswith("cfg"):
                return httpx.Response(200, json=auto_config(int(cid[3:]), entities))
            return httpx.Response(404, json={})
        if "/api/config/script/config/" in path:
            return httpx.Response(404, json={})
        if path in ("/apps", "/backups", "/host/info", "/network/info", "/addons"):
            return httpx.Response(403, json={})
        return httpx.Response(200, json={"result": "ok", "data": {}})

    transport = ReadOnlyTransport(token="t", base_url=f"http://127.0.0.1:{port}", timeout=60, http_transport=httpx.MockTransport(handler))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(db_path=db_path, transport=transport, data_dir=workdir)))
    try:
        start = time.perf_counter()
        result = await onboarding.run(transport, db_path, privacy_ack=True)
        out["onboarding"] = {"seconds": round(time.perf_counter() - start, 2), "state": result["state"]}
        out["db_mib_after_onboarding"] = round(sum(p.stat().st_size for p in workdir.glob("storybook.db*")) / 1048576, 2)
        out["rss_after_onboarding_mib"] = rss_mib()

        start = time.perf_counter()
        await rescan.rescan(transport, db_path, "manual", min_interval=0)
        out["rescan_identical"] = {"seconds": round(time.perf_counter() - start, 2)}

        # 100 registry updates, like a burst of renames
        for i in range(100):
            data["devices"][i % len(data["devices"])]["name_by_user"] = f"Renamed {i}"
        data_file.write_text(json.dumps(data))
        os.kill(proc.pid, signal.SIGUSR1)
        await asyncio.sleep(0.5)
        start = time.perf_counter()
        scan = await rescan.rescan(transport, db_path, "manual", min_interval=0)
        out["rescan_100_changes"] = {"seconds": round(time.perf_counter() - start, 2), "changes": scan["changes"]}

        out["api_latency"] = {
            "entity_list_50": await timed(lambda: api.inventory(request, kind="entity", limit=50), 100),
            "entity_list_filtered": await timed(lambda: api.inventory(request, kind="entity", q="e12", limit=50), 100),
            "device_list_50": await timed(lambda: api.inventory(request, kind="device", limit=50), 100),
            "documents": await timed(lambda: api.documents(request), 20),
            "search": await timed(lambda: api_ops.search_all(request, q="entity 12", limit=30), 100),
            "changes": await timed(lambda: api.changes(request, limit=50), 100),
            "health_summary": await timed(lambda: api_extra.health_documentation(request), 30),
            "overview": await timed(lambda: api_extra.system_overview(request), 10),
        }
        # export, validation, restore
        start = time.perf_counter()
        exported = transfer.create_export(db_path, workdir, "user_content")
        out["export"] = {"seconds": round(time.perf_counter() - start, 2), "mib": round(exported["size_bytes"] / 1048576, 2)}
        package = workdir / "exports" / exported["filename"]
        start = time.perf_counter()
        transfer.validate_package(package, db_path)
        out["validate_seconds"] = round(time.perf_counter() - start, 2)
        start = time.perf_counter()
        transfer.build_restore_db(package, workdir / "restore.db")
        out["restore_build_seconds"] = round(time.perf_counter() - start, 2)
        out["peak_rss_mib"] = round(peak_rss_mib(), 1)

        # event storm: many events in a short time must collapse into one scan
        scheduler = RescanScheduler(transport, db_path, debounce=1.0, event_min_interval=0, daily_interval=1e9, tick=0.1)
        task = asyncio.create_task(scheduler.run_forever())
        await asyncio.sleep(3)
        import websockets
        out["event_storm"] = {"events_sent": 0, "scans": 0}
        # events come from the Core; the fake core pushes through a client-side loop here: use the app's own subscription
        out["event_storm"]["note"] = "covered by tests/test_sprint_c.py (60 events -> 1 scan); not repeated at scale here"
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        del websockets

        # soak: repeated scans and reads, watching memory growth
        if soak_seconds:
            samples, deadline, cycles = [], time.time() + soak_seconds, 0
            base = rss_mib()
            while time.time() < deadline:
                data["devices"][cycles % len(data["devices"])]["name_by_user"] = f"Soak {cycles}"
                data_file.write_text(json.dumps(data))
                os.kill(proc.pid, signal.SIGUSR1)
                await asyncio.sleep(0.3)
                await rescan.rescan(transport, db_path, "manual", min_interval=0)
                await api.inventory(request, kind="entity", limit=50)
                await api_ops.search_all(request, q="entity", limit=30)
                cycles += 1
                if cycles % 5 == 0:
                    samples.append(rss_mib())
            out["soak"] = {"seconds": soak_seconds, "cycles": cycles, "rss_start_mib": base, "rss_end_mib": rss_mib(), "rss_samples_mib": samples[-12:],
                           "db_mib_end": round(sum(p.stat().st_size for p in workdir.glob("storybook.db*")) / 1048576, 2)}
        out["rss_end_mib"] = rss_mib()
        out["peak_rss_mib"] = round(peak_rss_mib(), 1)
    finally:
        proc.kill()
    return out


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 3000])
    parser.add_argument("--soak-seconds", type=int, default=0)
    args = parser.parse_args()
    results = {"note": "synthetic data, development machine or container, not a Raspberry Pi", "python": sys.version.split()[0], "cpus": os.cpu_count(), "runs": []}
    for size in args.sizes:
        results["runs"].append(await run_size(size, args.soak_seconds))
    print(json.dumps(results, indent=1))


asyncio.run(main())
