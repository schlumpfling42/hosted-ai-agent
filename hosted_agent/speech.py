"""Turns recorded speech into text, with a server that speaks the OpenAI transcriptions API."""

import json

import httpx2

from .config import Settings

# The server tells formats apart by the file name.
FORMATS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/wav": "wav"}


class SpeechError(Exception):
    pass


class SpeechService:
    def __init__(self, settings: Settings) -> None:
        self.url = settings.speech_base_url.rstrip("/")
        self.model = settings.speech_model
        self.language = settings.speech_language
        headers = {"Authorization": f"Bearer {settings.speech_api_key}"} if settings.speech_api_key else {}
        # It is the operator's own server, so it may have a private address.
        self.client = httpx2.AsyncClient(
            timeout=httpx2.Timeout(120, connect=5), trust_env=False, headers=headers
        )

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    async def close(self) -> None:
        await self.client.aclose()

    async def transcribe(self, audio: bytes, mime: str) -> str:
        fields = {"model": self.model, "response_format": "json"}
        if self.language:
            fields["language"] = self.language
        file = (f"speech.{FORMATS[mime]}", audio, mime)
        try:
            response = await self.client.post(
                f"{self.url}/audio/transcriptions", data=fields, files={"file": file}
            )
            response.raise_for_status()
            return str(response.json()["text"]).strip()
        except httpx2.HTTPStatusError as exc:
            code = exc.response.status_code
            raise SpeechError(f"The speech server refused the recording ({code})") from exc
        except (httpx2.HTTPError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise SpeechError("The speech server can't be reached. Type your message instead.") from exc
