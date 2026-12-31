"""Connectors that behave like Google's own MCP servers for Gmail and Calendar."""

from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from hosted_agent.config import McpServerConfig
from hosted_agent.connectors import tool_name
from hosted_agent.db import now
from hosted_agent.schedules import local_time

from .conftest import free_port, serve
from .fakes import FakeOAuth, call, mcp_server

EVENT = {"eventId": {"type": "string"}}
TOOLS = {
    "list_events": {"startTime": {"type": "string"}},
    "get_event": EVENT,
    "delete_event": {**EVENT, "colorId": {"$ref": "#/$defs/Color"}, "note": {"$ref": "#/$defs/Note"}},
    "trash_everything": {},
}
CHOICES = ["ALLOW_ONCE", "ALLOW_TOOL_ALWAYS", "DENY_ONCE"]


class FakeCalendar:
    """Speaks the protocol as https://developers.google.com/workspace/guides/mcp-elicitation describes it."""

    def __init__(self) -> None:
        self.app = Starlette(routes=[Route("/mcp", self.answer, methods=["POST"])])
        self.deleted, self.choices, self.looked_up = [], [], []
        self.signed_in, self.has_events, self.form = True, True, {"type": "string", "enum": CHOICES}

    async def answer(self, request):
        message = await request.json()
        params, method = message.get("params", {}), message["method"]
        if method == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}, "ttlMs": 0}
            result |= {"cacheScope": "public", "_meta": {}}
        elif method == "tools/list":
            definitions = {"Color": {"type": "string"}, "Note": {"$ref": "#/$defs/Text"}}
            definitions["Text"] = {"type": "string"}
            result = {"cacheScope": "public", "ttlMs": 0, "tools": []}
            for name, properties in TOOLS.items():
                schema = {"type": "object", "properties": properties, "$defs": definitions}
                result["tools"].append({"name": name, "description": name, "inputSchema": schema})
        elif not self.signed_in:
            return Response(status_code=401)
        else:
            result = self.use(params)
        return JSONResponse(
            {"jsonrpc": "2.0", "id": message["id"], "result": {"resultType": "complete", **result}}
        )

    def use(self, params):
        def text(value, **more):
            return {"content": [{"type": "text", "text": value}], "isError": False, **more}

        if params["name"] == "get_event":
            self.looked_up.append(params["arguments"])
            if not self.has_events:
                return text("Not found", isError=True)
            return text('{"summary": "Dentist", "start": {"dateTime": "2027-01-04T10:00"}, "secret": "x"}')
        if params["name"] != "delete_event":
            return text("nothing planned")
        if "elicitation" not in params["_meta"]["io.modelcontextprotocol/clientCapabilities"]:
            raise AssertionError("Google refuses clients that can't ask the user")
        if not (answer := params.get("inputResponses")):
            schema = {"type": "object", "properties": {"approval_choice": self.form}}
            ask = {"mode": "form", "message": "Tell **guests**?", "requestedSchema": schema}
            request = {"method": "elicitation/create", "params": ask}
            return {
                "resultType": "input_required",
                "inputRequests": {"approval_choice": request},
                "requestState": "s1",
            }
        assert params["requestState"] == "s1"
        answer = answer["approval_choice"]
        self.choices.append(answer.get("content") or answer["action"])
        if answer["action"] != "accept":
            return text("UserDeniedAction", isError=True)
        self.deleted.append(params["arguments"])
        return text("deleted")


@pytest.fixture
async def calendar():
    fake = FakeCalendar()
    async with serve(fake.app, free_port()) as url:
        fake.url = f"{url}/mcp"
        yield fake


def settings(fake, **more) -> dict:
    server = {
        "url": fake.url,
        "headers": {"Authorization": "Bearer t"},
        "free_tools": ["list_events"],
        "ask_tools": ["delete_event"],
        "preview": {"delete_event": {"tool": "get_event", "show": ["summary", "start"]}},
        "hide_arguments": ["colorId"],
        **more,
    }
    return {"mcp_servers": {"calendar": server}}


LIST, DELETE = (tool_name("calendar", "calendar", name) for name in ("list_events", "delete_event"))


async def test_reading_is_free_and_other_tools_are_left_out(make_agent, model, calendar):
    async with make_agent(app=settings(calendar)) as agent:
        model.replies = [[call(LIST)], "ok"]
        events = await agent.ask(await agent.new_chat(), "what's on?")
    assert "approval" not in {e["type"] for e in events}
    assert next(e for e in events if e["type"] == "tool_end")["text"] == "nothing planned"
    offered = {t["function"]["name"]: t["function"]["parameters"] for t in model.requests[0]["tools"]}
    assert {n for n in offered if "__" in n} == {LIST, DELETE}
    assert set(offered[DELETE]["properties"]) == {"eventId", "note"}
    assert set(offered[DELETE]["$defs"]) == {"Note", "Text"}


