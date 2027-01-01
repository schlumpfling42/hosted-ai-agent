"""The HTTP API that the web page uses."""

import json
import logging
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from mcp.client.oauth import OAuthError, PreRegistrationRequiredError
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import case, or_, select, update

from .accounts import SignInError
from .auth import Identity, current
from .connectors import Connector
from .db import Conversation, Message, PlainText, Schedule, StoredFile, now
from .files import FileTooLarge
from .notes import MAX_NOTE, Note, NoteChanged, NoteError
from .notifications import kind, path
from .providers.base import IMAGE_TYPES
from .push import Address, PushError
from .quick import CONTINUED, INSTRUCTIONS, PHOTO_INSTRUCTIONS
from .schedules import Change, ScheduleError, is_paused, local_time
from .speech import FORMATS, SpeechError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
Me = Annotated[Identity, Depends(current)]
INLINE_TEXT = 20_000
MAX_SPEECH_BYTES = 10_000_000


@router.get("/config")
async def get_config(request: Request, me: Me) -> dict[str, Any]:
    app = request.app.state.settings.app
    return {
        "models": [{"id": m.id, "label": m.label or m.id, "vision": m.vision} for m in app.models],
        "default_model": app.default_model,
        "voice": request.app.state.speech.enabled,
        "voice_language": request.app.state.speech.language or "",
        "push_key": request.app.state.notifications.sender.key,
        "plugins": [
            {"name": p.name, "tools": [{"name": t.name, "description": t.description} for t in p.tools()]}
            for p in request.app.state.plugins
        ],
    }


# --- Conversations ---


class NewConversation(BaseModel):
    model_id: str | None = None
    quick: bool = False


class ConversationChange(BaseModel):
    title: PlainText | None = Field(default=None, min_length=1, max_length=200)
    model_id: str | None = None
    quick: Literal[False] | None = None
    """Turns a finished quick prompt, or the result of a scheduled task, into a normal chat."""
    unread: Literal[False] | None = None
    """The person has seen what is new in it."""


class NewMessage(BaseModel):
    text: PlainText = Field(default="", max_length=400_000)
    file_ids: list[str] = Field(default=[], max_length=20)
    time_zone: str = Field(default="", max_length=64)
    """Where the person is, such as Europe/Berlin. It decides what "today" and "at three" mean."""


def _summary(request: Request, c: Conversation) -> dict[str, Any]:
    run = request.app.state.runs.active.get(c.id)
    return {
        "id": c.id,
        "title": c.title,
        "model_id": c.model_id,
        "updated_at": c.updated_at,
        "running": run is not None,
        "waiting": bool(run and run.waiting),
        "quick": c.quick,
        "note": c.note,
        "unread": c.unread,
    }


def _check_model(request: Request, model_id: str) -> None:
    if request.app.state.settings.app.model(model_id) is None:
        raise HTTPException(422, "That model is not configured")


async def _conversation(request: Request, me: Identity, conversation_id: str) -> Conversation:
    async with request.app.state.db.session() as session:
        found = await session.get(Conversation, conversation_id)
    if found is None or found.user_id != me.user.id:
        raise HTTPException(404, "Conversation not found")
    return found


@router.get("/conversations")
async def list_conversations(request: Request, me: Me) -> list[dict[str, Any]]:
    async with request.app.state.db.session() as session:
        rows = await session.scalars(
            select(Conversation)
            .where(Conversation.user_id == me.user.id, Conversation.quick.is_(False))
            .order_by(Conversation.updated_at.desc())
            .limit(500)
        )
        return [_summary(request, c) for c in rows]


@router.get("/quick")
async def list_quick_prompts(request: Request, me: Me) -> list[dict[str, Any]]:
    """What people asked for in quick prompts, and what came of it."""
    async with request.app.state.db.session() as session:
        rows = await session.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == me.user.id,
                Conversation.quick.is_(True),
                Conversation.schedule_id.is_(None),
                Conversation.outcome.is_not(None),
            )
            .order_by(Conversation.created_at.desc())
            .limit(200)
        )
        conversations = list(rows)
    return await _quick_entries(request, conversations)


