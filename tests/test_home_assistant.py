import asyncio
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute

from hosted_agent.db import PluginAccount
from hosted_agent.plugins import home_assistant
from hosted_agent.plugins.home_assistant import HomeAssistantPlugin

from .conftest import free_port, serve
from .fakes import call


def state(id: str, value: str, name: str, **attributes) -> dict:
    attributes["friendly_name"] = name
    return {"entity_id": id, "state": value, "attributes": attributes, "last_changed": ""}


class FakeHome:
    """The parts of Home Assistant's API that the plugin uses."""

    def __init__(self) -> None:
        self.url = ""
        self.codes: dict[str, str] = {}
        self.refresh, self.access = {"refresh-1"}, set()
        self.grants, self.calls = [], []
        self.states = [
            state("light.kitchen", "on", "Kitchen ceiling", brightness=128),
            state("switch.plug", "off", "Plug"),
            state("lock.front", "locked", "Front door"),
            state("cover.garage", "closed", "Garage", device_class="garage"),
            state("cover.blinds", "open", "Blinds", device_class="blind"),
            state("sensor.battery", "80", "Phone battery"),
            state("event.scene", "unknown", "Scene button"),
            state("todo.shopping", "2", "Shopping"),
        ]
        self.entities = [
            {"entity_id": "light.kitchen", "device_id": "d1"},
            {"entity_id": "lock.front", "options": {"conversation": {"should_expose": True}}},
            {"entity_id": "sensor.battery", "entity_category": "diagnostic"},
        ]
        self.app = Starlette(
            routes=[
                Route("/auth/token", self.token, methods=["POST"]),
                Route("/auth/revoke", self.revoke, methods=["POST"]),
                Route("/api/states", self.get_states),
                Route("/api/services/{domain}/{service}", self.service, methods=["POST"]),
                WebSocketRoute("/api/websocket", self.socket),
            ]
        )

    async def token(self, request):
        form = dict(await request.form())
        self.grants.append(form)
        if self.codes.pop(form.get("code"), None) == form["client_id"] or (
            form.get("refresh_token") in self.refresh
        ):
            token = f"access-{len(self.grants)}"
            self.access.add(token)
            return JSONResponse({"access_token": token, "refresh_token": "refresh-1", "expires_in": 1800})
        return JSONResponse({"error": "invalid_grant"}, 400)

    async def revoke(self, request):
        self.refresh.discard((await request.form())["token"])
        return Response()

    def allowed(self, request) -> bool:
        return request.headers["authorization"].removeprefix("Bearer ") in self.access

    async def get_states(self, request):
        return JSONResponse(self.states) if self.allowed(request) else Response(status_code=401)

    async def service(self, request):
        if not self.allowed(request):
            return Response(status_code=401)
        name = "{domain}.{service}".format(**request.path_params)
        data = await request.json()
        if name == "todo.get_items":
            items = [{"summary": "Milk"}, {"summary": "Eggs"}]
            return JSONResponse({"service_response": {i: {"items": items} for i in data["entity_id"]}})
        self.calls.append((name, data))
        if name == "lock.unlock":
            return JSONResponse({"message": "The lock is jammed"}, 500)
        return JSONResponse([])

    async def socket(self, socket):
        await socket.accept()
        await socket.send_json({"type": "auth_required"})
        assert (await socket.receive_json())["access_token"] in self.access
        await socket.send_json({"type": "auth_ok"})
        lists = {
            "config/entity_registry/list": self.entities,
            "config/device_registry/list": [{"id": "d1", "area_id": "a1"}],
            "config/area_registry/list": [{"area_id": "a1", "name": "Kitchen", "aliases": ["Galley"]}],
        }
        async for text in socket.iter_text():
            command = json.loads(text)
            await socket.send_json({"id": command["id"], "result": lists[command["type"]]})


@pytest.fixture
async def home(monkeypatch):
    monkeypatch.setattr(home_assistant, "SETTLE_SECONDS", 0)
    fake = FakeHome()
    async with serve(fake.app, free_port()) as url:
        fake.url = url
        yield fake


def settings(home, **more) -> dict:
    return {"plugins": {"home-assistant": {"url": home.url, **more}}}


async def sign_in(agent, home) -> httpx2.Response:
    url = (await agent.call("POST", "/api/connectors/plugin:home-assistant/sign-in"))["url"]
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    home.codes["code-1"] = query["client_id"]
    assert query["redirect_uri"].startswith(query["client_id"]), "Home Assistant insists on the same address"
    return await agent.http.get(
        f"{query['redirect_uri']}?{urlencode({'code': 'code-1', 'state': query['state']})}"
    )


