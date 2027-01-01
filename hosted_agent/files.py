"""Uploaded and generated files: bytes on disk, details in the database."""

import asyncio
import io
import logging
import mimetypes
import os
import re
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, delete, exists, func, or_, select
from sqlalchemy.orm import aliased

from .db import Conversation, ConversationFile, Database, StoredFile, new_id
from .plugins.base import ToolError
from .providers.base import IMAGE_TYPES

logger = logging.getLogger(__name__)
MAX_TEXT = 2_000_000
TEXT_TYPES = {
    f"application/{name}" for name in ("json", "xml", "yaml", "x-yaml", "javascript", "sql", "toml", "x-sh")
}


class FileTooLarge(Exception):
    pass


def _made_in(*columns: Any) -> Select[Any]:
    """Files that belong to a conversation: what the agent made there, and the photo of a quick prompt. What
    someone uploaded for a chat may have been on their Files page before, so it isn't part of the chat."""
    return (
        select(*columns)
        .select_from(ConversationFile)
        .join(StoredFile, StoredFile.id == ConversationFile.file_id)
        .join(Conversation, Conversation.id == ConversationFile.conversation_id)
        .where(
            or_(StoredFile.origin == "generated", and_(Conversation.quick, StoredFile.mime.in_(IMAGE_TYPES)))
        )
    )


class FileService:
    def __init__(self, db: Database, directory: Path, max_file_bytes: int, max_user_bytes: int) -> None:
        self.db = db
        self.directory = directory
        self.max_file_bytes = max_file_bytes
        self.max_user_bytes = max_user_bytes
        directory.mkdir(parents=True, exist_ok=True)

    async def save_stream(self, user_id: str, name: str, chunks: AsyncIterator[bytes]) -> StoredFile:
        """Store an upload without holding it in memory."""
        room = min(self.max_file_bytes, self.max_user_bytes - await self.used(user_id))
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=".upload-")
        size = 0
        try:
            with os.fdopen(descriptor, "wb") as target:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > room:
                        raise FileTooLarge
                    await asyncio.to_thread(target.write, chunk)
            return await self._add(user_id, name, None, size, "uploaded", Path(temporary))
        finally:
            Path(temporary).unlink(missing_ok=True)

    async def save_bytes(self, user_id: str, name: str, data: bytes, mime: str | None = None) -> StoredFile:
        """Store a generated file."""
        if len(data) > min(self.max_file_bytes, self.max_user_bytes - await self.used(user_id)):
            raise FileTooLarge
        temporary = self.directory / f".generated-{new_id()}"
        try:
            await asyncio.to_thread(temporary.write_bytes, data)
            return await self._add(user_id, name, mime, len(data), "generated", temporary)
        finally:
            temporary.unlink(missing_ok=True)

    async def _add(
        self, user_id: str, name: str, mime: str | None, size: int, origin: str, temporary: Path
    ) -> StoredFile:
        name = clean_name(name)
        mime = mime or mimetypes.guess_type(name)[0] or "application/octet-stream"
        file = StoredFile(id=new_id(), user_id=user_id, name=name, mime=mime[:255], size=size, origin=origin)
        path = self._path(file.id)
        path.parent.mkdir(exist_ok=True)
        os.replace(temporary, path)
        text = await asyncio.to_thread(extract_text, path, name, mime)
        if text:
            await asyncio.to_thread(self._text_path(file.id).write_text, text, "utf-8")
        async with self.db.session.begin() as session:
            session.add(file)
        return file

    async def replace_text(self, file: StoredFile, text: str) -> StoredFile:
        """Give a text file new content. It keeps its id, name and links."""
        data = text.encode()
        if len(data) - file.size > self.max_user_bytes - await self.used(file.user_id):
            raise FileTooLarge
        for path in (self._text_path(file.id), self._path(file.id)):
            temporary = self.directory / f".changed-{new_id()}"
            try:
                await asyncio.to_thread(temporary.write_bytes, data)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        async with self.db.session.begin() as session:
            found = await session.get(StoredFile, file.id)
            if found is None:  # Deleted just now, so don't leave its content behind.
                self._path(file.id).unlink(missing_ok=True)
                self._text_path(file.id).unlink(missing_ok=True)
                return file
            found.size = len(data)
        return found

    async def used(self, user_id: str) -> int:
        async with self.db.session() as session:
            query = select(func.coalesce(func.sum(StoredFile.size), 0)).where(StoredFile.user_id == user_id)
            return await session.scalar(query) or 0

    async def get(self, user_id: str, file_id: str) -> StoredFile | None:
        async with self.db.session() as session:
            return await session.scalar(
                select(StoredFile).where(StoredFile.id == file_id, StoredFile.user_id == user_id)
            )

    async def list_for(self, user_id: str, conversation_id: str | None = None) -> list[StoredFile]:
        query = select(StoredFile).where(StoredFile.user_id == user_id).order_by(StoredFile.created_at.desc())
        if conversation_id:
            query = query.join(ConversationFile, ConversationFile.file_id == StoredFile.id).where(
                ConversationFile.conversation_id == conversation_id
            )
        async with self.db.session() as session:
            return list(await session.scalars(query))

    async def link(self, conversation_id: str, file_ids: list[str]) -> None:
        async with self.db.session.begin() as session:
            for file_id in file_ids:
                await session.merge(ConversationFile(conversation_id=conversation_id, file_id=file_id))

    async def share(self, conversation_id: str, file_id: str) -> None:
        """Keep a file for this conversation too. One that is in no conversation any more stays on its own, so
        that it isn't deleted with a conversation that only changed it."""
        async with self.db.session() as session:
            used = await session.scalar(select(exists().where(ConversationFile.file_id == file_id)))
        if used:
            await self.link(conversation_id, [file_id])

    async def delete(self, user_id: str, file_id: str) -> bool:
        async with self.db.session.begin() as session:
            file = await session.get(StoredFile, file_id)
            if file is None or file.user_id != user_id:
                return False
            await session.delete(file)
        self._unlink(file_id)
        return True

    async def delete_conversations(self, *which: ColumnElement[bool]) -> None:
        """Delete these conversations, and the files that belong to them."""
        async with self.db.session.begin() as session:
            ids = list(await session.scalars(select(Conversation.id).where(*which)))
            other = aliased(ConversationFile)
            elsewhere = exists().where(
                other.file_id == ConversationFile.file_id, other.conversation_id.not_in(ids)
            )
            mine = _made_in(ConversationFile.file_id).where(
                ConversationFile.conversation_id.in_(ids), ~elsewhere
            )
            files = list(await session.scalars(mine.distinct()))
            await session.execute(delete(StoredFile).where(StoredFile.id.in_(files)))
            await session.execute(delete(Conversation).where(Conversation.id.in_(ids)))
        for file_id in files:
            self._unlink(file_id)

    async def count_belonging(self, conversation_ids: list[str]) -> dict[str, int]:
        """How many files would go with each of these conversations. Those without any are left out."""
        other = aliased(ConversationFile)
        elsewhere = exists().where(
            other.file_id == ConversationFile.file_id,
            other.conversation_id != ConversationFile.conversation_id,
        )
        query = (
            _made_in(ConversationFile.conversation_id, func.count())
            .where(ConversationFile.conversation_id.in_(conversation_ids), ~elsewhere)
            .group_by(ConversationFile.conversation_id)
        )
        async with self.db.session() as session:
            return {conversation_id: count for conversation_id, count in await session.execute(query)}

    def _unlink(self, file_id: str) -> None:
        self._path(file_id).unlink(missing_ok=True)
        self._text_path(file_id).unlink(missing_ok=True)

    def path(self, file: StoredFile) -> Path:
        return self._path(file.id)

    async def text(self, file: StoredFile) -> str:
        path = self._text_path(file.id)
        return await asyncio.to_thread(path.read_text, "utf-8") if path.exists() else ""

    def _path(self, file_id: str) -> Path:
        return self.directory / file_id[:2] / file_id

    def _text_path(self, file_id: str) -> Path:
        return self._path(file_id).with_suffix(".txt")


