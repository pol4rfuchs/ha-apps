"""Runtime settings read from the Supervisor options file."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


@dataclass(frozen=True)
class Settings:
    log_level: str = "INFO"
    data_dir: Path = Path("/data")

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
        return cls(log_level=level, data_dir=data_dir)

    def configure_logging(self) -> None:
        logging.basicConfig(
            level=getattr(logging, self.log_level),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