async def _quick_entries(request: Request, conversations: list[Conversation]) -> list[dict[str, Any]]:
    """`files` is how many go when the entry is deleted."""
    files = await request.app.state.files.count_belonging([c.id for c in conversations])
    return [{**_quick_entry(request, c), "files": files.get(c.id, 0)} for c in conversations]


def _quick_entry(request: Request, c: Conversation) -> dict[str, Any]:
    entry = _summary(request, c)
    outcome, note = c.outcome, c.note
    if outcome == "running" and not entry["running"]:
        outcome, note = "stopped", "The service was restarted before this was finished."
    return {**entry, "outcome": outcome, "note": note, "created_at": c.created_at}


@router.post("/conversations", status_code=201)
async def create_conversation(body: NewConversation, request: Request, me: Me) -> dict[str, Any]:
    app = request.app.state.settings.app
    model_id = body.model_id or app.default_model
    _check_model(request, model_id)
    async with request.app.state.db.session.begin() as session:
        conversation = Conversation(
            user_id=me.user.id, model_id=model_id, system_prompt=app.system_prompt, quick=body.quick
        )
        session.add(conversation)
    return _summary(request, conversation)


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, request: Request, me: Me) -> dict[str, Any]:
    conversation = await _conversation(request, me, conversation_id)
    # Read the run first. If it ends in between, its messages are already in the list.
    run = request.app.state.runs.active.get(conversation_id)
    async with request.app.state.db.session() as session:
        rows = await session.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.seq)
        )
        messages = [
            {"id": m.id, "role": m.role, "blocks": _visible(m.blocks), "created_at": m.created_at}
            for m in rows
        ]
    if conversation.quick:
        [entry] = await _quick_entries(request, [conversation])
    else:
        entry = _summary(request, conversation)
    return {**entry, "messages": messages, "run_id": run.id if run else None}


def _visible(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    shown = []
    for block in blocks:
        if block["type"] == "context":
            continue
        limit = {"file": 0, "tool_result": 2000}.get(block["type"])
        shown.append(block if limit is None else {**block, "text": block["text"][:limit]})
    return shown


@router.patch("/conversations/{conversation_id}")
async def change_conversation(
    conversation_id: str, body: ConversationChange, request: Request, me: Me
) -> dict[str, Any]:
    await _conversation(request, me, conversation_id)
    if body.model_id:
        _check_model(request, body.model_id)
    async with request.app.state.db.session.begin() as session:
        conversation = await session.get(Conversation, conversation_id)
        conversation.title = body.title or conversation.title
        conversation.model_id = body.model_id or conversation.model_id
        if body.unread is False:
            conversation.unread = False
        if body.quick is False and conversation.quick:
            if conversation_id in request.app.state.runs.active:
                raise HTTPException(409, "The agent is still working on this")
            conversation.quick, conversation.updated_at = False, now()
            conversation.schedule_id, conversation.unread = None, False
    return _summary(request, conversation)


class Ticks(BaseModel):
    block: int = Field(ge=0)
    before: str
    after: str


def _without_ticks(text: str) -> str:
    return re.sub(r"\[[xX]\]", "[ ]", text)


@router.put("/conversations/{conversation_id}/messages/{message_id}/ticks", status_code=204)
async def tick_answer(conversation_id: str, message_id: str, body: Ticks, request: Request, me: Me) -> None:
    """Tick boxes in an answer. They are part of its text, so the agent sees them if the chat goes on."""
    await _conversation(request, me, conversation_id)
    if conversation_id in request.app.state.runs.active:
        raise HTTPException(409, "The agent is still working on this")
    async with request.app.state.db.session.begin() as session:
        message = await session.get(Message, message_id, with_for_update=True)
        if message is None or message.conversation_id != conversation_id or message.role != "assistant":
            raise HTTPException(404, "Answer not found")
        blocks = [dict(b) for b in message.blocks]
        if body.block >= len(blocks) or blocks[body.block]["type"] != "text":
            raise HTTPException(404, "Answer not found")
        if blocks[body.block]["text"] != body.before:
            raise HTTPException(409, "Something else was ticked in the meantime")
        if _without_ticks(body.before) != _without_ticks(body.after):
            raise HTTPException(422, "Only boxes can be changed in an answer")
        blocks[body.block]["text"] = body.after
        message.blocks = blocks


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: str, request: Request, me: Me) -> None:
    """The files that the agent made in it go with it, unless they are in another conversation too."""
    await _conversation(request, me, conversation_id)
    if run := request.app.state.runs.active.get(conversation_id):
        await request.app.state.runs.stop(run)
    await request.app.state.files.delete_conversations(Conversation.id == conversation_id)


