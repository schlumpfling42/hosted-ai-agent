import asyncio
import json

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from joserfc import jwt
from joserfc.jwk import ECKey
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from hosted_agent import notifications
from hosted_agent.push import CURVE, Keys, _derive, _raw, decode, encode, encrypt

from .conftest import free_port, serve
from .fakes import call
from .test_schedules import make_due, result, schedule


class FakeBrowser:
    """A browser's push service, and the browser that decrypts what arrives there."""

    def __init__(self) -> None:
        self.private = ec.generate_private_key(CURVE)
        self.keys = {"p256dh": encode(_raw(self.private.public_key())), "auth": encode(b"a" * 16)}
        self.status = 201
        self.received: list[dict] = []
        self.headers: dict = {}
        self.app = Starlette(routes=[Route("/push/{id}", self.take, methods=["POST"])])

    async def take(self, request: Request) -> Response:
        self.headers = dict(request.headers)
        if self.status == 201:
            self.received.append(json.loads(self.decrypt(await request.body())))
        return Response(status_code=self.status)

    def decrypt(self, body: bytes) -> bytes:
        salt, sender, sealed = body[:16], body[21:86], body[86:]
        shared = self.private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, sender))
        info = b"WebPush: info\0" + _raw(self.private.public_key()) + sender
        secret = _derive(shared, b"a" * 16, info, 32)
        key = _derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16)
        nonce = _derive(secret, salt, b"Content-Encoding: nonce\0", 12)
        return AESGCM(key).decrypt(nonce, sealed, None).removesuffix(b"\x02")

    async def subscribe(self, agent, status: int = 204, id: str = "1", **body):
        body = {"endpoint": f"{self.url}/push/{id}", "keys": self.keys, **body}
        return await agent.call("PUT", "/api/push", status, json=body)

    async def wait(self, count: int) -> dict:
        async with asyncio.timeout(10):
            while len(self.received) < count:
                await asyncio.sleep(0.01)
        return self.received[-1]


@pytest.fixture
async def browser(monkeypatch):
    monkeypatch.setattr(notifications, "GRACE_SECONDS", 0.3)
    fake = FakeBrowser()
    async with serve(fake.app, free_port()) as url:
        fake.url = url
        yield fake


async def news(agent) -> list[dict]:
    return await agent.call("GET", "/api/notifications")


async def settled(agent) -> None:
    """Wait until nothing is about to be sent."""
    async with asyncio.timeout(10):
        while agent.app.state.notifications._pending:
            await asyncio.sleep(0.01)


