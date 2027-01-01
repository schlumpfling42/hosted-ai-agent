"""Notes: every Markdown file that a person has, whatever made it. The app shows them, and people tick things
off and edit them there. The agent can change them too, also from another chat than where they come from."""

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from markdown_it import MarkdownIt
from pydantic import BaseModel, Field

from .db import PlainText, StoredFile
from .files import FileService, FileTooLarge
from .plugins.base import Plugin, ToolContext, ToolError, tool

MAX_NOTE = 400_000
SHOWN = 20
_PARSER = MarkdownIt("commonmark")
_TASK = re.compile(r"\[([ xX])\]\s+(?=\S)")


class NoteError(ValueError):
    """Why a note can't be changed, in words for the person."""


class NoteChanged(NoteError):
    def __init__(self) -> None:
        super().__init__("This note was changed somewhere else in the meantime.")


@dataclass
class Note:
    file: StoredFile
    title: str
    version: str
    """Changes with the text, so that nobody overwrites what they haven't seen."""
    changed_at: datetime
    text: str
    done: int
    open: list[str]
    """What is still to do, in its order."""


def is_note(file: StoredFile) -> bool:
    return file.name.lower().endswith((".md", ".markdown")) and file.size <= MAX_NOTE


def _plain(text: str) -> str:
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text.partition("\n")[0])
    return re.sub(r"[*`~]+|\\(?=\W)", "", text).strip()


def _outline(text: str) -> tuple[str, int, list[str]]:
    """The heading that it starts with, how many boxes are ticked, and what is open."""
    title, done, left = "", 0, []
    tokens = _PARSER.parse(text)
    if len(tokens) > 1 and tokens[0].type == "heading_open":
        title = _plain(tokens[1].content)
    for index, token in enumerate(tokens[2:], 2):
        if token.type != "inline" or tokens[index - 2].type != "list_item_open":
            continue
        if box := _TASK.match(token.content):
            if box[1] == " ":
                left.append(_plain(token.content[box.end() :]))
            else:
                done += 1
    return title, done, left


class NoteService:
    def __init__(self, files: FileService) -> None:
        self.files = files
        self._lock = asyncio.Lock()

    async def list_for(self, user_id: str, limit: int = SHOWN) -> list[Note]:
        """Those that were changed last come first."""
        found = []
        for file in await self.files.list_for(user_id):
            if is_note(file) and self.files.path(file).exists():
                found.append((self._changed_at(file), file))
        found.sort(key=lambda entry: entry[0], reverse=True)
        return [await self._read(file) for _, file in found[:limit]]

    async def get(self, user_id: str, note_id: str) -> Note | None:
        file = await self.files.get(user_id, note_id)
        if file is None or not is_note(file) or not self.files.path(file).exists():
            return None
        return await self._read(file)

    async def save(self, note: Note, text: str, conversation_id: str | None = None) -> Note:
        """Raises NoteChanged if `note` isn't the newest version. A conversation that changes a note uses it
        from then on, so the note outlives the one that it was made in."""
        if len(text.encode()) > MAX_NOTE:
            raise NoteError("This note is too long.")
        async with self._lock:
            newest = await self.get(note.file.user_id, note.file.id)
            if newest is None:
                raise NoteError("This note no longer exists.")
            if newest.version != note.version:
                raise NoteChanged
            if text == newest.text:
                return newest
            try:
                file = await self.files.replace_text(newest.file, text)
            except FileTooLarge:
                raise NoteError("Your storage is full.") from None
            if conversation_id:
                await self.files.link(conversation_id, [file.id])
            return await self._read(file)

    def _changed_at(self, file: StoredFile) -> datetime:
        return datetime.fromtimestamp(self.files.path(file).stat().st_mtime, UTC)

    async def _read(self, file: StoredFile) -> Note:
        text = await self.files.text(file)
        title, done, left = _outline(text)
        return Note(
            file=file,
            title=title or file.name.rpartition(".")[0].replace("_", " "),
            version=hashlib.sha256(text.encode()).hexdigest()[:16],
            changed_at=self._changed_at(file),
            text=text,
            done=done,
            open=left,
        )


# --- The agent's tools ---


class Nothing(BaseModel):
    pass


class NoteId(BaseModel):
    note_id: str = Field(description="The note's id from list_notes, or the id of a Markdown file")


class NoteChange(NoteId):
    old_text: PlainText = Field(
        default="",
        description="A part of the note exactly as it is now, which occurs only once. "
        "Leave it empty to add new_text at the end.",
    )
    new_text: PlainText = Field(description="What takes its place, in Markdown. Empty deletes the part.")


class NotesPlugin(Plugin):
    name = "notes"

    def __init__(self, service: NoteService) -> None:
        super().__init__({})
        self.service = service

    @tool(
        "list_notes",
        "List the person's notes, checklists and other Markdown files from all chats and scheduled tasks, "
        "the last changed first. Look here when they mention a list or a note of theirs.",
    )
    async def show(self, context: ToolContext, args: Nothing) -> str:
        lines = []
        for note in await self.service.list_for(context.user_id, 50):
            total = note.done + len(note.open)
            progress = f", {note.done} of {total} done" if total else ""
            lines.append(f"{note.file.id}  {note.title}  ({note.changed_at:%Y-%m-%d %H:%M} UTC{progress})")
        return "\n".join(lines) or "There are no notes. create_document with the format md makes one."

    @tool("read_note", "Read one of the person's notes or checklists.")
    async def read(self, context: ToolContext, args: NoteId) -> str:
        return (await self._find(context, args.note_id)).text or "This note is empty."

    @tool(
        "change_note",
        "Change one of the person's notes or checklists: add something, reword it, or tick it off by turning "
        "“- [ ]” into “- [x]”. Read the note first, and change only what was asked for.",
    )
    async def change(self, context: ToolContext, args: NoteChange) -> str:
        note = await self._find(context, args.note_id)
        if not args.old_text:
            text = f"{note.text.rstrip()}\n{args.new_text}\n".lstrip("\n")
        elif (count := note.text.count(args.old_text)) != 1:
            problem = "isn't in the note" if count == 0 else f"is in the note {count} times"
            raise ToolError(f"old_text {problem}. Read the note, and copy a part that occurs once.")
        else:
            text = note.text.replace(args.old_text, args.new_text)
        try:
            note = await self.service.save(note, text, context.conversation_id)
        except NoteError as exc:
            raise ToolError(str(exc)) from None
        return f"Changed “{note.title}”. {note.done} done, {len(note.open)} open."

    async def _find(self, context: ToolContext, note_id: str) -> Note:
        note = await self.service.get(context.user_id, note_id)
        if note is None:
            raise ToolError("There is no note with that id. Look it up with list_notes.")
        return note
