import sys

import httpx2
import pytest

from hosted_agent import main
from hosted_agent.connectors import tool_name
from hosted_agent.network import PublicOnlyTransport, is_public

from .conftest import free_port, serve
from .fakes import FakeOAuth, call, mcp_server


@pytest.fixture
async def notes():
    """An MCP server that needs a sign-in."""
    port, oauth = free_port(), FakeOAuth()
    url = f"http://127.0.0.1:{port}"
    async with serve(mcp_server(url, oauth).streamable_http_app(), port):
        oauth.mcp = f"{url}/mcp"
        yield oauth


async def add(agent, url, label="Notes"):
    return (await agent.call("POST", "/api/connectors", 201, json={"label": label, "url": url}))["id"]


async def test_connector_with_oauth(agent, model, notes):
    connector = await add(agent, notes.mcp)
    chat = await agent.new_chat()
    model.replies = ["Sign in first"]
    events = await agent.ask(chat, "hi")
    notice = next(e for e in events if e["type"] == "connector")
    assert notice["kind"] == "sign_in" and notice["connector_id"] == connector
    assert events[-1]["status"] == "done", "a connector that fails must not stop the chat"

    url = (await agent.call("POST", f"/api/connectors/{connector}/sign-in"))["url"]
    async with httpx2.AsyncClient() as browser:
        back = (await browser.get(url)).headers["location"]
        assert "/api/connectors/oauth/personal/" in back
        assert (await browser.get(back)).status_code == 401, "only the signed-in user may finish"
    assert (await agent.http.get(back)).headers["location"] == "/connectors"
    assert (await agent.call("GET", "/api/connectors"))[0]["status"] == "signed_in"

    name = tool_name(connector, "Notes", "add_note")
    model.replies = [
        [call(name, "a", title="Milk"), call(tool_name(connector, "Notes", "broken"), "b")],
        "ok",
    ]
    events = await agent.ask_and_allow(chat, "add a note", 2)
    ends = {e["id"]: e for e in events if e["type"] == "tool_end"}
    assert ends["a"]["text"] == "Added Milk"
    assert ends["b"]["is_error"]

    stored = b"".join(p.read_bytes() for p in (agent.app.state.settings.data_dir / "oauth").iterdir())
    assert not any(token.encode() in stored for token in notes.tokens), "tokens must be encrypted"

    notes.tokens.clear()  # The access token stops working, so it has to be refreshed.
    model.replies = [[call(name, title="Eggs")], "ok"]
    events = await agent.ask_and_allow(chat, "another", 1)
    assert next(e for e in events if e["type"] == "tool_end")["text"] == "Added Eggs"

    await agent.call("DELETE", f"/api/connectors/{connector}", 204)
    assert await agent.call("GET", "/api/connectors") == []