@router.post("/conversations/{conversation_id}/messages", status_code=202)
async def send_message(conversation_id: str, body: NewMessage, request: Request, me: Me) -> dict[str, str]:
    """Save the message and start a run. Follow it at /api/runs/{run_id}/events."""
    state = request.app.state
    if not body.text.strip() and not body.file_ids:
        raise HTTPException(422, "Write a message or attach a file")
    conversation = await _conversation(request, me, conversation_id)
    model = state.settings.app.model(conversation.model_id)
    if model is None:
        raise HTTPException(409, "This chat's model is no longer configured. Pick another one.")

    blocks: list[dict[str, Any]] = []
    for file_id in dict.fromkeys(body.file_ids):
        file = await state.files.get(me.user.id, file_id)
        if file is None:
            raise HTTPException(404, "An attached file no longer exists")
        text = await state.files.text(file)
        if len(text) > INLINE_TEXT:
            text = f"{text[:INLINE_TEXT]}\n[Continues. Use read_file with offset {INLINE_TEXT} for the rest.]"
        blocks.append(
            {"type": "file", "file_id": file.id, "name": file.name, "mime": file.mime, "text": text}
        )
    photo = conversation.quick and any(b["mime"] in IMAGE_TYPES for b in blocks)
    if body.text.strip():
        blocks.append({"type": "text", "text": body.text})
    # Part of the message rather than the system prompt, so that earlier turns never change.
    blocks.append({"type": "context", "text": f"[Sent {local_time(now(), body.time_zone)}]"})
    if conversation.quick:
        if conversation.outcome:
            raise HTTPException(409, "This quick prompt is over. Continue it as a chat, or start a new one.")
        blocks.append({"type": "context", "text": PHOTO_INSTRUCTIONS if photo else INSTRUCTIONS})
    elif conversation.outcome:
        blocks.append({"type": "context", "text": CONTINUED})

    run = state.runs.reserve(
        me.user.id, conversation_id, quick=conversation.quick, photo=photo, time_zone=body.time_zone
    )
    if run is None:
        raise HTTPException(409, "The agent is still working on the last message")
    try:
        await state.files.link(conversation_id, body.file_ids)
        message = await state.runs.add_message(conversation_id, "user", blocks)
        async with state.db.session.begin() as session:
            changed = await session.get(Conversation, conversation_id)
            if message.seq == 0:
                title = " ".join(body.text.split()) or blocks[0]["name"]
                changed.title = title[: 200 if conversation.quick else 80]
            # A former quick prompt is told once that it is a chat now.
            changed.outcome = "running" if conversation.quick else None
            changed.note, changed.unread = "", False
        state.runs.start(run, model, conversation.system_prompt)
    except BaseException:
        state.runs.release(run)
        raise
    return {"run_id": run.id}


# --- History ---


