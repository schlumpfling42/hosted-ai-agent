import asyncio
import base64
import hashlib
import io

import httpx2
import pytest
import yaml
from openpyxl import load_workbook

from hosted_agent import main
from hosted_agent.config import AppConfig, ModelConfig
from hosted_agent.providers.base import HistoryMessage
from hosted_agent.providers.openai import trim_history

from .fakes import call


def kinds(events):
    return [e["type"] for e in events]


async def test_chat_is_streamed_and_stored(agent, model):
    model.replies = ["Hello Rico", "Again"]
    chat = await agent.new_chat()
    events = await agent.ask(chat, "Hi there")
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Hello Rico"
    assert events[-1] | {"at": 0} == {"type": "done", "at": 0, "status": "done", "error": None}

    stored = await agent.call("GET", f"/api/conversations/{chat}")
    assert stored["title"] == "Hi there"
    assert stored["run_id"] is None
    assert [m["role"] for m in stored["messages"]] == ["user", "assistant"]

    await agent.ask(chat, "More")
    first, second = model.requests
    assert second["messages"][: len(first["messages"])] == first["messages"], "earlier turns must not change"


async def test_tools_run_and_generated_files_download(agent, model):
    rows = [["Item", "Cost"], ["Paper", 3], ["Total", "=SUM(B2:B2)"]]
    model.replies = [
        [
            call("create_spreadsheet", "a", filename="costs", sheets=[{"name": "Costs", "rows": rows}]),
            call("create_document", "b", filename="letter", format="pdf", content="# Hi\n\nGrüße **you**"),
        ],
        "Both are ready",
    ]
    chat = await agent.new_chat()
    events = await agent.ask(chat, "Make files")
    assert next(e for e in events if e["type"] == "tool_draft")["name"] == "create_spreadsheet"
    files = {f["name"]: f for e in events if e["type"] == "tool_end" for f in e["files"]}
    assert set(files) == {"costs.xlsx", "letter.pdf"}

    response = await agent.call("GET", f"/api/files/{files['costs.xlsx']['id']}/content")
    assert response.headers["content-disposition"].startswith("attachment")
    assert load_workbook(io.BytesIO(response.content))["Costs"]["A2"].value == "Paper"
    pdf = await agent.call("GET", f"/api/files/{files['letter.pdf']['id']}/content")
    assert pdf.content.startswith(b"%PDF")

    results = [m for m in model.requests[1]["messages"] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in results] == ["a", "b"]
    listed = await agent.call("GET", "/api/files")
    assert {f["origin"] for f in listed} == {"generated"}


async def test_uploads_reach_the_model_and_stay_in_their_chat(agent, model):
    notes = await agent.upload("../no tes.txt", "Zürich ".encode() * 10_000)
    assert "/" not in notes["name"]
    chat, other = await agent.new_chat(), await agent.new_chat()
    model.replies = [[call("read_file", file_id=notes["id"], offset=69_990)], "ok"]
    await agent.ask(chat, "Read it", (notes["id"],))
    user = model.requests[0]["messages"][1]["content"]
    assert "Zürich" in user and "offset 20000" in user
    assert model.requests[1]["messages"][-1]["content"] == ("Zürich " * 10_000)[69_990:]

    model.replies = [[call("read_file", file_id=notes["id"])], "ok"]
    events = await agent.ask(other, "Read a file from another chat")
    assert next(e for e in events if e["type"] == "tool_end")["is_error"]


async def test_upload_limits(make_agent):
    async with make_agent(max_upload_mb=1, max_storage_mb_per_user=2) as agent:
        await agent.call("POST", "/api/files", 413, params={"filename": "big"}, content=b"x" * 1_000_001)
        first = await agent.upload("a", b"x" * 1_000_000)
        await agent.upload("b", b"x" * 900_000)
        await agent.call("POST", "/api/files", 413, params={"filename": "c"}, content=b"x" * 200_000)
        await agent.call("DELETE", f"/api/files/{first['id']}", 204)
        await agent.upload("c", b"x" * 200_000)
        left = [p for p in agent.app.state.files.directory.rglob("*") if p.is_file() and p.suffix != ".txt"]
        assert len(left) == 2, "refused and deleted files must not stay on disk"


async def test_wrong_tool_calls_go_back_to_the_model(agent, model):
    model.replies = [
        [
            call("no_such_tool", "a"),
            call("read_file", "b", offset=-1),
            {"tool": "list_files", "id": "c", "arguments": "{oops"},
        ],
        "sorry",
    ]
    events = await agent.ask(await agent.new_chat(), "go")
    ends = {e["id"]: e for e in events if e["type"] == "tool_end"}
    assert all(ends[i]["is_error"] for i in "ab")
    assert "schema" in ends["b"]["text"]
    assert events[-1]["status"] == "done"


