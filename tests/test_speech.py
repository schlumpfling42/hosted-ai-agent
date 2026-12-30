import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .conftest import free_port, serve

WEBM = {"content-type": "audio/webm;codecs=opus"}


class FakeSpeech:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.status = 200
        self.app = Starlette(routes=[Route("/v1/audio/transcriptions", self.transcribe, methods=["POST"])])

    async def transcribe(self, request: Request) -> JSONResponse:
        async with request.form() as form:
            file = form["file"]
            fields = {k: v for k, v in form.items() if k != "file"}
            self.requests.append({**fields, "name": file.filename, "audio": await file.read()})
        self.requests[-1]["key"] = request.headers.get("authorization")
        return JSONResponse({"text": " Turn on the kitchen light. "}, self.status)


@pytest.fixture
async def speech():
    fake = FakeSpeech()
    async with serve(fake.app, free_port()) as url:
        fake.url = url
        yield fake


async def test_speech_becomes_text(make_agent, speech):
    settings = {"speech_base_url": f"{speech.url}/v1/", "speech_api_key": "secret", "speech_language": "en"}
    async with make_agent(**settings) as agent:
        assert (await agent.call("GET", "/api/config"))["voice"] is True
        heard = await agent.call("POST", "/api/speech", content=b"sound", headers=WEBM)
        assert heard == {"text": "Turn on the kitchen light."}
        assert speech.requests == [
            {
                "model": "Systran/faster-whisper-small",
                "response_format": "json",
                "language": "en",
                "name": "speech.webm",
                "audio": b"sound",
                "key": "Bearer secret",
            }
        ]
        assert await agent.call("GET", "/api/files") == []


async def test_recordings_that_are_refused(make_agent, speech, monkeypatch):
    async with make_agent(speech_base_url=f"{speech.url}/v1") as agent:
        await agent.call("POST", "/api/speech", 415, content=b"x", headers={"content-type": "text/html"})
        await agent.call("POST", "/api/speech", 422, headers=WEBM)
        monkeypatch.setattr("hosted_agent.api.MAX_SPEECH_BYTES", 3)
        await agent.call("POST", "/api/speech", 413, content=b"long", headers=WEBM)
        assert not speech.requests
        speech.status = 500
        await agent.call("POST", "/api/speech", 502, content=b"x", headers=WEBM)
        agent.http.cookies.clear()
        await agent.call("POST", "/api/speech", 401, content=b"x", headers=WEBM)


async def test_without_a_speech_server(agent, make_agent):
    assert (await agent.call("GET", "/api/config"))["voice"] is False
    await agent.call("POST", "/api/speech", 404, content=b"x", headers=WEBM)


async def test_speech_server_is_down(make_agent):
    async with make_agent(speech_base_url=f"http://127.0.0.1:{free_port()}/v1") as agent:
        failed = await agent.call("POST", "/api/speech", 502, content=b"x", headers=WEBM)
        assert "can't be reached" in failed["detail"]