@router.get("/history")
async def list_history(
    request: Request,
    me: Me,
    only: Annotated[Literal["chat", "quick", "scheduled", "file"] | None, Query(alias="kind")] = None,
    search: Annotated[PlainText, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=10_000)] = 100,
) -> dict[str, Any]:
    """Chats, quick prompts, results of scheduled tasks and files in one list, the newest first. `more` says
    whether there are older ones. Each part is read up to the limit, which is enough to merge them."""
    wanted = search.strip()
    found: list[tuple[datetime, dict[str, Any]]] = []
    rows: list[Conversation] = []
    async with request.app.state.db.session() as session:
        if only != "file":
            # A chat counts from its last message, and the others from when they were started.
            at = case((Conversation.quick, Conversation.created_at), else_=Conversation.updated_at)
            query = select(Conversation).where(
                Conversation.user_id == me.user.id,
                # A quick prompt without an outcome was never sent.
                or_(Conversation.quick.is_(False), Conversation.outcome.is_not(None)),
            )
            if only == "chat":
                query = query.where(Conversation.quick.is_(False))
            elif only:
                scheduled = Conversation.schedule_id.is_not(None)
                query = query.where(Conversation.quick, scheduled if only == "scheduled" else ~scheduled)
            if wanted:
                query = query.where(
                    or_(
                        Conversation.title.icontains(wanted, autoescape=True),
                        Conversation.note.icontains(wanted, autoescape=True),
                    )
                )
            rows = list(await session.scalars(query.order_by(at.desc()).limit(limit + 1)))
            ids = [c.id for c in rows]
            used = select(Message.conversation_id).where(Message.conversation_id.in_(ids), Message.seq == 0)
            filled = set(await session.scalars(used))
        if only in (None, "file"):
            query = select(StoredFile).where(StoredFile.user_id == me.user.id)
            if wanted:
                query = query.where(StoredFile.name.icontains(wanted, autoescape=True))
            stored = await session.scalars(query.order_by(StoredFile.created_at.desc()).limit(limit + 1))
            found += [(f.created_at, {**_file(f), "kind": "file"}) for f in stored]
    # This takes a connection of its own, so the one from above has to be free again.
    files = await request.app.state.files.count_belonging([c.id for c in rows])
    for c in rows:
        entry = _quick_entry(request, c) if c.quick else _summary(request, c)
        more = {"kind": kind(c), "path": path(c, entry["running"]), "files": files.get(c.id, 0)}
        found.append(
            (c.created_at if c.quick else c.updated_at, {**entry, **more, "empty": c.id not in filled})
        )
    found.sort(key=lambda item: item[0], reverse=True)
    return {"entries": [{**entry, "at": at} for at, entry in found[:limit]], "more": len(found) > limit}


# --- Notifications ---


class Seen(BaseModel):
    ids: list[str] = Field(max_length=500)


class NewSubscription(Address):
    greet: bool = False
    """Send a first message now, to find out whether it works."""


@router.get("/notifications")
async def list_notifications(request: Request, me: Me) -> list[dict[str, Any]]:
    """Everything that the person hasn't seen, and every question that is still open."""
    active = [r for r in request.app.state.runs.active.values() if r.user_id == me.user.id]
    waiting = {r.conversation_id for r in active if r.waiting}
    found = await request.app.state.notifications.list_for(
        me.user.id, waiting, {r.conversation_id for r in active}
    )
    return [
        {
            "id": c.id,
            "kind": kind(c),
            "path": path(c, c.id in waiting),
            "title": c.title,
            "note": "" if c.id in waiting else c.note,
            "waiting": c.id in waiting,
            "failed": c.outcome == "error",
            "updated_at": c.updated_at,
        }
        for c in found
    ]


@router.post("/notifications/seen", status_code=204)
async def mark_seen(body: Seen, request: Request, me: Me) -> None:
    """Takes ids, so that something that arrived a moment ago isn't marked by accident."""
    async with request.app.state.db.session.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.user_id == me.user.id, Conversation.id.in_(body.ids))
            .values(unread=False)
        )


@router.put("/push", status_code=204)
async def switch_push_on(body: NewSubscription, request: Request, me: Me) -> None:
    """Send push messages to this browser until it signs out."""
    try:
        await request.app.state.notifications.subscribe(me.session_id, body, body.greet)
    except PushError as exc:
        logger.warning("Could not switch on notifications: %s", exc)
        raise HTTPException(502, f"The test notification could not be sent. {exc}") from None


@router.delete("/push", status_code=204)
async def switch_push_off(request: Request, me: Me) -> None:
    await request.app.state.notifications.unsubscribe(me.session_id)


# --- Scheduled tasks ---

SHOWN_RESULTS = 10


async def _schedule(request: Request, me: Identity, schedule_id: str) -> Schedule:
    found = await request.app.state.schedules.get(me.user.id, schedule_id)
    if found is None:
        raise HTTPException(404, "Scheduled task not found")
    return found


