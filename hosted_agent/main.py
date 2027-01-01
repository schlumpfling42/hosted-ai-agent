"""Puts the service together. Start it with: uvicorn hosted_agent.main:create_app --factory"""

import base64
import hashlib
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import api, auth
from .accounts import PluginAccounts
from .config import Settings
from .connectors import ConnectorService
from .db import Database, User
from .files import FileService
from .notes import NoteService, NotesPlugin
from .notifications import NotificationService
from .plugins.loader import collect_tools, load_plugins
from .runs import RunService
from .schedules import SchedulePlugin, ScheduleService
from .speech import SpeechService

# The build of frontend/. Git does not hold it.
STATIC = Path(__file__).parent / "static"


def security_headers(static: Path) -> dict[str, str]:
    scripts = "script-src 'self'"
    with suppress(FileNotFoundError):
        # SvelteKit starts the app from a script inside the page. Its hash allows that script and no other.
        page = (static / "index.html").read_text("utf-8")
        for script in re.findall(r"<script>(.*?)</script>", page, re.DOTALL):
            digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
            scripts += f" 'sha256-{digest}'"
    return {
        "Content-Security-Policy": f"default-src 'none'; {scripts}; style-src 'self'; "
        # SvelteKit hides its screen reader announcements with a style attribute.
        "style-src-attr 'unsafe-inline'; img-src 'self' blob:; font-src 'self'; "
        "connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


class WebPages(StaticFiles):
    """Serves the web UI. The page itself knows its routes, so every other address gets index.html."""

    async def get_response(self, path: str, scope: Any) -> Response:
        parts = Path(path).parts
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or parts[:1] in (("api",), ("auth",), ("_app",)):
                raise
            if not (STATIC / "index.html").exists():
                return PlainTextResponse("The web UI is not built yet. See the README.", 503)
            response = await super().get_response("index.html", scope)
        # Names in _app/immutable change with their content. Everything else is checked on every visit.
        immutable = parts[:2] == ("_app", "immutable")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-cache"
        return response


class BasePath:
    """Lets the service run under a path. A proxy passes the path on, and Starlette then skips it."""

    def __init__(self, app: Any, path: str) -> None:
        self.app = app
        self.path = path

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and self.path:
            if scope["path"] == self.path:
                return await RedirectResponse(f"{self.path}/", 308)(scope, receive, send)
            if scope["path"].startswith(f"{self.path}/"):
                scope = {**scope, "root_path": self.path}
        await self.app(scope, receive, send)


def check_build(static: Path, base_path: str) -> None:
    """The web UI has the path built in, so say so if it was built for another one."""
    with suppress(FileNotFoundError):
        page = (static / "index.html").read_text("utf-8")
        found = re.search(r'href="([^"]*)/manifest\.webmanifest"', page)
        if found and found[1] != base_path:
            raise ValueError(
                f"The web UI was built for the path {found[1] or '/'!r}, but BASE_URL has "
                f"{base_path or '/'!r}. Build it again."
            )


class BrowserGuard:
    """Rejects changes that another website asks the browser to make, and adds security headers."""

    def __init__(self, app: Any, origin: str) -> None:
        self.app = app
        self.origin = origin
        self.headers = security_headers(STATIC)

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
                for name, value in self.headers.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def check_moved(db: Database, settings: Settings) -> None:
    """Don't start empty while the old database still waits to be copied. It would look like data loss."""
    if db.engine.dialect.name == "sqlite" or not settings.sqlite_file.exists():
        return
    async with db.session() as session:
        if not await session.scalar(select(func.count()).select_from(User)):
            raise RuntimeError(
                f"The database in DATABASE_URL is empty, but {settings.sqlite_file} has data. Copy it with "
                "'python -m hosted_agent.copy_database', or rename that file to start afresh."
            )


def create_app(settings: Settings | None = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = settings or Settings()
    check_build(STATIC, settings.base_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)

    db = Database(settings.database_url)
    files = FileService(
        db,
        settings.data_dir / "files",
        settings.max_upload_mb * 1_000_000,
        settings.max_storage_mb_per_user * 1_000_000,
    )
    plugins = load_plugins(settings.plugins_dir, settings.app.plugins)
    accounts = PluginAccounts(db, settings, plugins)
    connectors = ConnectorService(db, settings, accounts)
    schedules = ScheduleService(db, settings, files)
    notes = NoteService(files)
    tools = collect_tools([*plugins, SchedulePlugin(schedules), NotesPlugin(notes)])
    notifications = NotificationService(db, settings)
    runs = RunService(db, settings, files, connectors, tools, notifications)
    speech = SpeechService(settings, accounts.spoken_names)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await db.migrate()
        await check_moved(db, settings)
        started = []
        try:
            for plugin in plugins:
                await plugin.startup()
                started.append(plugin)
            schedules.start(runs)
            yield
        finally:
            await schedules.close()
            await runs.close()
            await notifications.close()
            for plugin in reversed(started):
                await plugin.shutdown()
            await speech.close()
            await db.close()

    app = FastAPI(title="Hosted AI agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    state = app.state
    state.settings, state.db, state.files, state.plugins = settings, db, files, plugins
    state.connectors, state.runs, state.google = connectors, runs, auth.google_client(settings)
    state.speech, state.schedules, state.notifications = speech, schedules, notifications
    state.notes = notes

    # Holds only the state of a Google sign-in that is under way. Login sessions are in the database.
    app.add_middleware(
        SessionMiddleware,
        secret_key=hashlib.sha256(b"google-sign-in:" + settings.secret_key.encode()).hexdigest(),
        session_cookie="agent_oauth",
        max_age=600,
        path=settings.base_path or "/",
        https_only=settings.secure_cookies,
    )
    app.add_middleware(BrowserGuard, origin=settings.origin)
    app.add_middleware(BasePath, path=settings.base_path)
    app.include_router(auth.router)
    app.include_router(api.router)

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.mount("/", WebPages(directory=STATIC, check_dir=False))
    return app
