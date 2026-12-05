"""HomeLab Storybook: FastAPI entry point (Sprint A foundation)."""
from __future__ import annotations

import ipaddress
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import asyncio
import traceback

from .api import router
from .api_extra import router as extra_router
from .api_ops import router as ops_router
from .engines import guard as resource_guard, notify, search, transfer
from .engines.state import maintenance
from .engines.rescan import RescanScheduler
from .security.allowlist import ReadOnlyTransport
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
    app.state.data_dir = settings.data_dir
    app.state.db_path = settings.data_dir / "storybook.db"
    transfer.cleanup_leftovers(settings.data_dir)
    app.state.schema_version = migrate(app.state.db_path)
    if await asyncio.to_thread(search.ensure_index, app.state.db_path):
        logger.info("Search index built from the stored data")
    app.state.transport = ReadOnlyTransport()
    notify.configure(notify.NtfyConfig(settings.ntfy_enabled, settings.ntfy_url, settings.ntfy_topic, settings.ntfy_token))
    app.state.publisher = notify.Publisher(notify.CONFIG)
    if notify.CONFIG.enabled:
        logger.info("ntfy notifications are enabled for %s", notify.public_config(notify.CONFIG)["server"] or "an invalid target")
    logger.info("Database ready, schema version %s", app.state.schema_version)
    scheduler = RescanScheduler(app.state.transport, app.state.db_path)
    tasks = []
    if os.environ.get("STORYBOOK_DISABLE_SCHEDULER") != "1":
        tasks = [asyncio.create_task(scheduler.run_forever()), asyncio.create_task(_background(app))]
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await app.state.transport.aclose()


async def _background(app: FastAPI) -> None:
    """Delivers queued notifications every 30 s and prunes old data once a day. Never runs during a restore."""
    ticks = 0
    while True:
        await asyncio.sleep(30)
        if maintenance.on:
            continue
        try:
            await notify.flush(app.state.db_path, app.state.publisher)
            ticks += 1
            if ticks % 2880 == 1:
                await asyncio.to_thread(resource_guard.prune, app.state.db_path, app.state.data_dir)
        except Exception as exc:  # noqa: BLE001
            tb = traceback.extract_tb(exc.__traceback__)[-1]  # where, never the message: it may hold data
            logger.warning("Background step failed: %s at %s:%s", type(exc).__name__, tb.filename.rsplit("/", 1)[-1], tb.lineno)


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
    # CSRF guard for the app's own mutating routes: browsers cannot add this header cross-site without a preflight.
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-storybook-request") != "1":
        return JSONResponse({"detail": "missing X-Storybook-Request header"}, status_code=403)
    mutating = request.method not in ("GET", "HEAD", "OPTIONS")
    if mutating and maintenance.on and not request.url.path.endswith("/apply"):
        return JSONResponse({"detail": "maintenance", "reason": maintenance.reason}, status_code=503)
    if mutating:
        maintenance.inflight += 1
    try:
        response = await call_next(request)
    finally:
        if mutating:
            maintenance.inflight -= 1
    # UI files are revalidated on every load (so an app update never mixes old scripts with a new backend);
    # API answers hold personal documentation and are never cached.
    if "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; frame-ancestors 'self'"
    )
    return response


@app.get("/api/v1/health")
async def health() -> dict:
    return {"status": "ok", "version": VERSION, "schema_version": app.state.schema_version}


app.include_router(router)
app.include_router(extra_router)
app.include_router(ops_router)


if FRONTEND_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets", check_dir=False), name="assets")

    # The UI files are fixed at build time. Look the request up in this list instead of building a path from it,
    # so a request can never reach a file outside the frontend folder.
    STATIC_FILES = {f.relative_to(FRONTEND_DIR).as_posix(): f for f in FRONTEND_DIR.rglob("*") if f.is_file()}

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        return FileResponse(STATIC_FILES.get(path, FRONTEND_DIR / "index.html"))