@router.get("/schedules")
async def list_schedules(request: Request, me: Me) -> list[dict[str, Any]]:
    """Each task, with its newest results."""
    schedules = await request.app.state.schedules.list_for(me.user.id)
    results = {}
    async with request.app.state.db.session() as session:
        for s in schedules:
            newest = await session.scalars(
                select(Conversation)
                .where(Conversation.schedule_id == s.id)
                .order_by(Conversation.created_at.desc())
                .limit(SHOWN_RESULTS)
            )
            results[s.id] = list(newest)
    return [
        {
            "id": s.id,
            "title": s.title,
            "prompt": s.prompt,
            "timing": s.timing,
            "time_zone": s.time_zone,
            "paused": is_paused(s),
            "paused_until": s.paused_until if is_paused(s) else None,
            "next_run_at": s.next_run_at,
            "results": await _quick_entries(request, results[s.id]),
        }
        for s in schedules
    ]


@router.patch("/schedules/{schedule_id}", status_code=204)
async def change_schedule(schedule_id: str, body: Change, request: Request, me: Me) -> None:
    schedule = await _schedule(request, me, schedule_id)
    try:
        await request.app.state.schedules.change(schedule, body)
    except ScheduleError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/schedules/{schedule_id}/run", status_code=202)
async def run_schedule(schedule_id: str, request: Request, me: Me) -> dict[str, str]:
    schedule = await _schedule(request, me, schedule_id)
    return {"conversation_id": await request.app.state.schedules.run(schedule)}


@router.delete("/schedules/{schedule_id}/results", status_code=204)
async def clear_results(schedule_id: str, until: AwareDatetime, request: Request, me: Me) -> None:
    """`until` is when the newest result that the person saw began, so that a newer one isn't lost."""
    schedule = await _schedule(request, me, schedule_id)
    await request.app.state.schedules.clear(schedule, until.astimezone(UTC))


@router.delete("/schedules/{schedule_id}", status_code=204)
async def delete_schedule(schedule_id: str, request: Request, me: Me) -> None:
    await request.app.state.schedules.delete(await _schedule(request, me, schedule_id))


# --- Runs ---


def _run(request: Request, me: Identity, run_id: str) -> Any:
    run = request.app.state.runs.runs.get(run_id)
    if run is None or run.user_id != me.user.id:
        raise HTTPException(404, "Run not found")
    return run


@router.get("/runs/{run_id}/events")
async def run_events(run_id: str, request: Request, me: Me) -> StreamingResponse:
    """Server-sent events. A browser that reconnects continues after the last event that it got."""
    run = _run(request, me, run_id)
    last = request.headers.get("last-event-id", "")

    async def lines() -> Any:
        async for item in run.follow(int(last) + 1 if last.isdigit() else 0):
            if item is None:
                yield ": still here\n\n"
            else:
                yield f"id: {item[0]}\ndata: {json.dumps(item[1])}\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(lines(), media_type="text/event-stream", headers=headers)


@router.post("/runs/{run_id}/stop", status_code=204)
async def stop_run(run_id: str, request: Request, me: Me) -> None:
    run = _run(request, me, run_id)
    run.ended_by_person = True
    await request.app.state.runs.stop(run)


class ApprovalAnswer(BaseModel):
    decision: Literal["once", "always", "deny"]


@router.post("/runs/{run_id}/approvals/{approval_id}", status_code=204)
async def answer_approval(
    run_id: str, approval_id: str, body: ApprovalAnswer, request: Request, me: Me
) -> None:
    run = _run(request, me, run_id)
    if not await request.app.state.runs.answer(run, approval_id, body.decision):
        raise HTTPException(409, "This question has already been answered")


class Reply(BaseModel):
    text: PlainText = Field(min_length=1, max_length=4000)


@router.post("/runs/{run_id}/questions/{question_id}", status_code=204)
async def answer_question(run_id: str, question_id: str, body: Reply, request: Request, me: Me) -> None:
    if not body.text.strip():
        raise HTTPException(422, "Write an answer")
    if not request.app.state.runs.reply(_run(request, me, run_id), question_id, body.text.strip()):
        raise HTTPException(409, "This question is no longer open")


# --- Voice ---


