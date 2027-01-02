"""Runs the agent. A run belongs to the server, not to a request, so it survives a closed browser tab."""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

import jsonschema
from referencing import Registry
from referencing.exceptions import Unresolvable
from sqlalchemy import func, select

from .config import ModelConfig, Settings
from .connectors import ConnectorService, Notice
from .db import Conversation, Database, Message, new_id, now
from .files import ConversationFiles, FileService
from .notifications import NotificationService
from .plugins.base import ConnectorTool, NotAllowed, SignInRequired, Tool, ToolError, ToolResult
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
from .quick import (
    ANSWER_SECONDS,
    ASK_USER,
    ASK_USER_SPEC,
    MAX_NOTE,
    MAX_QUESTIONS,
    NoAnswer,
    Question,
    is_question,
)
from .schedules import PLUGIN as SCHEDULES
from .schedules import first_line

logger = logging.getLogger(__name__)
MAX_RESULT = 100_000
KEEP_SECONDS = 600
APPROVAL_SECONDS = 12 * 3600
NEEDS_YES = "I need your permission to go on."
DRAFT_STEP = 100  # Characters between two progress events, because every event is kept in memory.


@dataclass
class Approval:
    """A question to the user that a tool call waits for."""

    answer: asyncio.Future[bool]
    origin: ConnectorTool | None


class Run:
    def __init__(
        self,
        user_id: str,
        conversation_id: str,
        quick: bool = False,
        time_zone: str = "",
        schedule_id: str | None = None,
        photo: bool = False,
    ) -> None:
        self.id = new_id()
        self.quick = quick
        self.photo = photo
        """A quick prompt about a picture. Its answer can be longer than a note."""
        self.time_zone = time_zone
        self.schedule_id = schedule_id
        """Set for a run of a scheduled task. Nobody watches it, and it has no questions of its own."""
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.events: list[dict[str, Any]] = []
        self.approvals: dict[str, Approval] = {}
        self.questions: dict[str, asyncio.Future[str]] = {}
        self.asked = 0
        self.ended_by_person = False
        self.last_text = ""
        self.finished = False
        self.task: asyncio.Task | None = None
        self._changed = asyncio.Event()

    def emit(self, type: str, **data: Any) -> None:
        self.events.append({"type": type, "at": round(time.time(), 2), **data})
        self._changed.set()
        self._changed = asyncio.Event()

    async def ask(self, call: dict[str, Any], note: str, origin: ConnectorTool | None) -> bool:
        """Wait until the user allows or refuses a tool call."""
        id = new_id()
        approval = self.approvals[id] = Approval(asyncio.get_running_loop().create_future(), origin)
        source = (
            {"connector": origin.connector, "tool": origin.name, "always": not origin.every_time}
            if origin
            else {}
        )
        self.emit("approval", id=call["id"], approval_id=id, note=note, **source)
        try:
            async with asyncio.timeout(ANSWER_SECONDS if self.quick else APPROVAL_SECONDS):
                return await approval.answer
        except TimeoutError:
            return False
        finally:
            del self.approvals[id]
            self.emit("approval_done", id=call["id"], approval_id=id)

    async def question(self, text: str, options: list[str], written: bool = False) -> str:
        """Wait for the person's answer. `written` means that the question is already there as text."""
        self.asked += 1
        id = new_id()
        reply = self.questions[id] = asyncio.get_running_loop().create_future()
        self.emit("question", question_id=id, text=text, options=options, written=written)
        answer = None
        try:
            async with asyncio.timeout(ANSWER_SECONDS):
                answer = await reply
        except TimeoutError:
            raise NoAnswer(f"No answer to: {text}") from None
        finally:
            del self.questions[id]
            self.emit("question_done", question_id=id, answer=answer)
        return answer

    @property
    def waiting(self) -> bool:
        return bool(self.approvals or self.questions)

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


class CallContext(ConversationFiles):
    """The ToolContext of one tool call."""

    def __init__(
        self,
        service: "RunService",
        run: Run,
        tool: Tool,
        history: list[HistoryMessage],
        call: dict[str, Any],
    ) -> None:
        super().__init__(service.files, run.user_id, run.conversation_id)
        self.history = history
        self.time_zone = run.time_zone
        self.limit = asyncio.timeout(service.settings.tool_timeout_seconds)
        self._service, self._run, self._tool, self._call = service, run, tool, call

    async def account(self) -> dict[str, Any]:
        account = await self._service.connectors.accounts.get(self.user_id, self._tool.plugin)
        if account is None:
            raise SignInRequired
        return account

    async def ask(self, note: str) -> None:
        self.limit.reschedule(None)  # The time limit is for the tool, not for the user.
        origin = self._tool.origin and replace(self._tool.origin, every_time=True)
        await self._service.notifications.ask(self._run.conversation_id, NEEDS_YES)
        allowed = await self._run.ask(self._call, note, origin)
        seconds = self._service.settings.tool_timeout_seconds
        self.limit.reschedule(asyncio.get_running_loop().time() + seconds)
        if not allowed:
            raise NotAllowed


