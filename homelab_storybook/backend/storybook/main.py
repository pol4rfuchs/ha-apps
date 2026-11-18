"""HomeLab Storybook: FastAPI entry point (Sprint A foundation)."""
from __future__ import annotations

import ipaddress
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .settings import Settings
from .storage.db import migrate
from .version import VERSION

settings = Settings.load()
settings.configure_logging()
logger = logging.getLogger("storybook")

FRONTEND_DIR = Path("/app/frontend")
# Supervisor Ingress gateway in the HA network; loopback is allowed for the healthcheck.
INGRESS_PEER = ipaddress.ip_address("172.30.32.2")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.schema_version = migrate(settings.data_dir / "storybook.db")
    logger.info("Database ready, schema version %s", app.state.schema_version)
    yield


app = FastAPI(title="HomeLab Storybook", version=VERSION, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    peer = request.client.host if request.client else ""
    try:
        addr = ipaddress.ip_address(peer)
        allowed = addr == INGRESS_PEER or addr.is_loopback
    except ValueError:
        allowed = False
    if not allowed:
        return JSONResponse({"detail": "forbidden"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; frame-ancestors 'self'"
    )
    return response


@app.get("/api/v1/health")
async def health() -> dict:
    return {"status": "ok", "version": VERSION, "schema_version": app.state.schema_version}


@app.get("/api/v1/capabilities")
async def capabilities() -> dict:
    # Sprint B adds the real probes. Until then nothing is reported as collected.
    return {"sources": [], "status": "not_collected"}


if FRONTEND_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets", check_dir=False), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        candidate = (FRONTEND_DIR / path).resolve()
        if path and FRONTEND_DIR.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIR / "index.html")