@router.post("/speech")
async def transcribe_speech(request: Request, me: Me) -> dict[str, str]:
    """The request body is the recording. It is not stored."""
    speech = request.app.state.speech
    if not speech.enabled:
        raise HTTPException(404, "Voice input is not set up on this server")
    mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if mime not in FORMATS:
        raise HTTPException(415, "This recording format is not supported")
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_SPEECH_BYTES:
            raise HTTPException(413, "The recording is too long")
    if not audio:
        raise HTTPException(422, "The recording is empty")
    try:
        return {"text": await speech.transcribe(me.user.id, bytes(audio), mime)}
    except SpeechError as exc:
        raise HTTPException(502, str(exc)) from exc


# --- Files ---


def _file(f: StoredFile) -> dict[str, Any]:
    return {
        "id": f.id,
        "name": f.name,
        "mime": f.mime,
        "size": f.size,
        "origin": f.origin,
        "created_at": f.created_at,
    }


@router.get("/files")
async def list_files(request: Request, me: Me, conversation_id: str | None = None) -> list[dict[str, Any]]:
    return [_file(f) for f in await request.app.state.files.list_for(me.user.id, conversation_id)]


@router.post("/files", status_code=201)
async def upload_file(
    request: Request, me: Me, filename: Annotated[str, Query(min_length=1, max_length=500)]
) -> dict[str, Any]:
    """The request body is the file itself, so that the size limit applies while it arrives."""
    try:
        return _file(await request.app.state.files.save_stream(me.user.id, filename, request.stream()))
    except FileTooLarge:
        limit = request.app.state.settings.max_upload_mb
        raise HTTPException(413, f"The file is over {limit} MB, or your storage is full") from None


@router.get("/files/{file_id}/content")
async def download_file(file_id: str, request: Request, me: Me) -> FileResponse:
    file = await request.app.state.files.get(me.user.id, file_id)
    if file is None:
        raise HTTPException(404, "File not found")
    # Always a download. Showing an uploaded or generated page here would let it act as the user.
    # Pictures keep their type, so that the web UI can show them.
    media_type = file.mime if file.mime in IMAGE_TYPES else "application/octet-stream"
    return FileResponse(request.app.state.files.path(file), media_type=media_type, filename=file.name)


@router.delete("/files/{file_id}", status_code=204)
async def delete_file(file_id: str, request: Request, me: Me) -> None:
    if not await request.app.state.files.delete(me.user.id, file_id):
        raise HTTPException(404, "File not found")


# --- Notes ---


class NoteText(BaseModel):
    text: PlainText = Field(max_length=MAX_NOTE)
    version: str
    """The version that was changed. It is refused if there is a newer one."""


def _note(note: Note) -> dict[str, Any]:
    return {
        "id": note.file.id,
        "name": note.file.name,
        "title": note.title,
        "generated": note.file.origin == "generated",
        "changed_at": note.changed_at,
        "version": note.version,
        "done": note.done,
        "open": len(note.open),
        "next": note.open[0] if note.open else "",
    }


async def _find_note(request: Request, me: Identity, note_id: str) -> Note:
    found = await request.app.state.notes.get(me.user.id, note_id)
    if found is None:
        raise HTTPException(404, "Note not found")
    return found


@router.get("/notes")
async def list_notes(request: Request, me: Me) -> list[dict[str, Any]]:
    """The Markdown files that were changed last, without their text."""
    return [_note(n) for n in await request.app.state.notes.list_for(me.user.id)]


@router.get("/notes/{note_id}")
async def get_note(note_id: str, request: Request, me: Me) -> dict[str, Any]:
    note = await _find_note(request, me, note_id)
    return {**_note(note), "text": note.text}


@router.put("/notes/{note_id}")
async def save_note(note_id: str, body: NoteText, request: Request, me: Me) -> dict[str, Any]:
    note = await _find_note(request, me, note_id)
    if note.version != body.version:
        raise HTTPException(409, str(NoteChanged()))
    try:
        note = await request.app.state.notes.save(note, body.text)
    except NoteError as exc:
        raise HTTPException(409 if isinstance(exc, NoteChanged) else 422, str(exc)) from None
    return {**_note(note), "text": note.text}


# --- Connectors ---


class NewConnector(BaseModel):
    label: PlainText = Field(min_length=1, max_length=80)
    url: PlainText = Field(min_length=1, max_length=2000)


class ConnectorChange(BaseModel):
    enabled: bool