async def ends(agent, model, *calls: dict, chat: str | None = None) -> list[dict]:
    model.replies = [list(calls), "ok"]
    events = await agent.ask(chat or await agent.new_chat(), "do it")
    return [e for e in events if e["type"] == "tool_end"]


async def test_each_person_signs_in(make_agent, model, home):
    async with make_agent(app=settings(home, label="Home")) as agent:
        connector = (await agent.call("GET", "/api/connectors"))[0]
        assert (connector["label"], connector["status"], connector["plugin"]) == ("Home", "none", True)

        model.replies = [[call("home_devices")], "Sign in first"]
        events = await agent.ask(await agent.new_chat(), "is the door locked?")
        notice = next(e for e in events if e["type"] == "connector")
        assert (notice["kind"], notice["connector_id"]) == ("sign_in", "plugin:home-assistant")

        assert (await sign_in(agent, home)).headers["location"] == "/connectors"
        assert (await agent.call("GET", "/api/connectors"))[0]["status"] == "signed_in"
        [end] = await ends(agent, model, call("home_devices", search="kitchen lights"))
        assert end["text"] == "light.kitchen | Kitchen ceiling | Kitchen | on; brightness 50%"

        async with agent.app.state.db.session() as session:
            secret = await session.scalar(select(PluginAccount.secret))
        assert "refresh-1" not in secret, "it must be encrypted"

        await agent.call("POST", "/api/connectors/plugin:home-assistant/sign-out", 204)
        assert not home.refresh
        assert (await agent.call("GET", "/api/connectors"))[0]["status"] == "none"


async def test_a_sign_in_belongs_to_the_browser_that_started_it(make_agent, home):
    async with make_agent(app=settings(home)) as agent:
        path = "/api/connectors/plugins/home-assistant/callback?code=x&state="
        assert "error=" in (await agent.http.get(path + "forged")).headers["location"]
        url = (await agent.call("POST", "/api/connectors/plugin:home-assistant/sign-in"))["url"]
        started = parse_qs(urlsplit(url).query)["state"][0]
        await agent.call("POST", "/auth/logout", 204)
        await agent.http.get("/auth/login")
        assert "error=" in (await agent.http.get(path + started)).headers["location"]
        assert not home.grants


async def test_access_removed_in_home_assistant(make_agent, model, home):
    async with make_agent(app=settings(home)) as agent:
        await sign_in(agent, home)
        home.access.clear()
        assert not (await ends(agent, model, call("home_devices")))[0]["is_error"], "it gets a new token"
        home.access.clear()
        home.refresh.clear()
        tries = len(home.grants)
        assert (await ends(agent, model, call("home_devices")))[0]["is_error"]
        assert (await ends(agent, model, call("home_devices")))[0]["is_error"]
        assert len(home.grants) == tries + 1, "Home Assistant bans addresses that keep trying"
        assert (await agent.call("GET", "/api/connectors"))[0]["status"] == "none"


async def test_switched_off(make_agent, model, home):
    async with make_agent(app=settings(home)) as agent:
        await agent.call("PATCH", "/api/connectors/plugin:home-assistant", 204, json={"enabled": False})
        model.replies = ["hi"]
        await agent.ask(await agent.new_chat(), "hi")
    assert "home_devices" not in json.dumps(model.requests[0]["tools"])


async def test_control(make_agent, model, home):
    async with make_agent(app=settings(home, read_only=["switch.*"])) as agent:
        await sign_in(agent, home)
        results = await ends(
            agent,
            model,
            call("home_control", "a", devices=["light.kitchen"], action="set_brightness", value=30),
            call("home_control", "b", devices=["Blinds"], action="close"),
            call("home_control", "c", devices=["switch.plug"], action="turn_on"),
            call("home_control", "d", devices=["light.kitchn"], action="turn_on"),
            call("home_control", "e", devices=["light.kitchen"], action="unlock"),
            call("home_control", "f", devices=["light.kitchen"], action="set_brightness", value="300"),
            call("home_control", "g", devices=["todo.shopping"], action="add_item", value="Bread"),
            call("home_devices", "h", search="shopping"),
        )
    text = {e["id"]: e["text"] for e in results}
    assert sorted(home.calls, key=str) == [
        ("cover.close_cover", {"entity_id": ["cover.blinds"]}),
        ("light.turn_on", {"entity_id": ["light.kitchen"], "brightness_pct": 30}),
        ("todo.add_item", {"entity_id": ["todo.shopping"], "item": "Bread"}),
    ]
    assert "only read" in text["c"]
    assert "Did you mean light.kitchen" in text["d"]
    assert "can't do unlock. It can do: turn_on" in text["e"]
    assert "from 0 to 100" in text["f"]
    assert "On Shopping: Milk, Eggs" in text["h"]


