import pytest

from hosted_agent.config import Settings
from hosted_agent.copy_database import copy
from hosted_agent.db import Database
from hosted_agent.main import check_moved

from .fakes import call


async def test_unusual_characters_are_stored(agent, model):
    chat = await agent.new_chat()
    model.replies = [[call("no_such_tool", text="a\0b 😀")], "nul \0 and 😀"]
    assert (await agent.ask(chat, "hi\0 😀"))[-1]["status"] == "done"
    stored = await agent.call("GET", f"/api/conversations/{chat}")
    assert stored["title"] == "hi 😀"
    assert stored["messages"][-1]["blocks"][0]["text"] == "nul \0 and 😀"


async def test_moving_from_sqlite(make_agent, model, database_url, tmp_path):
    if not database_url:
        with pytest.raises(ValueError, match="still points to SQLite"):
            (tmp_path / "agent.db").touch()
            await copy(tmp_path / "agent.db", "sqlite+aiosqlite:///x")
        pytest.skip("needs TEST_DATABASE_URL")

    async with make_agent(database_url="") as agent:
        file = await agent.upload("a.txt", b"hello")
        chat = await agent.new_chat()
        model.replies = ["First answer"]
        await agent.ask(chat, "Hi", (file["id"],))
        await agent.call(
            "POST", "/api/connectors", 201, json={"label": "x", "url": "https://example.com/mcp"}
        )
        cookies = dict(agent.http.cookies)
        before = [await agent.call("GET", p) for p in (f"/api/conversations/{chat}", "/api/files", "/api/me")]

    source = tmp_path / "data" / "agent.db"
    empty = Database(database_url)
    await empty.migrate()
    settings = Settings(_env_file=None, secret_key="k" * 40, data_dir=source.parent)
    with pytest.raises(RuntimeError, match="copy_database"):
        await check_moved(empty, settings)
    await empty.close()
    original = source.read_bytes()
    counts = await copy(source, database_url)
    assert (counts["users"], counts["messages"], counts["user_connectors"]) == (1, 2, 1)
    assert source.read_bytes() == original
    with pytest.raises(ValueError, match="already has data"):
        await copy(source, database_url)

    async with make_agent(sign_in=False, dev_login_email="rico@example.com") as agent:
        agent.http.cookies.update(cookies)
        after = [await agent.call("GET", p) for p in (f"/api/conversations/{chat}", "/api/files", "/api/me")]
        assert after == before, "people stay signed in and see the same"
        assert (await agent.call("GET", f"/api/files/{file['id']}/content")).content == b"hello"
        model.replies = ["Second answer"]
        assert (await agent.ask(chat, "More"))[-1]["status"] == "done"