async def _connector(request: Request, me: Identity, connector_id: str) -> Connector:
    found = await request.app.state.connectors.get(me.user.id, connector_id)
    if found is None:
        raise HTTPException(404, "Connector not found")
    return found


@router.get("/connectors")
async def list_connectors(request: Request, me: Me) -> list[dict[str, Any]]:
    service = request.app.state.connectors
    allowed = await service.allowed_tools(me.user.id)
    return [
        {
            "id": c.id,
            "label": c.label,
            "enabled": c.enabled,
            "shared": c.shared,
            "plugin": c.plugin is not None,
            "url": None if c.shared else c.url,
            "uses_oauth": c.uses_oauth,
            "status": await service.status(me.user.id, c),
            "allowed_tools": allowed.get(c.id, []),
        }
        for c in await service.list_for(me.user.id)
    ]


@router.post("/connectors", status_code=201)
async def add_connector(body: NewConnector, request: Request, me: Me) -> dict[str, str]:
    try:
        return {"id": (await request.app.state.connectors.add(me.user.id, body.label, body.url)).id}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.patch("/connectors/{connector_id}", status_code=204)
async def change_connector(connector_id: str, body: ConnectorChange, request: Request, me: Me) -> None:
    await _connector(request, me, connector_id)
    await request.app.state.connectors.set_enabled(me.user.id, connector_id, body.enabled)


@router.delete("/connectors/{connector_id}/allowed-tools", status_code=204)
async def ask_again(connector_id: str, request: Request, me: Me) -> None:
    await request.app.state.connectors.ask_again(me.user.id, connector_id)


@router.delete("/connectors/{connector_id}", status_code=204)
async def remove_connector(connector_id: str, request: Request, me: Me) -> None:
    connector = await _connector(request, me, connector_id)
    if connector.shared:
        raise HTTPException(403, "This connector is set up by the server's operator. You can switch it off.")
    await request.app.state.connectors.remove(me.user.id, connector)


@router.post("/connectors/{connector_id}/sign-in")
async def sign_in_connector(connector_id: str, request: Request, me: Me) -> dict[str, str]:
    connector = await _connector(request, me, connector_id)
    if not connector.uses_oauth:
        raise HTTPException(409, "This connector doesn't use a sign-in")
    try:
        return {"url": await request.app.state.connectors.start_sign_in(me.user.id, me.session_id, connector)}
    except PreRegistrationRequiredError as exc:
        raise HTTPException(
            409,
            f"{exc.issuer} only accepts registered apps. Register one there with the redirect address "
            f"{exc.redirect_uri}, and add it to mcp_servers in config.yaml.",
        ) from None
    except OAuthError as exc:
        raise HTTPException(502, f"Could not start the sign-in: {exc}") from None


@router.post("/connectors/{connector_id}/sign-out", status_code=204)
async def sign_out_connector(connector_id: str, request: Request, me: Me) -> None:
    await request.app.state.connectors.sign_out(me.user.id, await _connector(request, me, connector_id))


@router.get("/connectors/plugins/{plugin}/callback")
async def plugin_callback(
    plugin: str, request: Request, me: Me, code: str = "", state: str = ""
) -> RedirectResponse:
    page = f"{request.app.state.settings.base_path}/connectors"
    try:
        accounts = request.app.state.connectors.accounts
        await accounts.finish_sign_in(me.user.id, me.session_id, plugin, code, state)
    except SignInError:
        return RedirectResponse(f"{page}?error=connector_failed", 303)
    return RedirectResponse(page, 303)


@router.get("/connectors/oauth/{kind}/{issuer}/callback")
async def connector_callback(kind: str, issuer: str, request: Request, me: Me) -> RedirectResponse:
    if kind not in request.app.state.connectors.apps:
        raise HTTPException(404)
    # Behind a proxy, the request's own scheme and host are not the ones that the browser used.
    settings = request.app.state.settings
    url = f"{settings.origin}{request.url.path}?{request.url.query}"
    try:
        await request.app.state.connectors.finish_sign_in(kind, url, me.user.id, me.session_id)
    except OAuthError as exc:
        logger.warning("A connector's sign-in failed: %s", exc)
        return RedirectResponse(f"{settings.base_path}/connectors?error=connector_failed", 303)
    return RedirectResponse(f"{settings.base_path}/connectors", 303)