async def test_reconnect_stop_and_one_run_at_a_time(agent, model):
    model.hold.clear()
    model.replies = ["half and half", "next"]
    chat = await agent.new_chat()
    run = await agent.send(chat, "start")
    await agent.call("POST", f"/api/conversations/{chat}/messages", 409, json={"text": "too soon"})
    assert (await agent.call("GET", f"/api/conversations/{chat}"))["run_id"] == run

    async with agent.http.stream("GET", f"/api/runs/{run}/events") as response:
        async for line in response.aiter_lines():
            if line.startswith("data: "):
                break  # The browser goes away.
    await agent.call("POST", f"/api/runs/{run}/stop", 204)
    events = await agent.events(run)
    assert events[-1]["status"] == "stopped"
    assert await agent.events(run, **{"Last-Event-ID": "0"}) == events[1:]
    stored = await agent.call("GET", f"/api/conversations/{chat}")
    assert stored["messages"][-1]["blocks"] == [{"type": "text", "text": "half a"}]

    model.hold.set()
    assert (await agent.ask(chat, "go on"))[-1]["status"] == "done"


async def test_pressing_stop_twice(agent, model, monkeypatch):
    model.hold.clear()
    model.replies = ["half and half"]
    chat = await agent.new_chat()
    run = await agent.send(chat, "start")
    runs = agent.app.state.runs
    while "text" not in kinds(runs.runs[run].events):
        await asyncio.sleep(0.01)
    save, saving = runs.add_message, asyncio.Event()

    async def slowly(*args, **kwargs):
        saving.set()
        await asyncio.sleep(0.2)
        return await save(*args, **kwargs)

    monkeypatch.setattr(runs, "add_message", slowly)
    first = asyncio.create_task(agent.call("POST", f"/api/runs/{run}/stop", 204))
    await saving.wait()
    await agent.call("POST", f"/api/runs/{run}/stop", 204)
    await first
    assert not runs.active, "the second press must not interrupt the end of the run"
    assert (await agent.events(run))[-1]["status"] == "stopped"
    stored = await agent.call("GET", f"/api/conversations/{chat}")
    assert stored["messages"][-1]["blocks"] == [{"type": "text", "text": "half a"}]


async def test_stopping_during_a_tool_leaves_a_usable_chat(make_agent, model, tmp_path):
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins" / "slow.py").write_text(
        "import asyncio\nfrom pydantic import BaseModel\nfrom hosted_agent.plugins import Plugin, tool\n"
        "class A(BaseModel): pass\n"
        "class Slow(Plugin):\n    name = 'slow'\n"
        "    @tool('slow', 'Waits')\n    async def slow(self, context, args: A) -> str:\n"
        "        await asyncio.sleep(60)\n"
    )
    async with make_agent() as agent:
        model.replies = [[call("slow")], "fine"]
        chat = await agent.new_chat()
        run = await agent.send(chat, "wait")
        while "tool_start" not in kinds(agent.app.state.runs.runs[run].events):
            await asyncio.sleep(0.01)
        assert [c["running"] for c in await agent.call("GET", "/api/conversations")] == [True]
        await agent.call("POST", f"/api/runs/{run}/stop", 204)
        await agent.ask(chat, "and now?")
        roles = [m["role"] for m in model.requests[-1]["messages"]]
        assert roles == ["system", "user", "assistant", "tool", "user"]


async def test_example_plugin_and_restart(make_agent, model, tmp_path):
    (tmp_path / "plugins").mkdir()
    example = "examples/plugins/word_count.py"
    (tmp_path / "plugins" / "word_count.py").write_text(open(example).read())
    async with make_agent() as agent:
        file = await agent.upload("a.txt", b"one two three")
        model.replies = [[call("count_words", file_id=file["id"])], "done"]
        chat = await agent.new_chat()
        events = await agent.ask(chat, "count", (file["id"],))
        assert next(e for e in events if e["type"] == "tool_end")["text"] == "The file has 3 words."
    async with make_agent() as agent:
        assert len((await agent.call("GET", f"/api/conversations/{chat}"))["messages"]) == 4


async def test_model_errors_are_shown(agent, model):
    model.replies = [lambda request: 1 / 0]
    events = await agent.ask(await agent.new_chat(), "hi")
    assert events[-1]["status"] == "error"
    assert "model" in events[-1]["error"]


async def test_other_websites_cannot_make_changes(agent):
    headers = {"Origin": "https://evil.example"}
    await agent.call("POST", "/api/conversations", 403, json={}, headers=headers)
    page = await agent.http.get("/")
    assert "script-src 'self'" in page.headers["content-security-policy"]


