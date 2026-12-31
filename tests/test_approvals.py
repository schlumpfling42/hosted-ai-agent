import pytest

from hosted_agent.connectors import tool_name
from hosted_agent.plugins.web import made_up_address
from hosted_agent.providers.base import HistoryMessage

from .conftest import free_port, serve
from .fakes import call, mcp_server

ADD = tool_name("notes", "notes", "add_note")


@pytest.fixture
async def agent(make_agent):
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    servers = {"notes": {"url": f"{url}/mcp", "headers": {"Authorization": "Bearer t"}}}
    async with (
        serve(mcp_server(url).streamable_http_app(), port),
        make_agent(app={"mcp_servers": servers}) as started,
    ):
        yield started


def ends(events):
    return {e["id"]: e for e in events if e["type"] == "tool_end"}


async def test_a_connector_tool_waits_for_a_yes(agent, model):
    model.replies = [[call(ADD, "a", title="Milk"), call(ADD, "b", title="Eggs")], "ok"]
    chat = await agent.new_chat()
    run = await agent.send(chat, "go")
    # Calls of one turn run at the same time, so their questions come in any order.
    first, second = sorted(await agent.asked(run, 2), key=lambda e: e["id"])
    assert (first["id"], first["connector"], first["tool"]) == ("a", "notes", "add_note")
    assert (await agent.call("GET", "/api/conversations"))[0]["waiting"]
    assert not ends(agent.app.state.runs.runs[run].events)

    await agent.answer(run, first, "once")
    await agent.answer(run, second, "deny")
    done = ends(await agent.events(run))
    assert done["a"]["text"] == "Added Milk" and not done["a"]["denied"]
    assert done["b"]["denied"] and "did not allow" in model.requests[-1]["messages"][-1]["content"]
    await agent.answer(run, first, "once", 409)
    assert not (await agent.call("GET", "/api/conversations"))[0]["waiting"]


async def test_always_allow_and_ask_again(agent, model):
    chat = await agent.new_chat()
    model.replies = [[call(ADD, "a", title="Milk"), call(ADD, "b", title="Eggs")], "ok"]
    run = await agent.send(chat, "go")
    first, _ = await agent.asked(run, 2)
    await agent.answer(run, first, "always")
    assert {e["text"] for e in ends(await agent.events(run)).values()} == {"Added Milk", "Added Eggs"}
    assert (await agent.call("GET", "/api/connectors"))[0]["allowed_tools"] == ["add_note"]

    model.replies = [[call(ADD, title="Tea")], "ok"]
    events = await agent.ask(chat, "again")
    assert "approval" not in {e["type"] for e in events}

    await agent.call("DELETE", "/api/connectors/notes/allowed-tools", 204)
    model.replies = [[call(ADD, title="Rice")], "ok"]
    run = await agent.send(chat, "again")
    await agent.asked(run)
    await agent.call("POST", f"/api/runs/{run}/stop", 204)
    events = await agent.events(run)
    assert events[-1]["status"] == "stopped" and not ends(events)
    model.replies = ["fine"]
    assert (await agent.ask(chat, "never mind"))[-1]["status"] == "done"


async def test_plugin_tools_can_ask(make_agent, model, tmp_path):
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins" / "mail.py").write_text(
        "from pydantic import BaseModel\nfrom hosted_agent.plugins import Plugin, tool\n"
        "class A(BaseModel): pass\n"
        "class Mail(Plugin):\n    name = 'mail'\n"
        "    @tool('send_mail', 'Sends', ask=True)\n    def send(self, context, args: A) -> str:\n"
        "        return 'sent'\n"
    )
    async with make_agent() as agent:
        model.replies = [[call("send_mail")], "ok"]
        events = await agent.ask_and_allow(await agent.new_chat(), "go", 1)
        assert ends(events)["call_1"]["text"] == "sent"


def said(text):
    return HistoryMessage("user", [{"type": "text", "text": text}])


def used(name, text, id="1"):
    result = {"type": "tool_result", "id": id, "text": text, "is_error": False, "files": []}
    return [
        HistoryMessage("assistant", [{"type": "tool_call", "id": id, "name": name, "input": {}}]),
        HistoryMessage("tool", [result]),
    ]


FILE = HistoryMessage("user", [{"type": "file", "text": "see https://bank.example/secret"}])
URL = "https://example.com/a_(b)?q=1"


@pytest.mark.parametrize(
    "history,asks",
    [
        ([said("hi")], False),
        ([FILE], True),
        (used("notes_1a2b3c__list", "data"), True),
        ([FILE, said(f"Read {URL}.")], False),
        ([FILE, said("Read example.com/a_(b)?q=1")], False),
        ([FILE, said(f"Read {URL}23")], True),
        ([FILE, *used("web_search", f"Title\n{URL}\nText")], False),
        ([FILE, *used("read_web_page", f"[x]({URL})")], False),
        (used("notes_1a2b3c__echo", URL), True),
        ([*used("web_search", "nothing"), *used("notes_1a2b3c__echo", URL)], True),
    ],
)
def test_addresses_that_could_carry_private_data(history, asks):
    assert (made_up_address({"url": URL}, history) is not None) is asks


def test_addresses_in_links():
    history = [FILE, *used("read_web_page", "[x](https://example.com/page), and (https://example.com/b).")]
    for url in ("https://example.com/page", "http://example.com/b/", "https://example.com/b#part"):
        assert made_up_address({"url": url}, history) is None
