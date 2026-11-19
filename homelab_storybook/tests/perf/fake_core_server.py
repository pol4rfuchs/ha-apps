"""Stand-alone fake Home Assistant WebSocket server for the benchmark (its own process, so its memory is not counted)."""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from conftest import FakeCore  # noqa: E402


async def main(data_file: str, port_file: str) -> None:
    data = json.loads(Path(data_file).read_text(encoding="utf-8"))
    core = FakeCore()
    core.devices, core.entities, core.areas = data["devices"], data["entities"], data["areas"]
    core.floors, core.labels = data["floors"], data["labels"]
    await core.start()
    Path(port_file).write_text(str(core.port))
    # the benchmark can change the data while the server runs: it rewrites the file and sends SIGUSR1
    import signal

    def reload(*_):
        fresh = json.loads(Path(data_file).read_text(encoding="utf-8"))
        core.devices, core.entities = fresh["devices"], fresh["entities"]

    signal.signal(signal.SIGUSR1, reload)
    await asyncio.Event().wait()


asyncio.run(main(sys.argv[1], sys.argv[2]))
