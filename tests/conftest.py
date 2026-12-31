"""Everything here talks over real HTTP on localhost, to small stand-ins for the outside services."""

import asyncio
import contextlib
import json
import os
import socket
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
import uvicorn
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from hosted_agent.config import AppConfig, ModelConfig, Settings
from hosted_agent.main import create_app

from .fakes import FakeOpenAI


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def serve(app, port: int) -> AsyncIterator[str]:
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=2)
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            task.result()
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


class Agent:
    """A signed-in browser."""

    def __init__(self, http: httpx2.AsyncClient, app) -> None:
        self.http = http
        self.app = app

    async def call(self, method: str, path: str, status: int = 200, **kwargs):
        response = await self.http.request(method, path, **kwargs)
        assert response.status_code == status, response.text
        return (
            response.json() if response.content and "json" in response.headers["content-type"] else response
        )

    async def new_chat(self, **body) -> str:
        return (await self.call("POST", "/api/conversations", 201, json=body))["id"]

    async def send(self, chat: str, text: str, files: tuple[str, ...] = ()) -> str:
        body = {"text": text, "file_ids": list(files)}
        return (await self.call("POST", f"/api/conversations/{chat}/messages", 202, json=body))["run_id"]

    async def events(self, run: str, **headers) -> list[dict]:
        events = []
        async with self.http.stream("GET", f"/api/runs/{run}/events", headers=headers) as response:
            assert response.status_code == 200
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
        return events

    async def ask(self, chat: str, text: str, files: tuple[str, ...] = ()) -> list[dict]:
        return await self.events(await self.send(chat, text, files))

    async def asked(self, run: str, count: int = 1, kind: str = "approval") -> list[dict]:
        """Wait until the agent has asked for permission, or a question, this many times."""
        events = self.app.state.runs.runs[run].events
        async with asyncio.timeout(10):
            while len(found := [e for e in events if e["type"] == kind]) < count:
                await asyncio.sleep(0.01)
        return found

    async def answer(self, run: str, approval: dict, decision: str, status: int = 204) -> None:
        path = f"/api/runs/{run}/approvals/{approval['approval_id']}"
        await self.call("POST", path, status, json={"decision": decision})

    async def ask_and_allow(self, chat: str, text: str, count: int) -> list[dict]:
        """Say yes to each of the agent's questions."""
        run = await self.send(chat, text)
        for approval in await self.asked(run, count):
            await self.answer(run, approval, "once")
        return await self.events(run)

    async def upload(self, name: str, data: bytes) -> dict:
        return await self.call("POST", "/api/files", 201, params={"filename": name}, content=data)


@pytest.fixture
async def model():
    fake = FakeOpenAI()
    async with serve(fake.app, free_port()) as url:
        fake.url = url
        yield fake


@pytest.fixture
async def database_url() -> str:
    """Empty for SQLite, or the PostgreSQL in TEST_DATABASE_URL, which starts out empty for each test."""
    url = os.environ.get("TEST_DATABASE_URL", "")
    if url:
        engine = create_async_engine(url)
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
        await engine.dispose()
    return url


@pytest.fixture
def make_agent(tmp_path: Path, model: FakeOpenAI, database_url: str):
    """Starts the service, and signs in as each email address."""

    @contextlib.asynccontextmanager
    async def start(*, app: dict | None = None, sign_in: bool = True, port: int | None = None, **settings):
        port = port or free_port()
        values = {
            "secret_key": "k" * 40,
            "base_url": f"http://127.0.0.1:{port}",
            "dev_login_email": "rico@example.com" if sign_in else "",
            "data_dir": tmp_path / "data",
            "database_url": database_url,
            "plugins_dir": tmp_path / "plugins",
            "allow_private_user_connectors": True,
            **settings,
        }
        config = Settings(_env_file=None, **values)
        default = ModelConfig(
            id="fake", provider="openai", model="fake", base_url=f"{model.url}/v1", vision=True
        )
        config.__dict__["app"] = AppConfig.model_validate({"models": [default], **(app or {})})
        service = create_app(config)
        async with serve(service, port) as url, httpx2.AsyncClient(base_url=url, timeout=20) as http:
            if sign_in:
                assert (await http.get("/auth/login")).status_code == 303
            yield Agent(http, service)

    return start


@pytest.fixture
async def agent(make_agent):
    async with make_agent() as started:
        yield started