class RunService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        files: FileService,
        connectors: ConnectorService,
        tools: dict[str, Tool],
        notifications: NotificationService,
    ) -> None:
        self.notifications = notifications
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

    def reserve(self, user_id: str, conversation_id: str, **options: Any) -> Run | None:
        """Claim the conversation. Returns None if a run is already using it."""
        if conversation_id in self.active:
            return None
        run = Run(user_id, conversation_id, **options)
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
            if not run.task.cancelling():  # A second press would interrupt the saving of the answer.
                run.task.cancel()
            await asyncio.wait([run.task], timeout=15)

    async def answer(self, run: Run, approval_id: str, decision: Literal["once", "always", "deny"]) -> bool:
        """Returns False if the question is no longer open."""
        approval = run.approvals.get(approval_id)
        if approval is None:
            return False
        answered = [approval]
        if decision == "always" and approval.origin and not approval.origin.every_time:
            await self.connectors.allow(run.user_id, approval.origin)
            answered += [a for a in run.approvals.values() if a.origin == approval.origin]
        for item in answered:
            if not item.answer.done():
                item.answer.set_result(decision != "deny")
        return True

    def reply(self, run: Run, question_id: str, text: str) -> bool:
        """Returns False if the question is no longer open."""
        waiting = run.questions.get(question_id)
        if waiting is None or waiting.done():
            return False
        waiting.set_result(text)
        return True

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
        except NoAnswer as exc:
            status, run.last_text = "stopped", str(exc)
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
        note = error or run.last_text or ("Stopped." if status == "stopped" else "")
        noted = run.quick or run.schedule_id is not None
        note = first_line(note)
        try:
            await self._conclude(run, status, note[:MAX_NOTE])
        except Exception:
            logger.exception("Could not save the outcome of run %s", run.id)
        finally:
            run.finished = True
            run.emit("done", status=status, error=error, **({"note": note} if noted else {}))
            self.release(run)

    async def _conclude(self, run: Run, status: str, note: str) -> None:
        async with self.db.session.begin() as session:
            if conversation := await session.get(Conversation, run.conversation_id):
                conversation.note = note
                if conversation.quick:
                    conversation.outcome = status
                # Saved before the page hears of the end, so that the page can take it back.
                conversation.unread = not run.ended_by_person
        if not run.ended_by_person:
            self.notifications.announce(run.conversation_id)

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
            off = opened.plugins_off
            if run.schedule_id:
                off = off | {SCHEDULES}  # A scheduled task can't start others or change itself.
                if opened.notices:
                    # Nobody sees the notices, so the agent has to pass them on.
                    left_out = " ".join(f"{n.label} is not available: {n.message}" for n in opened.notices)
                    history[-1].blocks = [*history[-1].blocks, {"type": "context", "text": f"[{left_out}]"}]
            own = {n: t for n, t in self.tools.items() if t.plugin not in off}
            tools = {**own, **opened.tools}
            specs = [ToolSpec(t.name, t.description, t.schema) for _, t in sorted(tools.items())]
            if run.quick:
                specs.append(ASK_USER_SPEC)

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
                text = "\n".join(b["text"] for b in turn.blocks if b["type"] == "text").strip()

                if turn.stop == "max_tokens":
                    raise ProviderError("The answer was cut off because it reached the length limit.")
                if turn.stop == "refusal":
                    raise ProviderError("The model declined to answer this.")
                if turn.stop == "end":
                    if run.quick and is_question(text) and run.asked < MAX_QUESTIONS:
                        await self.notifications.ask(run.conversation_id, text)
                        answer = [{"type": "text", "text": await run.question(text, [], written=True)}]
                        await self.add_message(run.conversation_id, "user", answer)
                        history.append(HistoryMessage("user", answer))
                        continue
                    run.last_text = text
                    return
                if turn.stop == "tool_use":
                    calls = [b for b in turn.blocks if b["type"] == "tool_call"]
                    # Nothing else may happen before the person has answered.
                    first = next((c for c in calls if run.quick and c["name"] == ASK_USER), None)
                    results = await asyncio.gather(
                        *(
                            self._call(run, tools, history, c, held=first is not None and c is not first)
                            for c in calls
                        )
                    )
                    await self.add_message(run.conversation_id, "tool", results)
                    history.append(HistoryMessage("tool", results))
            raise ProviderError(f"Stopped after {self.settings.max_steps} steps. Send a message to continue.")

    async def _call(
        self,
        run: Run,
        tools: dict[str, Tool],
        history: list[HistoryMessage],
        call: dict[str, Any],
        held: bool = False,
    ) -> dict[str, Any]:
        run.emit("tool_start", id=call["id"], name=call["name"], input=call["input"])
        tool, denied = tools.get(call["name"]), False
        if held:
            result = ToolResult(
                "Not done, because the question comes first. Go by its answer.", is_error=True
            )
        elif run.quick and call["name"] == ASK_USER:
            result = await self._question(run, call["input"])
        elif tool is None:
            result = ToolResult(f"There is no tool named {call['name']!r}.", is_error=True)
        elif problem := invalid_input(tool.schema, call["input"]):
            result = ToolResult(f"The arguments don't match the tool's schema: {problem}", is_error=True)
        elif await self._allowed(run, tool, history, call):
            result, denied = await self._run_tool(run, tool, history, call)
        else:
            result, denied = ToolResult(str(NotAllowed()), is_error=True), True
        text = result.text
        if len(text) > MAX_RESULT:
            text = f"{text[:MAX_RESULT]}\n\n[Cut off: showing {MAX_RESULT} of {len(text)} characters]"
        block = {
            "type": "tool_result",
            "id": call["id"],
            "text": text,
            "is_error": result.is_error,
            "denied": denied,
            "files": [{"id": f.id, "name": f.name, "size": f.size} for f in result.files],
        }
        run.emit(**{**block, "type": "tool_end", "text": text[:2000]})
        return block

    async def _question(self, run: Run, arguments: Any) -> ToolResult:
        if problem := invalid_input(ASK_USER_SPEC.schema, arguments):
            return ToolResult(f"The arguments don't match the tool's schema: {problem}", is_error=True)
        if run.asked >= MAX_QUESTIONS:
            text = "You can't ask anything more. Finish without it, or say in one sentence what was unclear."
            return ToolResult(text, is_error=True)
        asked = Question.model_validate(arguments)
        await self.notifications.ask(run.conversation_id, asked.question)
        return ToolResult(await run.question(asked.question, asked.options))

    async def _allowed(
        self, run: Run, tool: Tool, history: list[HistoryMessage], call: dict[str, Any]
    ) -> bool:
        note: str | None = None
        if callable(tool.ask):
            note = tool.ask(call["input"], history)
        elif tool.ask:
            note = ""
        if note is None:
            return True
        if (origin := tool.origin) and not origin.every_time:
            allowed = await self.connectors.allowed_tools(run.user_id)
            if origin.name in allowed.get(origin.connector_id, []):
                return True
        if tool.preview:
            note = await tool.preview(call["input"])
        await self.notifications.ask(run.conversation_id, NEEDS_YES)
        return await run.ask(call, note, tool.origin)

    async def _run_tool(
        self, run: Run, tool: Tool, history: list[HistoryMessage], call: dict[str, Any]
    ) -> tuple[ToolResult, bool]:
        """Returns the result, and whether the user refused the call."""
        context = CallContext(self, run, tool, history, call)
        try:
            async with context.limit:
                result = await tool.run(context, call["input"])
            return ToolResult(result) if isinstance(result, str) else result, False
        except TimeoutError:
            return ToolResult("The tool took too long and was stopped.", is_error=True), False
        except ToolError as exc:
            if isinstance(exc, SignInRequired) and (origin := tool.origin):
                notice = Notice(origin.connector_id, origin.connector, "sign_in", "Sign in to use it.")
                run.emit("connector", **asdict(notice))
            elif isinstance(exc, SignInRequired) and (
                plugin := self.connectors.accounts.plugins.get(tool.plugin)
            ):
                await self.connectors.accounts.forget(run.user_id, tool.plugin)
                notice = Notice(
                    f"plugin:{plugin.name}", plugin.label or plugin.name, "sign_in", "Sign in to use it."
                )
                run.emit("connector", **asdict(notice))
            return ToolResult(str(exc), is_error=True), isinstance(exc, NotAllowed)
        except Exception as exc:
            logger.exception("Tool %s failed", tool.name)
            return ToolResult(f"The tool failed: {type(exc).__name__}: {exc}", is_error=True), False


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