def test_encrypts_like_the_example_in_the_standard():
    # RFC 8291, appendix A.
    private = ec.derive_private_key(
        int.from_bytes(decode("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")), CURVE
    )
    keys = Keys(
        p256dh="BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        auth="BTBZMqHH6r4Tts7J_aSIgg",
    )
    body = encrypt(
        b"When I grow up, I want to be a watermelon", keys, decode("DGv6ra1nlYgDCS1FRnbzlw"), private
    )
    assert encode(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6Tlz"
        "AC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


async def test_an_answer_that_nobody_sees(agent, model, browser):
    await browser.subscribe(agent)
    model.replies = ["## **Oslo** is the capital.\n\nIt has 700,000 people."]
    chat = await agent.new_chat()
    await agent.ask(chat, "What is the capital of Norway?")
    message = await browser.wait(1)
    assert message == {
        "id": chat,
        "title": "What is the capital of Norway?",
        "body": "Oslo is the capital.",
        "path": f"/chat/{chat}",
        "waiting": False,
    }
    assert browser.headers["topic"] == chat and browser.headers["urgency"] == "high"
    token, key = browser.headers["authorization"].removeprefix("vapid t=").split(", k=")
    assert key == (await agent.call("GET", "/api/config"))["push_key"]
    point = decode(key)
    public = ECKey.import_key(
        {"kty": "EC", "crv": "P-256", "x": encode(point[1:33]), "y": encode(point[33:])}
    )
    assert jwt.decode(token, public, algorithms=["ES256"]).claims["aud"] == browser.url

    [entry] = await news(agent)
    assert (entry["kind"], entry["note"], entry["path"]) == ("chat", "Oslo is the capital.", message["path"])
    await agent.call("POST", "/api/notifications/seen", 204, json={"ids": [chat]})
    assert await news(agent) == []


async def test_nothing_about_what_the_person_sees_or_stops(agent, model, browser):
    await browser.subscribe(agent)
    model.replies = ["Hello there", "Hello again", "Bye"]
    chat = await agent.new_chat()
    await agent.ask(chat, "Hi")
    await agent.call("PATCH", f"/api/conversations/{chat}", json={"unread": False})
    model.hold.clear()
    run = await agent.send(chat, "Hi again")
    assert await news(agent) == []
    await agent.call("POST", f"/api/runs/{run}/stop", 204)
    assert await news(agent) == []
    model.hold.set()
    await settled(agent)
    assert browser.received == []


async def test_a_question_and_then_the_result(agent, model, browser):
    await browser.subscribe(agent)
    model.replies = [[call("ask_user", question="Which light?", options=["Hall"])], "The hall light is off."]
    chat = await agent.new_chat(quick=True)
    run = await agent.send(chat, "Turn off the light")
    question = await browser.wait(1)
    assert (question["title"], question["body"]) == ("Question: Turn off the light", "Which light?")
    assert (question["path"], question["waiting"]) == ("/quick", True)
    [entry] = await news(agent)
    assert entry["waiting"] and entry["path"] == "/quick"

    # An open question stays in the list after it was seen.
    await agent.call("POST", "/api/notifications/seen", 204, json={"ids": [chat]})
    assert [e["id"] for e in await news(agent)] == [chat]
    [asked] = await agent.asked(run, kind="question")
    path = f"/api/runs/{run}/questions/{asked['question_id']}"
    await agent.call("POST", path, 204, json={"text": "Hall"})
    done = await browser.wait(2)
    assert (done["body"], done["path"]) == ("The hall light is off.", f"/history/{chat}")


async def test_the_result_of_a_scheduled_task(agent, model, browser):
    task = await schedule(agent, model)
    await agent.call(
        "POST", "/api/notifications/seen", 204, json={"ids": [e["id"] for e in await news(agent)]}
    )
    await settled(agent)
    await browser.subscribe(agent)
    model.replies = ["Two mails matter."]
    await make_due(agent, task)
    done = await result(agent, outcome="done")
    message = await browser.wait(1)
    assert (message["title"], message["body"]) == ("Morning mail", "Two mails matter.")
    assert message["path"] == f"/scheduled/{done['id']}"
    assert [e["kind"] for e in await news(agent)] == ["scheduled"]


async def test_switching_on_and_off(agent, model, browser):
    browser.status = 403
    assert "403" in (await browser.subscribe(agent, 502, greet=True))["detail"]
    browser.status = 201
    await browser.subscribe(agent, greet=True)
    assert (await browser.wait(1))["title"] == "Notifications are on"
    await browser.subscribe(agent, 422, keys={"p256dh": encode(b"\4" * 65), "auth": encode(b"a" * 16)})
    await browser.subscribe(agent, 422, keys={**browser.keys, "auth": "abc"})

    # The browser moves to a new address, and then signs in again. It still gets everything once.
    await browser.subscribe(agent, id="2")
    await agent.http.get("/auth/login")
    await browser.subscribe(agent, id="2")
    model.replies = ["One", "Two", "Three"]
    chat = await agent.new_chat()
    await agent.ask(chat, "Hi")
    await settled(agent)
    assert [m["body"] for m in browser.received[1:]] == ["One"]

    # Forgotten as soon as the push service says that the browser is gone.
    browser.status = 410
    await agent.ask(chat, "Hi")
    await settled(agent)
    browser.status = 201
    await agent.ask(chat, "Hi")
    await settled(agent)
    assert len(browser.received) == 2


@pytest.mark.parametrize("method, path", [("DELETE", "/api/push"), ("POST", "/auth/logout")])
async def test_no_more_after_switching_off_or_signing_out(agent, model, browser, method, path):
    await browser.subscribe(agent)
    model.hold.clear()
    model.replies = ["One"]
    await agent.send(await agent.new_chat(), "Hi")
    await agent.call(method, path, 204)
    model.hold.set()
    runs = agent.app.state.runs
    async with asyncio.timeout(10):
        while runs.active:
            await asyncio.sleep(0.01)
    await settled(agent)
    assert browser.received == []


async def test_private_addresses_are_out_of_reach(make_agent, browser):
    async with make_agent(allow_private_user_connectors=False) as agent:
        await browser.subscribe(agent, 502, greet=True)
    assert browser.received == []