async def test_risky_actions_ask_first(make_agent, model, home):
    async with make_agent(app=settings(home, ask=["switch.plug"]), tool_timeout_seconds=1) as agent:
        await sign_in(agent, home)
        chat = await agent.new_chat()
        model.replies = [
            [
                call("home_control", "a", devices=["cover.garage"], action="open"),
                call("home_control", "b", devices=["lock.front"], action="unlock"),
                call("home_control", "c", devices=["switch.plug"], action="turn_off"),
                call("home_control", "d", devices=["lock.front"], action="lock"),
            ],
            "ok",
        ]
        run = await agent.send(chat, "open up")
        asked = {a["id"]: a for a in await agent.asked(run, 3)}
        assert asked["b"]["note"] == "Unlock: Front door."
        await asyncio.sleep(1.2)  # Longer than a tool may take.
        assert [name for name, _ in home.calls] == ["lock.lock"]
        for id, decision in {"a": "deny", "b": "once", "c": "once"}.items():
            await agent.answer(run, asked[id], decision)
        results = {e["id"]: e for e in await agent.events(run) if e["type"] == "tool_end"}
    assert results["a"]["denied"] and not results["b"]["denied"]
    assert "The lock is jammed" in results["b"]["text"]
    assert {name for name, _ in home.calls} == {"lock.lock", "lock.unlock", "switch.turn_off"}


async def test_asks_after_reading_the_web(make_agent, model, home):
    async with make_agent(app=settings(home)) as agent:
        await sign_in(agent, home)
        chat = await agent.new_chat()
        await ends(agent, model, call("read_web_page", url="https://127.0.0.1/"), chat=chat)
        model.replies = [[call("home_control", devices=["light.kitchen"], action="turn_off")], "ok"]
        run = await agent.send(chat, "lights off")
        [asked] = await agent.asked(run)
        assert "can mislead" in asked["note"]
        await agent.answer(run, asked, "deny")
        await agent.events(run)
    assert not home.calls


async def test_the_home_counts_as_private(make_agent, model, home):
    app = settings(home)
    app["plugins"]["web"] = {"searxng_url": "http://unused"}
    async with make_agent(app=app) as agent:
        await sign_in(agent, home)
        chat = await agent.new_chat()
        await ends(agent, model, call("home_devices"), chat=chat)
        model.replies = [[call("read_web_page", url="https://127.0.0.1/?door=unlocked")], "ok"]
        run = await agent.send(chat, "go on")
        [asked] = await agent.asked(run)
        await agent.answer(run, asked, "deny")
        await agent.events(run)


async def seen(home, **more) -> dict:
    plugin = HomeAssistantPlugin({"url": home.url, **more})
    await plugin.startup()
    try:
        return await plugin._devices({"refresh_token": "refresh-1", "client_id": "x"})
    finally:
        await plugin.shutdown()


async def test_settings_choose_the_devices(home):
    everything = await seen(home)
    assert not {"sensor.battery", "event.scene"} & set(everything) and len(everything) == 6
    assert set(await seen(home, only_exposed=True, include=["sensor.*"])) == {"lock.front", "sensor.battery"}
    assert set(await seen(home, include=["area:kitchen"])) == {"light.kitchen"}
    assert "lock.front" not in await seen(home, exclude=["lock.*"])
    named = {"switch.plug": {"name": "Reading lamp", "area": "Study", "kind": "light"}}
    devices = await seen(home, only_exposed=True, devices=named)
    assert devices["switch.plug"].line() == "switch.plug | Reading lamp | Study | light | off"
    with pytest.raises(ValidationError):
        HomeAssistantPlugin({"url": home.url, "read-only": []})


async def test_names_help_to_understand_speech(make_agent, home):
    heard = []

    async def transcribe(request):
        async with request.form() as form:
            heard.append(form.get("prompt"))
        return JSONResponse({"text": "hi"})

    home.states.append(state("automation.night", "on", "Turn off kitchen light"))

    async def speak(agent):
        await agent.call("POST", "/api/speech", content=b"x", headers={"content-type": "audio/webm"})

    speech = Starlette(routes=[Route("/v1/audio/transcriptions", transcribe, methods=["POST"])])
    async with serve(speech, free_port()) as url:
        async with make_agent(app=settings(home), speech_base_url=f"{url}/v1") as agent:
            await speak(agent)
            agent.app.state.speech.hints.clear()
            await sign_in(agent, home)
            await speak(agent)
            home.states = []
            await speak(agent)
            agent.app.state.speech.hints.clear()
            home.refresh.clear()
            home.access.clear()
            await speak(agent)
    names = "Blinds, Front door, Garage, Plug, Shopping, Kitchen ceiling, Kitchen."
    assert heard == [None, names, names, None]
