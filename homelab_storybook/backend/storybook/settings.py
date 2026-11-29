"""Runtime settings read from the Supervisor options file."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


def quiet_third_party_logs() -> None:
    """At DEBUG these libraries log every WebSocket frame (including the auth token and raw Home Assistant answers)
    and every request URL. Neither may reach the log, whatever log_level is chosen."""
    for name in ("websockets", "httpx", "httpcore", "asyncio.selector_events"):
        logging.getLogger(name).setLevel(logging.WARNING)


class HealthCheckFilter(logging.Filter):
    """Drops the access log line of a successful health check. It comes every 30 seconds and would push real
    messages out of the app log. Failed checks and all other requests stay visible."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args  # uvicorn.access: client, method, path, HTTP version, status
        return not (isinstance(args, tuple) and len(args) == 5 and args[2] == "/api/v1/health" and args[4] == 200)


@dataclass(frozen=True)
class Settings:
    log_level: str = "INFO"
    data_dir: Path = Path("/data")
    ntfy_enabled: bool = False
    ntfy_url: str = ""
    ntfy_topic: str = ""
    ntfy_token: str = field(default="", repr=False)  # never logged, never stored in the database

    @classmethod
    def load(cls) -> "Settings":
        options_path = Path(os.environ.get("APP_OPTIONS_PATH", "/data/options.json"))
        data_dir = Path(os.environ.get("APP_DATA_DIR", "/data"))
        options: dict = {}
        try:
            options = json.loads(options_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        level = str(options.get("log_level", "INFO")).upper()
        if level not in LOG_LEVELS:
            level = "INFO"
        return cls(
            log_level=level, data_dir=data_dir,
            ntfy_enabled=options.get("ntfy_enabled") is True,
            ntfy_url=str(options.get("ntfy_url") or "").strip(),
            ntfy_topic=str(options.get("ntfy_topic") or "").strip(),
            ntfy_token=str(options.get("ntfy_token") or ""),
        )

    def configure_logging(self) -> None:
        quiet_third_party_logs()
        access = logging.getLogger("uvicorn.access")
        if not any(isinstance(f, HealthCheckFilter) for f in access.filters):
            access.addFilter(HealthCheckFilter())
        logging.basicConfig(
            level=getattr(logging, self.log_level),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
