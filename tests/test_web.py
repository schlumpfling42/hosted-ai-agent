import httpx2
import pytest
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

from hosted_agent.plugins import ToolError
from hosted_agent.plugins.web import ReadPage, Search, WebPlugin

from .conftest import free_port, serve
from .fakes import call

ARTICLE = "<nav>Menu</nav><article><h1>Fado</h1><p>" + "Fado is sung in Lisbon. " * 1000 + "</p></article>"


class FakeSearXNG:
    def __init__(self) -> None:
        self.queries = []
        self.answer = {
            "results": [
                {
                    "title": "Fado",
                    "url": "https://example.com/fado",
                    "content": "Songs  from\nLisbon",
                    "publishedDate": "2026-12-01T00:00:00",
                }
            ]
        }
        self.app = Starlette(routes=[Route("/search", self.search)])

    async def search(self, request):
        self.queries.append(dict(request.query_params))
        return JSONResponse(self.answer)


@pytest.fixture
async def searxng():
    fake = FakeSearXNG()
    async with serve(fake.app, free_port()) as url:
        fake.url = url
        yield fake


async def test_the_agent_searches(make_agent, model, searxng):
    async with make_agent(app={"plugins": {"web": {"searxng_url": searxng.url}}}) as agent:
        model.replies = [[call("web_search", query="fado", time_range="month")], "Songs."]
        events = await agent.ask(await agent.new_chat(), "What is fado?")
    result = next(e for e in events if e["type"] == "tool_end")
    assert result["text"] == "Fado (2026-12-01)\nhttps://example.com/fado\nSongs from Lisbon"
    assert searxng.queries[0] | {"q": "fado", "format": "json", "time_range": "month"} == searxng.queries[0]


async def test_no_search_without_an_address(make_agent, model, monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    model.replies = ["Hello."]
    async with make_agent() as agent:
        await agent.ask(await agent.new_chat(), "Hello")
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "create_document" in offered and "web_search" not in offered


async def test_search_failures_are_explained(searxng):
    plugin = WebPlugin({"searxng_url": searxng.url})
    await plugin.startup()
    searxng.answer = {"results": [], "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]}
    with pytest.raises(ToolError, match=r"duckduckgo \(CAPTCHA\)"):
        await plugin.web_search(None, Search(query="x"))
    plugin.url = "http://127.0.0.1:1"
    with pytest.raises(ToolError, match="can't be reached"):
        await plugin.web_search(None, Search(query="x"))
    await plugin.shutdown()


async def test_reading_pages(monkeypatch):
    app = Starlette(routes=[Route("/fado", lambda request: HTMLResponse(ARTICLE))])
    monkeypatch.setattr(WebPlugin, "page_transport", lambda self: httpx2.ASGITransport(app=app))
    plugin = WebPlugin({"searxng_url": "http://unused"})
    await plugin.startup()
    first = await plugin.read_web_page(None, ReadPage(url="http://example.com/fado"))
    assert first.startswith("# Fado") and "Menu" not in first
    assert "[Continues. Next offset: 15000 of" in first
    rest = await plugin.read_web_page(None, ReadPage(url="https://example.com/fado", offset=15000))
    assert "Continues" not in rest
    with pytest.raises(ToolError, match="404"):
        await plugin.read_web_page(None, ReadPage(url="https://example.com/none"))
    await plugin.shutdown()


@pytest.mark.parametrize(
    "url", ["https://127.0.0.1/", "https://localhost/", "https://192.168.1.1/", "file:///etc"]
)
async def test_private_addresses_are_refused(url):
    plugin = WebPlugin({"searxng_url": "http://unused"})
    await plugin.startup()
    with pytest.raises(ToolError, match="public internet|full address"):
        await plugin.read_web_page(None, ReadPage(url=url))
    await plugin.shutdown()


async def test_redirects_to_private_addresses_are_refused(monkeypatch):
    app = Starlette(routes=[Route("/", lambda request: RedirectResponse("https://10.0.0.1/admin"))])

    class Transport(httpx2.AsyncBaseTransport):
        def __init__(self):
            self.fake, self.real = httpx2.ASGITransport(app=app), original(None)

        async def handle_async_request(self, request):
            transport = self.fake if request.url.host == "example.com" else self.real
            return await transport.handle_async_request(request)

    original = WebPlugin.page_transport
    monkeypatch.setattr(WebPlugin, "page_transport", lambda self: Transport())
    plugin = WebPlugin({"searxng_url": "http://unused"})
    await plugin.startup()
    with pytest.raises(ToolError, match="not on the public internet"):
        await plugin.read_web_page(None, ReadPage(url="https://example.com/"))
    await plugin.shutdown()
