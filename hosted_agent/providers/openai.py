"""Any server that speaks the OpenAI chat completions API: OpenAI, Ollama, vLLM, LM Studio and others."""

import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import openai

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


class OpenAIProvider:
    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self.client = openai.AsyncOpenAI(api_key=config.api_key or "unused", base_url=config.base_url)

    async def close(self) -> None:
        await self.client.close()

    async def stream(
        self, system: str, history: list[HistoryMessage], tools: list[ToolSpec], load_image: LoadImage
    ) -> AsyncIterator[TextDelta | ThinkingDelta | ToolDraft | Turn]:
        history = trim_history(history, self.config.context_tokens)
        params: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                *[m for item in history for m in await _messages(item, self.config, load_image)],
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.config.effort:
            params["reasoning_effort"] = self.config.effort
        if tools:
            params["tools"] = [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.schema},
                }
                for t in tools
            ]

        text: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        finish, usage = None, {}
        try:
            async for chunk in await self.client.chat.completions.create(**params):
                if chunk.usage:
                    usage = {"model": chunk.model, **chunk.usage.to_dict(mode="json")}
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                finish = choice.finish_reason or finish
                # Reasoning is not part of the official API, but several local servers send it.
                extra = choice.delta.model_extra or {}
                if reasoning := extra.get("reasoning_content") or extra.get("reasoning"):
                    yield ThinkingDelta(reasoning)
                if choice.delta.content:
                    text.append(choice.delta.content)
                    yield TextDelta(choice.delta.content)
                for part in choice.delta.tool_calls or []:
                    call = calls.setdefault(part.index, {"id": "", "name": "", "arguments": ""})
                    call["id"] = part.id or call["id"]
                    if part.function:
                        call["name"] += part.function.name or ""
                        call["arguments"] += part.function.arguments or ""
                    yield ToolDraft(call["name"], len(call["arguments"]))
        except openai.AuthenticationError as exc:
            raise ProviderError("The model server rejected the configured API key.") from exc
        except openai.RateLimitError as exc:
            raise ProviderError("The model is rate limited. Please try again in a minute.") from exc
        except openai.APIStatusError as exc:
            raise ProviderError(f"The model request failed: {exc.message}") from exc
        except openai.APIConnectionError as exc:
            raise ProviderError("Could not reach the model server.") from exc

        if finish is None:
            raise ProviderError("The model server closed the connection before finishing.")
        blocks: list[dict[str, Any]] = [{"type": "text", "text": "".join(text)}] if text else []
        if finish == "length":
            yield Turn(blocks=blocks, stop="max_tokens", usage=usage)
            return
        if finish == "content_filter":
            yield Turn(blocks=blocks, stop="refusal", usage=usage)
            return
        for index, call in sorted(calls.items()):
            blocks.append(
                {
                    "type": "tool_call",
                    "id": call["id"] or f"call_{index}",
                    "name": call["name"],
                    "input": _arguments(call["arguments"]),
                }
            )
        # Some servers report "stop" even when they send tool calls.
        yield Turn(blocks=blocks, stop="tool_use" if calls else "end", usage=usage)


def _arguments(raw: str) -> Any:
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return {"INVALID_JSON": raw}  # Fails the schema check, so the model sees what it sent.


async def _messages(item: HistoryMessage, config: ModelConfig, load_image: LoadImage) -> list[dict[str, Any]]:
    if item.role == "tool":
        return [
            {"role": "tool", "tool_call_id": b["id"], "content": b["text"] or "(empty result)"}
            for b in item.blocks
        ]
    if item.role == "assistant":
        text = "".join(b["text"] for b in item.blocks if b["type"] == "text")
        message: dict[str, Any] = {"role": "assistant", "content": text or None}
        if calls := [b for b in item.blocks if b["type"] == "tool_call"]:
            message["tool_calls"] = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b["input"])},
                }
                for b in calls
            ]
        return [message] if text or calls else []

    images, texts = [], []
    for block in item.blocks:
        if block["type"] == "file":
            if config.vision and (data := await image_bytes(block, load_image)):
                url = f"data:{block['mime']};base64,{base64.b64encode(data).decode()}"
                images.append({"type": "image_url", "image_url": {"url": url}})
            texts.append(file_text(block))
        else:
            texts.append(block["text"])
    text = "\n\n".join(texts)
    return [{"role": "user", "content": [*images, {"type": "text", "text": text}] if images else text}]


def trim_history(history: list[HistoryMessage], limit: int | None) -> list[HistoryMessage]:
    """Drop the oldest exchanges until the rest fits. Always keeps the latest user message onwards."""
    if not limit:
        return history
    sizes = [
        len(json.dumps(m.blocks, ensure_ascii=False)) // 4 for m in history
    ]  # about 4 characters a token
    starts = [i for i, m in enumerate(history) if m.role == "user"]
    for start in starts:
        if sum(sizes[start:]) <= limit:
            return history[start:]
    return history[starts[-1] :] if starts else history