async def test_running_under_a_path(make_agent, model, notes, monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text('<link href="/agent/manifest.webmanifest" />')
    monkeypatch.setattr(main, "STATIC", tmp_path)
    with pytest.raises(ValueError, match="Build it again"):
        async with make_agent():
            pass

    port = free_port()
    url = f"http://127.0.0.1:{port}"
    async with make_agent(
        port=port, base_url=f"{url}/agent/", sign_in=False, dev_login_email="a@b.c"
    ) as agent:
        assert (await agent.http.get("/healthz")).status_code == 200
        assert (await agent.http.get("/agent")).headers["location"] == "/agent/"
        response = await agent.http.get("/agent/auth/login")
        assert response.headers["location"] == "/agent/"
        assert "path=/agent;" in response.headers["set-cookie"].lower()
        assert (await agent.http.get("/agent/chat/x")).text.startswith("<link")
        assert (await agent.http.get("/agent/api/nothing")).status_code == 404

        agent.http.base_url = f"{url}/agent"
        agent.http.headers["Origin"] = url
        connector = await add(agent, notes.mcp)
        sign_in = (await agent.call("POST", f"/api/connectors/{connector}/sign-in"))["url"]
        async with httpx2.AsyncClient() as browser:
            back = (await browser.get(sign_in)).headers["location"]
        assert back.startswith(f"{url}/agent/api/connectors/oauth/")
        assert (await agent.http.get(back)).headers["location"] == "/agent/connectors"
        assert (await agent.call("GET", "/api/connectors"))[0]["status"] == "signed_in"
        await agent.call("POST", "/auth/logout", 204)
        await agent.call("GET", "/api/me", 401)


async def test_shared_connectors_and_switching_off(make_agent, model):
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    script = "from tests.fakes import mcp_server; mcp_server('').run()"
    servers = {
        "web": {"url": f"{url}/mcp", "headers": {"Authorization": "Bearer t"}},
        "local": {"command": sys.executable, "args": ["-c", script], "env": {"PYTHONPATH": "."}},
        "down": {"url": f"http://127.0.0.1:{free_port()}/mcp"},
    }
    async with (
        serve(mcp_server(url).streamable_http_app(), port),
        make_agent(app={"mcp_servers": servers}) as agent,
    ):
        model.replies = [
            [call(tool_name(c, c, "add_note"), c, title=c) for c in ("web", "local")],
            "ok",
            "ok",
        ]
        chat = await agent.new_chat()
        events = await agent.ask_and_allow(chat, "go", 2)
        assert {e["text"] for e in events if e["type"] == "tool_end"} == {"Added web", "Added local"}
        assert [e["connector_id"] for e in events if e["type"] == "connector"] == ["down"]

        await agent.call("DELETE", "/api/connectors/web", 403)
        for name in servers:
            await agent.call("PATCH", f"/api/connectors/{name}", 204, json={"enabled": False})
        events = await agent.ask(chat, "go")
        assert "connector" not in {e["type"] for e in events}
        assert not [t for t in model.requests[-1]["tools"] if "__" in t["function"]["name"]]


async def test_personal_connectors_cannot_reach_private_addresses(make_agent, model, notes):
    async with make_agent(allow_private_user_connectors=False) as agent:
        await agent.call("POST", "/api/connectors", 422, json={"label": "x", "url": notes.mcp})
        connector = await add(agent, "https://localhost:9/mcp")
        response = await agent.call("POST", f"/api/connectors/{connector}/sign-in", 502)
        assert "detail" in response
        model.replies = ["ok"]
        events = await agent.ask(await agent.new_chat(), "go")
        assert "not on the public internet" in next(e for e in events if e["type"] == "connector")["message"]


async def test_transport_pins_the_checked_address(monkeypatch):
    seen = []

    async def handle(self, request):
        seen.append(request)
        return httpx2.Response(200)

    async def resolve(*_args, **_kwargs):
        return "93.184.215.14"

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", handle)
    monkeypatch.setattr("hosted_agent.network.public_address", resolve)
    async with httpx2.AsyncClient(transport=PublicOnlyTransport()) as http:
        await http.get("https://example.com/a")
    assert seen[0].url.host == "93.184.215.14"
    assert seen[0].headers["host"] == "example.com"
    assert seen[0].extensions["sni_hostname"] == "example.com"


@pytest.mark.parametrize(
    "address,public",
    [
        ("93.184.215.14", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("::ffff:10.0.0.1", False),
        ("64:ff9b::a00:1", False),
        ("fe80::1%eth0", False),
        ("fd00::1", False),
        ("2606:2800:21f:cb07:6820:80da:af6b:8b2c", True),
    ],
)
def test_is_public(address, public):
    assert is_public(address) is public


def test_tool_names_are_valid_and_distinct():
    names = [tool_name("a", "Ünï cödé " * 9, "x" * 90 + s) for s in "12"] + [tool_name("b", "", "x.y")]
    assert len(set(names)) == 3
    assert all(len(n) <= 64 and n.replace("_", "").replace("-", "").isalnum() and n.isascii() for n in names)