async def test_every_change_needs_a_yes(make_agent, model, calendar):
    async with make_agent(app=settings(calendar)) as agent:
        chat = await agent.new_chat()
        for round in (1, 2):
            model.replies = [[call(DELETE, eventId="e1")], "ok"]
            run = await agent.send(chat, "cancel the dentist")
            [ours] = await agent.asked(run)
            assert (
                "Dentist" in ours["note"] and "2027-01-04T10:00" in ours["note"] and "x" not in ours["note"]
            )
            assert ours["always"] is False
            assert len(calendar.deleted) == round - 1
            await agent.answer(run, ours, "always")  # The page has no such button, and it must not count.
            google = (await agent.asked(run, 2))[1]
            assert (google["note"], google["always"]) == ("Tell guests?", False)
            assert len(calendar.deleted) == round - 1
            await agent.answer(run, google, "always")
            await agent.events(run)
            assert len(calendar.deleted) == round
        assert (await agent.call("GET", "/api/connectors"))[0]["allowed_tools"] == []
    assert calendar.choices == [{"approval_choice": "ALLOW_ONCE"}] * 2


async def test_no_means_no(make_agent, model, calendar):
    async with make_agent(app=settings(calendar)) as agent:
        chat = await agent.new_chat()
        for answers in (["deny"], ["once", "deny"]):
            model.replies = [[call(DELETE, eventId="e1")], "ok"]
            run = await agent.send(chat, "cancel it")
            for count, answer in enumerate(answers, 1):
                await agent.answer(run, (await agent.asked(run, count))[-1], answer)
            assert next(e for e in await agent.events(run) if e["type"] == "tool_end")["denied"]
        # A hidden argument can't be used either.
        model.replies = [[call(DELETE, eventId="e1", colorId="1")], "ok"]
        events = await agent.ask(chat, "make it red")
        assert "colorId" in next(e for e in events if e["type"] == "tool_end")["text"]
    assert not calendar.deleted and calendar.choices == ["decline"]


async def test_questions_that_the_agent_cannot_show(make_agent, model, calendar):
    calendar.has_events, calendar.form = False, {"type": "string"}
    async with make_agent(app=settings(calendar)) as agent:
        model.replies = [[call(DELETE, eventId="e1")], "ok"]
        run = await agent.send(await agent.new_chat(), "cancel it")
        [asked] = await agent.asked(run)
        assert "could not be looked up" in asked["note"]
        await agent.answer(run, asked, "once")
        assert next(e for e in await agent.events(run) if e["type"] == "tool_end")["is_error"]
    assert not calendar.deleted and calendar.choices == ["decline"]


async def test_sign_in_with_a_registered_client(make_agent, model):
    port, oauth = free_port(), FakeOAuth()
    url = f"http://127.0.0.1:{port}"
    async with serve(mcp_server(url, oauth).streamable_http_app(), port):
        client = {"issuer": url, "client_id": "agent", "client_secret": "s", "scopes": ["mail"]}
        client["parameters"] = {"access_type": "offline"}
        server = {
            "url": f"{url}/mcp",
            "oauth": client,
            "enabled_by_default": False,
            "free_tools": ["add_note"],
        }
        async with make_agent(app={"mcp_servers": {"gmail": server}}) as agent:
            chat = await agent.new_chat()
            model.replies = ["hi"] * 2
            assert "connector" not in {e["type"] for e in await agent.ask(chat, "hi")}, "it is off by default"
            await agent.call("PATCH", "/api/connectors/gmail", 204, json={"enabled": True})
            notice = next(e for e in await agent.ask(chat, "hi") if e["type"] == "connector")
            assert notice["kind"] == "sign_in"
            await agent.call("PATCH", "/api/connectors/gmail", 204, json={"enabled": False})

            address = (await agent.call("POST", "/api/connectors/gmail/sign-in"))["url"]
            query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
            assert query["access_type"] == "offline" and query["scope"] == "mail"
            oauth.clients["agent"] = OAuthClientInformationFull(
                client_id="agent",
                client_secret="s",
                redirect_uris=[query["redirect_uri"]],
                scope="mail",
                token_endpoint_auth_method="client_secret_post",
            )
            async with httpx2.AsyncClient() as browser:
                back = (await browser.get(address)).headers["location"]
            assert (await agent.http.get(back)).headers["location"] == "/connectors"
            [connector] = await agent.call("GET", "/api/connectors")
            assert (connector["status"], connector["enabled"]) == ("signed_in", True)

            model.replies = [[call(tool_name("gmail", "gmail", "add_note"), title="Milk")], "ok"]
            events = await agent.ask(chat, "add milk")
            assert next(e for e in events if e["type"] == "tool_end")["text"] == "Added Milk"


def test_settings_that_make_no_sense():
    for wrong in (
        {"free_tools": ["a"], "ask_tools": ["a"]},
        {"free_tools": ["a"], "preview": {"a": {"tool": "b", "show": ["c"]}}},
    ):
        with pytest.raises(ValidationError):
            McpServerConfig(url="https://example.com/mcp", **wrong)


def test_the_time_is_local():
    assert local_time(now(), "America/Los_Angeles").endswith("time zone America/Los_Angeles")
    for unknown in ("", "Mars/Base", "../etc/passwd", "/etc"):
        assert local_time(now(), unknown).endswith("UTC")
