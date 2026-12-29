"""A complete plugin. Copy it to the plugins/ folder and restart the service."""

from pydantic import BaseModel

from hosted_agent.plugins import Plugin, ToolContext, ToolResult, tool


class CountWords(BaseModel):
    file_id: str


class WordCountPlugin(Plugin):
    name = "word-count"

    @tool("count_words", "Count the words in one of the conversation's files, and save a short report.")
    async def count_words(self, context: ToolContext, args: CountWords) -> ToolResult:
        words = len((await context.read_text(args.file_id)).split())
        report = await context.save_file("word-count.txt", f"{words} words\n".encode())
        return ToolResult(f"The file has {words} words.", files=[report])
