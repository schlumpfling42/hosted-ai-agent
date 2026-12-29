"""Claude through the Messages API."""

import base64
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from ..config import ModelConfig
from .base import (
    HistoryMessage,
    LoadImage,
    ProviderError,
    TextDelta,
    ThinkingDelta,
    ToolDraft,
    ToolSpec,
    Turn,
    file_text,
    image_bytes,
)

# Thinking blocks are only valid while everything before them is unchanged. Switching a connector on or
# off changes the tools, so ask the API to drop blocks that no longer match instead of failing.
THINKING_BETA = "thinking-binding-controls-2026-08-01"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

STOPS = {
    "end_turn": "end",
    "stop_sequence": "end",
    "tool_use": "tool_use",
    "pause_turn": "continue",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
}


class AnthropicProvider:
    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        # Without a key, the SDK looks for its own credentials when the first request is sent.
        self.client = anthropic.AsyncAnthropic(api_key=config.api_key or None, base_url=config.base_url)

    async def close(self) -> None:
        await self.client.close()

    async def stream(
        self, system: str, history: list[HistoryMessage], tools: list[ToolSpec], load_image: LoadImage
    ) -> AsyncIterator[TextDelta | ThinkingDelta | ToolDraft | Turn]:
        params = await self.request(system, history, tools, load_image)
        for attempt in range(3):
            sent_text = False
            tool, size = "", 0
            try:
                async with self.client.beta.messages.stream(**params) as stream:
                    async for event in stream:
                        if event.type == "text":
                            sent_text = True
                            yield TextDelta(event.text)
                        elif event.type == "thinking" and event.thinking:
                            yield ThinkingDelta(event.thinking)
                        elif event.type == "content_block_start" and event.content_block.type == "tool_use":
                            tool, size = event.content_block.name, 0
                            yield ToolDraft(tool, size)
                        elif event.type == "input_json":
                            size += len(event.partial_json)
                            yield ToolDraft(tool, size)
                    message = await stream.get_final_message()
                break
            except ValueError as exc:
                # A tool input that isn't JSON at all. There is no call to answer, so ask again.
                if attempt == 2 or sent_text:
                    raise ProviderError("The model sent a malformed tool call. Please try again.") from exc
            except anthropic.AuthenticationError as exc:
                raise ProviderError("The server's Anthropic API key is missing or was rejected.") from exc
            except anthropic.RateLimitError as exc:
                raise ProviderError("The model is rate limited. Please try again in a minute.") from exc
            except anthropic.APIStatusError as exc:
                raise ProviderError(f"The model request failed: {exc.message}") from exc
            except anthropic.APIConnectionError as exc:
                raise ProviderError("Could not reach the Anthropic API.") from exc

        if message.stop_reason not in STOPS:
            raise ProviderError(f"The model stopped early: {message.stop_reason}")
        yield Turn(
            blocks=_neutral(message.content),
            stop=STOPS[message.stop_reason],
            native={
                "provider": "anthropic",
                "content": [block.to_dict(mode="json") for block in message.content],
            },
            usage={"model": message.model, **message.usage.to_dict(mode="json")},
        )

    async def request(
        self, system: str, history: list[HistoryMessage], tools: list[ToolSpec], load_image: LoadImage
    ) -> dict[str, Any]:
        betas = [THINKING_BETA]
        params: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": self.config.max_tokens,
            "system": system,
            "messages": [m for item in history if (m := await _message(item, self.config, load_image))],
            "thinking": {
                "type": "adaptive",
                "display": "summarized",
                "block_binding": {"prefix_mismatch_behavior": "drop_block"},
            },
            "cache_control": {"type": "ephemeral"},
        }
        if tools:
            params["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.schema,
                    "eager_input_streaming": True,
                }
                for t in tools
            ]
        if self.config.effort:
            params["output_config"] = {"effort": self.config.effort}
        if self.config.fallbacks:
            betas.append(FALLBACK_BETA)
            params["fallbacks"] = "default"
        return {**params, "betas": betas}


async def _message(item: HistoryMessage, config: ModelConfig, load_image: LoadImage) -> dict[str, Any] | None:
    if item.role == "assistant":
        if item.native and item.native.get("provider") == "anthropic":
            content = item.native["content"]
        else:
            content = [c for b in item.blocks if (c := _assistant_block(b))]
        return {"role": "assistant", "content": content} if content else None

    content = []
    for block in item.blocks:
        if block["type"] == "tool_result":
            content.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": block["text"] or "(empty result)",
                    "is_error": block["is_error"],
                }
            )
        elif block["type"] == "file":
            if config.vision and (data := await image_bytes(block, load_image)):
                source = {
                    "type": "base64",
                    "media_type": block["mime"],
                    "data": base64.b64encode(data).decode(),
                }
                content.append({"type": "image", "source": source})
            content.append({"type": "text", "text": file_text(block)})
        elif block["text"].strip():
            content.append({"type": "text", "text": block["text"]})
    return {"role": "user", "content": content}


def _assistant_block(block: dict[str, Any]) -> dict[str, Any] | None:
    if block["type"] == "tool_call":
        return {"type": "tool_use", "id": block["id"], "name": block["name"], "input": block["input"]}
    return {"type": "text", "text": block["text"]} if block["text"].strip() else None


def _neutral(content: list[Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for block in content:
        if block.type == "text":
            blocks.append({"type": "text", "text": block.text})
        elif block.type == "tool_use":
            blocks.append({"type": "tool_call", "id": block.id, "name": block.name, "input": block.input})
    return blocks
