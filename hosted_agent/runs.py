"""Runs the agent. A run belongs to the server, not to a request, so it survives a closed browser tab."""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Any

import jsonschema
from referencing import Registry
from referencing.exceptions import Unresolvable
from sqlalchemy import func, select

from .config import ModelConfig, Settings
from .connectors import ConnectorService
from .db import Conversation, Database, Message, new_id, now
from .files import ConversationFiles, FileService
from .plugins.base import Tool, ToolError, ToolResult
from .providers import create_provider
from .providers.base import (
    HistoryMessage,
    Provider,
    ProviderError,
    TextDelta,
    ThinkingDelta,
    ToolDraft,
    ToolSpec,
    Turn,
)

logger = logging.getLogger(__name__)
MAX_RESULT = 100_000
KEEP_SECONDS = 600
DRAFT_STEP = 100  # Characters between two progress events, because every event is kept in memory.


class Run:
    def __init__(self, user_id: str, conversation_id: str) -> None:
        self.id = new_id()
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.events: list[dict[str, Any]] = []
        self.finished = False
        self.task: asyncio.Task | None = None
        self._changed = asyncio.Event()

    def emit(self, type: str, **data: Any) -> None:
        self.events.append({"type": type, "at": round(time.time(), 2), **data})
        self._changed.set()
        self._changed = asyncio.Event()

    async def follow(self, start: int = 0) -> AsyncIterator[tuple[int, dict[str, Any]] | None]:
        """Yield events from `start` until the run ends. None means that nothing happened for a while."""
        index = max(start, 0)
        while True:
            changed = self._changed
            while index < len(self.events):
                yield index, self.events[index]
                index += 1
            if self.finished:
                return
            try:
                await asyncio.wait_for(changed.wait(), 15)
            except TimeoutError:
                yield None


