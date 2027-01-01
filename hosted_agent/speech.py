"""Turns recorded speech into text, with a server that speaks the OpenAI transcriptions API."""

import json
import re
import time
from collections.abc import Awaitable, Callable

import httpx2

from .config import Settings

# The server tells formats apart by the file name.
FORMATS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/wav": "wav"}
MAX_HINT = 600
"""In characters. Whisper models read only about 220 tokens of it."""
HINT_SECONDS = 600


def repeats(text: str) -> bool:
    """Whether the model got stuck, as in "turn off, turn off, turn off". Few people talk like that."""
    words = re.findall(r"\w+", text.lower())
    for length in range(1, (len(words) + 1) // 3 + 1):
        # How many words in a row equal the ones before them. The last round is often cut off.
        enough = 4 if length < 3 else length * 2 - 1
        same = 0
        for word, earlier in zip(words[length:], words, strict=False):
            same = same + 1 if word == earlier else 0
            if same >= enough:
                return True
    return False


def echoes(text: str, hint: str) -> bool:
    """Whether the model read out a part of the hint instead of what it heard."""
    names = hint.rstrip(".").lower().split(", ")
    return any(", ".join(names[i : i + 3]) in text.lower() for i in range(len(names) - 2))


class SpeechError(Exception):
    pass


class SpeechService:
    def __init__(self, settings: Settings, names: Callable[[str], Awaitable[list[str]]]) -> None:
        """`names` finds what a user is likely to say by name, such as their devices."""
        self.names = names
        self.hints: dict[str, tuple[float, str]] = {}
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

    async def _hint(self, user_id: str) -> str:
        """The names, for the model to recognize. Live text asks often, so they are kept for a while."""
        ends, hint = self.hints.get(user_id, (0.0, ""))
        if time.monotonic() < ends:
            return hint
        hint = ""
        for name in dict.fromkeys(await self.names(user_id)):
            if len(hint) + len(name) + 2 > MAX_HINT:
                break
            hint += f", {name}" if hint else name
        hint = f"{hint}." if hint else ""
        self.hints[user_id] = (time.monotonic() + HINT_SECONDS, hint)
        return hint

    async def transcribe(self, user_id: str, audio: bytes, mime: str) -> str:
        """Hints make a model more likely to get stuck. Then it listens again without them."""
        hint = await self._hint(user_id)
        text = await self._ask(audio, mime, hint)
        if hint and (repeats(text) or echoes(text, hint)):
            text = await self._ask(audio, mime, "")
        if repeats(text):
            raise SpeechError("I didn't understand that. Say it again, or type it.")
        return text

    async def _ask(self, audio: bytes, mime: str, hint: str) -> str:
        fields = {"model": self.model, "response_format": "json"}
        if self.language:
            fields["language"] = self.language
        if hint:
            fields["prompt"] = hint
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
