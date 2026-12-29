"""Puts the service together. Start it with: uvicorn hosted_agent.main:create_app --factory"""

import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.sessions import SessionMiddleware

from . import api, auth
from .config import Settings
from .connectors import ConnectorService
from .db import Database
from .files import FileService
from .plugins.loader import collect_tools, load_plugins
from .runs import RunService

STATIC = Path(__file__).parent / "static"
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class BrowserGuard:
    """Rejects changes that another website asks the browser to make, and adds security headers."""

    def __init__(self, app: Any, origin: str) -> None:
        self.app = app
        self.origin = origin

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        origin = Headers(scope=scope).get("origin")
        if scope["method"] not in ("GET", "HEAD", "OPTIONS") and origin not in (None, self.origin):
            response = JSONResponse({"detail": f"Open this service at {self.origin}"}, 403)
            return await response(scope, receive, send)

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = settings or Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)

    db = Database(settings.database_url)
    files = FileService(
        db,
        settings.data_dir / "files",
        settings.max_upload_mb * 1_000_000,
        settings.max_storage_mb_per_user * 1_000_000,
    )
    plugins = load_plugins(settings.plugins_dir, settings.app.plugins)
    connectors = ConnectorService(db, settings)
    runs = RunService(db, settings, files, connectors, collect_tools(plugins))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await db.migrate()
        started = []
        try:
            for plugin in plugins:
                await plugin.startup()
                started.append(plugin)
            yield
        finally:
            await runs.close()
            for plugin in reversed(started):
                await plugin.shutdown()
            await db.close()

    app = FastAPI(title="Hosted AI agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    state = app.state
    state.settings, state.db, state.files, state.plugins = settings, db, files, plugins
    state.connectors, state.runs, state.google = connectors, runs, auth.google_client(settings)

    # Holds only the state of a Google sign-in that is under way. Login sessions are in the database.
    app.add_middleware(
        SessionMiddleware,
        secret_key=hashlib.sha256(b"google-sign-in:" + settings.secret_key.encode()).hexdigest(),
        session_cookie="agent_oauth",
        max_age=600,
        https_only=settings.secure_cookies,
    )
    app.add_middleware(BrowserGuard, origin=settings.base_url)
    app.include_router(auth.router)
    app.include_router(api.router)

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC))
    return app