class ConversationFiles:
    """The ToolContext that plugins get. It reaches only the files of one conversation."""

    def __init__(self, files: FileService, user_id: str, conversation_id: str) -> None:
        self._files = files
        self.user_id = user_id
        self.conversation_id = conversation_id

    async def save_file(self, name: str, data: bytes, mime: str | None = None) -> StoredFile:
        try:
            file = await self._files.save_bytes(self.user_id, name, data, mime)
        except FileTooLarge:
            raise ToolError("The file is over the size limit, or the user's storage is full.") from None
        await self._files.link(self.conversation_id, [file.id])
        return file

    async def list_files(self) -> list[StoredFile]:
        return await self._files.list_for(self.user_id, self.conversation_id)

    async def read_file(self, file_id: str) -> bytes:
        return await asyncio.to_thread(self._files.path(await self._find(file_id)).read_bytes)

    async def read_text(self, file_id: str) -> str:
        return await self._files.text(await self._find(file_id))

    async def _find(self, file_id: str) -> StoredFile:
        for file in await self.list_files():
            if file.id == file_id:
                return file
        raise ToolError(f"There is no file with id {file_id!r} in this conversation. Use list_files.")


def clean_name(name: str) -> str:
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", name).strip(". ") or "file"
    stem, dot, extension = name.rpartition(".")
    if dot and len(extension) <= 10:
        return f"{stem[:180]}.{extension}"
    return name[:190]


def extract_text(path: Path, name: str, mime: str) -> str:
    """Best effort: a file that can't be read has no text, but is still stored."""
    try:
        return _extract(path, name.rpartition(".")[2].lower(), mime)[:MAX_TEXT].replace("\x00", "")
    except Exception as exc:
        logger.warning("No text extracted from a .%s file: %s", name.rpartition(".")[2], type(exc).__name__)
        return ""


def _extract(path: Path, extension: str, mime: str) -> str:
    # Opened as bytes, because these libraries reject paths without the extension that they expect.
    if extension == "pdf":
        from pypdf import PdfReader

        return "\n\n".join(page.extract_text() for page in PdfReader(path).pages).strip()
    if extension == "docx":
        from docx import Document
        from docx.table import Table

        parts = []
        for item in Document(io.BytesIO(path.read_bytes())).iter_inner_content():
            if isinstance(item, Table):
                parts += ["\t".join(cell.text for cell in row.cells) for row in item.rows]
            else:
                parts.append(item.text)
        return "\n".join(parts)
    if extension in ("xlsx", "xlsm"):
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True)
        parts = []
        for sheet in book:
            parts.append(f"# {sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                parts.append("\t".join("" if value is None else str(value) for value in row))
        return "\n".join(parts)
    if extension == "pptx":
        from pptx import Presentation

        parts = []
        for number, slide in enumerate(Presentation(io.BytesIO(path.read_bytes())).slides, 1):
            parts.append(f"# Slide {number}")
            parts += [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame]
        return "\n".join(parts)

    with path.open("rb") as file:
        data = file.read(MAX_TEXT * 4)
    if not (mime.startswith("text/") or mime in TEXT_TYPES) and b"\x00" in data[:8192]:
        return ""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace") if mime.startswith("text/") else ""