async def test_users_cannot_see_each_other(make_agent, model):
    async with make_agent(allowed_emails="eve@example.com") as rico:
        from starlette.requests import Request

        from hosted_agent.auth import sign_in

        scope = {"type": "http", "headers": [], "app": rico.app, "method": "GET", "path": "/"}
        response = await sign_in(Request(scope), "google:eve", "eve@example.com", "Eve")
        cookie = response.headers["set-cookie"].partition(";")[0]
        model.replies = ["secret"]
        file = await rico.upload("a.txt", b"secret")
        chat = await rico.new_chat()
        run = await rico.send(chat, "hi")
        async with httpx2.AsyncClient(base_url=rico.http.base_url, headers={"Cookie": cookie}) as eve:
            assert (await eve.get("/api/me")).json()["email"] == "eve@example.com"
            assert (await eve.get("/api/conversations")).json() == []
            assert (await eve.get("/api/files")).json() == []
            for path in (f"conversations/{chat}", f"runs/{run}/events", f"files/{file['id']}/content"):
                assert (await eve.get(f"/api/{path}")).status_code == 404, path
            own = (await eve.post("/api/conversations", json={})).json()["id"]
            body = {"text": "x", "file_ids": [file["id"]]}
            assert (await eve.post(f"/api/conversations/{own}/messages", json=body)).status_code == 404
            assert (await eve.delete(f"/api/files/{file['id']}")).status_code == 404
            session = (await rico.call("GET", "/api/login-sessions"))[0]["id"]
            await eve.delete(f"/api/login-sessions/{session}")
        await rico.call("GET", "/api/me")
        await rico.events(run)


@pytest.mark.parametrize("limit,kept", [(None, 4), (1000, 4), (30, 2), (1, 2)])
def test_trim_history(limit, kept):
    text = [{"type": "text", "text": "x" * 40}]
    history = [HistoryMessage(r, text) for r in ("user", "assistant", "user", "assistant")]
    trimmed = trim_history(history, limit)
    assert len(trimmed) == kept and trimmed[0].role == "user"


async def test_web_ui(make_agent, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "STATIC", tmp_path)
    async with make_agent() as agent:
        assert (await agent.http.get("/")).status_code == 503

    (tmp_path / "_app/immutable").mkdir(parents=True)
    (tmp_path / "_app/immutable/start.js").write_text("start()")
    (tmp_path / "index.html").write_text("<script>go()</script>")
    async with make_agent() as agent:
        for path in ("/", "/chat/abc", "/connectors?error=connector_failed"):
            page = await agent.http.get(path)
            assert (page.status_code, page.text) == (200, "<script>go()</script>")
            assert page.headers["cache-control"] == "no-cache"
        digest = base64.b64encode(hashlib.sha256(b"go()").digest()).decode()
        assert f"'sha256-{digest}'" in page.headers["content-security-policy"]
        script = await agent.http.get("/_app/immutable/start.js")
        assert "immutable" in script.headers["cache-control"]
        for path in ("/_app/immutable/old.js", "/api/nothing", "/auth/nothing"):
            assert (await agent.http.get(path)).status_code == 404
        assert (await agent.http.get("/..%2fpyproject.toml")).text == "<script>go()</script>"


def test_model_from_the_environment(monkeypatch):
    monkeypatch.delenv("MODEL_NAME", raising=False)
    with pytest.raises(ValueError, match="MODEL_NAME"):
        AppConfig()
    monkeypatch.setenv("MODEL_NAME", "hf:org/some-model.gguf")
    monkeypatch.setenv("MODEL_BASE_URL", "https://models.example.com/v1")
    model = AppConfig().model("default")
    assert (model.provider, model.model) == ("openai", "hf:org/some-model.gguf")
    assert model.effort is None
    monkeypatch.setenv("MODEL_EFFORT", "low")
    assert AppConfig().model("default").effort == "low"


@pytest.mark.parametrize("written,sent", [("low", "low"), ("off", "off"), ("", None), (None, None)])
async def test_effort_reaches_the_model(make_agent, model, written, sent):
    raw = "{id: a, provider: openai, model: fake, base_url: %s/v1%s}"
    raw = raw % (model.url, "" if written is None else f", effort: {written}")
    model.replies = ["Hello"]
    async with make_agent(app={"models": [yaml.safe_load(raw)]}) as agent:
        await agent.ask(await agent.new_chat(), "Hi")
    assert model.requests[0].get("reasoning_effort") == sent
    assert ("reasoning_effort" in model.requests[0]) == bool(sent)


def test_effort_is_checked():
    shared = {"id": "a", "model": "a"}
    with pytest.raises(ValueError, match="effort"):
        ModelConfig(**shared, provider="openai", effort="lots")
    with pytest.raises(ValueError, match="lowest effort"):
        ModelConfig(**shared, provider="anthropic", effort="off")