class RunService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        files: FileService,
        connectors: ConnectorService,
        tools: dict[str, Tool],
    ) -> None:
        self.db = db
        self.settings = settings
        self.files = files
        self.connectors = connectors
        self.tools = tools
        self.runs: dict[str, Run] = {}
        self.active: dict[str, Run] = {}
        self.providers: dict[str, Provider] = {}

    def provider(self, model: ModelConfig) -> Provider:
        if model.id not in self.providers:
            self.providers[model.id] = create_provider(model)
        return self.providers[model.id]

    def reserve(self, user_id: str, conversation_id: str) -> Run | None:
        """Claim the conversation. Returns None if a run is already using it."""
        if conversation_id in self.active:
            return None
        run = Run(user_id, conversation_id)
        self.active[conversation_id] = self.runs[run.id] = run
        return run

    def release(self, run: Run) -> None:
        run.finished = True
        self.active.pop(run.conversation_id, None)
        asyncio.get_running_loop().call_later(KEEP_SECONDS, self.runs.pop, run.id, None)

    def start(self, run: Run, model: ModelConfig, system: str) -> None:
        run.task = asyncio.create_task(self._execute(run, model, system))

    async def stop(self, run: Run) -> None:
        if run.task and not run.finished:
            run.task.cancel()
            await asyncio.wait([run.task], timeout=15)

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(run) for run in list(self.active.values())))
        for provider in self.providers.values():
            await provider.close()

    async def add_message(
        self,
        conversation_id: str,
        role: str,
        blocks: list[dict[str, Any]],
        native: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> Message:
        async with self.db.session.begin() as session:
            last = await session.scalar(
                select(func.max(Message.seq)).where(Message.conversation_id == conversation_id)
            )
            message = Message(
                conversation_id=conversation_id,
                seq=0 if last is None else last + 1,
                role=role,
                blocks=blocks,
                native=native,
                usage=usage,
            )
            session.add(message)
            conversation = await session.get(Conversation, conversation_id)
            conversation.updated_at = now()
        return message

    async def history(self, conversation_id: str) -> list[HistoryMessage]:
        async with self.db.session() as session:
            rows = await session.scalars(
                select(Message).where(Message.conversation_id == conversation_id).order_by(Message.seq)
            )
            return repair([HistoryMessage(m.role, m.blocks, m.native) for m in rows])

    async def _execute(self, run: Run, model: ModelConfig, system: str) -> None:
        partial: list[str] = []
        status, error = "done", None
        try:
            await self._loop(run, model, system, partial)
        except asyncio.CancelledError:
            status = "stopped"
        except ProviderError as exc:
            status, error = "error", str(exc)
        except Exception:
            logger.exception("Run %s failed", run.id)
            status, error = "error", "Something went wrong on the server. The log has the details."
        try:
            if text := "".join(partial).strip():
                await self.add_message(run.conversation_id, "assistant", [{"type": "text", "text": text}])
        except Exception:
            logger.exception("Could not save the partial answer of run %s", run.id)
        finally:
            run.finished = True
            run.emit("done", status=status, error=error)
            self.release(run)

    async def _loop(self, run: Run, model: ModelConfig, system: str, partial: list[str]) -> None:
        provider = self.provider(model)
        history = await self.history(run.conversation_id)
        context = ConversationFiles(self.files, run.user_id, run.conversation_id)

        async def load_image(file_id: str) -> bytes | None:
            with contextlib.suppress(ToolError, OSError):
                return await context.read_file(file_id)
            return None

        async with self.connectors.open(run.user_id) as opened:
            for notice in opened.notices:
                run.emit("connector", **asdict(notice))
            tools = {**self.tools, **opened.tools}
            specs = [ToolSpec(t.name, t.description, t.schema) for _, t in sorted(tools.items())]

            for _ in range(self.settings.max_steps):
                turn: Turn | None = None
                draft: ToolDraft | None = None
                stream = provider.stream(system, history, specs, load_image)
                async with contextlib.aclosing(stream):
                    async for item in stream:
                        if isinstance(item, TextDelta):
                            partial.append(item.text)
                            run.emit("text", text=item.text)
                        elif isinstance(item, ThinkingDelta):
                            run.emit("thinking", text=item.text)
                        elif isinstance(item, ToolDraft):
                            if not draft or item.name != draft.name or item.size >= draft.size + DRAFT_STEP:
                                draft = item
                                run.emit("tool_draft", **asdict(item))
                        else:
                            turn = item
                if turn.stop in ("max_tokens", "refusal"):
                    # Tool calls may be cut off, so keep only the text.
                    turn.blocks = [b for b in turn.blocks if b["type"] == "text"]
                    turn.native = None
                if turn.blocks or turn.native:
                    await self.add_message(
                        run.conversation_id, "assistant", turn.blocks, turn.native, turn.usage
                    )
                partial.clear()
                history.append(HistoryMessage("assistant", turn.blocks, turn.native))

                if turn.stop == "max_tokens":
                    raise ProviderError("The answer was cut off because it reached the length limit.")
                if turn.stop == "refusal":
                    raise ProviderError("The model declined to answer this.")
                if turn.stop == "end":
                    return
                if turn.stop == "tool_use":
                    calls = [b for b in turn.blocks if b["type"] == "tool_call"]
                    results = await asyncio.gather(*(self._call(run, tools, context, c) for c in calls))
                    await self.add_message(run.conversation_id, "tool", results)
                    history.append(HistoryMessage("tool", results))
            raise ProviderError(f"Stopped after {self.settings.max_steps} steps. Send a message to continue.")

    async def _call(
        self, run: Run, tools: dict[str, Tool], context: ConversationFiles, call: dict[str, Any]
    ) -> dict[str, Any]:
        run.emit("tool_start", id=call["id"], name=call["name"], input=call["input"])
        result = await self._run_tool(tools.get(call["name"]), context, call)
        text = result.text
        if len(text) > MAX_RESULT:
            text = f"{text[:MAX_RESULT]}\n\n[Cut off: showing {MAX_RESULT} of {len(text)} characters]"
        block = {
            "type": "tool_result",
            "id": call["id"],
            "text": text,
            "is_error": result.is_error,
            "files": [{"id": f.id, "name": f.name, "size": f.size} for f in result.files],
        }
        run.emit(**{**block, "type": "tool_end", "text": text[:2000]})
        return block

    async def _run_tool(
        self, tool: Tool | None, context: ConversationFiles, call: dict[str, Any]
    ) -> ToolResult:
        if tool is None:
            return ToolResult(f"There is no tool named {call['name']!r}.", is_error=True)
        if problem := invalid_input(tool.schema, call["input"]):
            return ToolResult(f"The arguments don't match the tool's schema: {problem}", is_error=True)
        try:
            async with asyncio.timeout(self.settings.tool_timeout_seconds):
                result = await tool.run(context, call["input"])
            return ToolResult(result) if isinstance(result, str) else result
        except TimeoutError:
            return ToolResult("The tool took too long and was stopped.", is_error=True)
        except ToolError as exc:
            return ToolResult(str(exc), is_error=True)
        except Exception as exc:
            logger.exception("Tool %s failed", tool.name)
            return ToolResult(f"The tool failed: {type(exc).__name__}: {exc}", is_error=True)


def invalid_input(schema: dict[str, Any], value: Any) -> str | None:
    if not isinstance(value, dict):
        return "expected an object"
    try:
        # The empty registry stops a schema from a connector from making this server fetch a URL.
        validator = jsonschema.validators.validator_for(schema)(schema, registry=Registry())
        error = jsonschema.exceptions.best_match(validator.iter_errors(value))
    except (jsonschema.SchemaError, Unresolvable, Exception) as exc:
        logger.info("Could not check a tool input: %s", type(exc).__name__)
        return None  # The connector checks its own input.
    if error is None:
        return None
    return f"{error.json_path}: {error.message[:500]} (you sent {json.dumps(value)[:500]})"


def repair(history: list[HistoryMessage]) -> list[HistoryMessage]:
    """Answer tool calls that a stop or restart left open. Models reject a history with unanswered calls."""
    fixed: list[HistoryMessage] = []
    for index, message in enumerate(history):
        fixed.append(message)
        calls = [b["id"] for b in message.blocks if b["type"] == "tool_call"]
        following = history[index + 1] if index + 1 < len(history) else None
        if calls and (following is None or following.role != "tool"):
            text = "This call was interrupted. It is not known whether it took effect."
            blocks = [
                {"type": "tool_result", "id": i, "text": text, "is_error": True, "files": []} for i in calls
            ]
            fixed.append(HistoryMessage("tool", blocks))
    return fixed
