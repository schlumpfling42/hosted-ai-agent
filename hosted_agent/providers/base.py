"""The provider-neutral shape of a conversation.

Blocks are plain dicts, because they are stored as JSON:

    {"type": "text", "text": ...}
    {"type": "file", "file_id": ..., "name": ..., "mime": ..., "text": ...}     user attachment
    {"type": "tool_call", "id": ..., "name": ..., "input": {...}}               assistant
    {"type": "tool_result", "id": ..., "text": ..., "is_error": bool, "denied": bool, "files": [...]}
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Block = dict[str, Any]
LoadImage = Callable[[str], Awaitable[bytes | None]]

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_IMAGE_BYTES = 5_000_000


class ProviderError(Exception):
    """A failure whose message is safe and useful to show to the user."""


@dataclass
class HistoryMessage:
    role: Literal["user", "assistant", "tool"]
    blocks: list[Block]
    native: dict[str, Any] | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass
class TextDelta:
    text: str


@dataclass
class ThinkingDelta:
    text: str


@dataclass
class ToolDraft:
    """The model is still writing a tool call. `size` counts the characters of its arguments so far."""

    name: str
    size: int


@dataclass
class Turn:
    """One finished model response. Always the last item of a provider's stream."""

    blocks: list[Block]
    stop: Literal["end", "tool_use", "continue", "max_tokens", "refusal"]
    native: dict[str, Any] | None = None
    usage: dict[str, Any] = field(default_factory=dict)


class Provider(Protocol):
    def stream(
        self, system: str, history: list[HistoryMessage], tools: list[ToolSpec], load_image: LoadImage
    ) -> AsyncIterator[TextDelta | ThinkingDelta | ToolDraft | Turn]: ...

    async def close(self) -> None: ...


def file_text(block: Block) -> str:
    """How an attachment reads to the model. It must stay the same on every request."""
    header = f'<attached_file id="{block["file_id"]}" name="{block["name"]}" type="{block["mime"]}">'
    return f"{header}\n{block.get('text') or '(no text preview)'}\n</attached_file>"


async def image_bytes(block: Block, load_image: LoadImage) -> bytes | None:
    if block["type"] != "file" or block["mime"] not in IMAGE_TYPES:
        return None
    data = await load_image(block["file_id"])
    return data if data and len(data) <= MAX_IMAGE_BYTES else None
