"""Lets the agent look at the conversation's files."""

from pydantic import BaseModel, Field

from .base import Plugin, ToolContext, tool

PAGE = 40_000


class ListFiles(BaseModel):
    pass


class ReadFile(BaseModel):
    file_id: str
    offset: int = Field(default=0, ge=0, description="Character to start from")


class FilesPlugin(Plugin):
    name = "files"

    @tool("list_files", "List the files that were uploaded to or generated in this conversation.")
    async def list_files(self, context: ToolContext, args: ListFiles) -> str:
        files = await context.list_files()
        lines = [f"{f.id}  {f.name}  ({f.mime}, {f.size} bytes, {f.origin})" for f in files]
        return "\n".join(lines) or "There are no files in this conversation."

    @tool(
        "read_file",
        "Read the text of a file in this conversation: PDF, Word, Excel, PowerPoint, and any text format. "
        "Long files come in parts; pass the offset that the previous part gives.",
    )
    async def read_file(self, context: ToolContext, args: ReadFile) -> str:
        text = await context.read_text(args.file_id)
        if not text:
            return "This file has no readable text. It may be an image or a scan."
        part = text[args.offset : args.offset + PAGE]
        end = args.offset + len(part)
        more = f"\n\n[Continues. Next offset: {end} of {len(text)}]" if end < len(text) else ""
        return part + more
