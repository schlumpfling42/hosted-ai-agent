"""What a plugin author needs. See examples/plugins/word_count.py for a complete plugin."""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel

from ..db import StoredFile
from ..providers.base import HistoryMessage


@dataclass
class ToolResult:
    text: str
    files: list[StoredFile] = field(default_factory=list)
    is_error: bool = False


class ToolContext(Protocol):
    """What a tool may do. It is limited to one user's one conversation."""

    user_id: str
    conversation_id: str

    async def save_file(self, name: str, data: bytes, mime: str | None = None) -> StoredFile:
        """Store a generated file. The user gets a download link if you return it in ToolResult.files."""
        ...

    async def list_files(self) -> list[StoredFile]:
        """Files uploaded to or generated in this conversation."""
        ...

    async def read_file(self, file_id: str) -> bytes:
        """Raises ToolError if the file isn't in this conversation."""
        ...

    async def read_text(self, file_id: str) -> str:
        """The text extracted from the file, or an empty string."""
        ...


class ToolError(Exception):
    """A failure to report to the model, in words that help it recover."""


Handler = Callable[[ToolContext, Any], Awaitable[ToolResult | str]]
Ask = bool | Callable[[dict[str, Any], list[HistoryMessage]], str | None]
"""Whether the user has to allow a call first. A function gets the arguments and the chat so far, and returns
what to tell the user, or None if there is no need to ask."""


@dataclass(frozen=True)
class ConnectorTool:
    """Where a connector's tool comes from. The user can allow one for good."""

    connector_id: str
    connector: str
    name: str


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]
    run: Handler
    """Gets the context and the checked arguments as a dict."""
    ask: Ask = False
    origin: ConnectorTool | None = None


def tool(
    name: str, description: str, *, ask: Ask = False
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Mark a plugin method as a tool. Its last parameter must be annotated with a pydantic model.

    Set `ask` for a tool that the user should allow each time, such as one that sends something."""

    def mark(function: Callable[..., Any]) -> Callable[..., Any]:
        function.__tool__ = (name, description, ask)
        return function

    return mark


class Plugin:
    """Subclass this, and mark methods with @tool. Methods may be async or not; others run in a thread."""

    name: str = ""

    def __init__(self, config: dict[str, Any]) -> None:
        """`config` is this plugin's section of config.yaml, without `enabled`."""
        self.config = config

    async def startup(self) -> None: ...

    async def shutdown(self) -> None: ...

    def tools(self) -> list[Tool]:
        methods = inspect.getmembers(self, lambda m: hasattr(m, "__tool__"))
        return [_from_method(method) for _, method in methods]


def _from_method(method: Callable[..., Any]) -> Tool:
    name, description, ask = method.__tool__
    *_, last = inspect.signature(method, eval_str=True).parameters.values()
    model = last.annotation
    if not (inspect.isclass(model) and issubclass(model, BaseModel)):
        raise TypeError(f"Tool {name!r}: annotate the last parameter with a pydantic model")

    async def run(context: ToolContext, arguments: dict[str, Any]) -> ToolResult | str:
        parsed = model.model_validate(arguments)
        if inspect.iscoroutinefunction(method):
            return await method(context, parsed)
        return await asyncio.to_thread(method, context, parsed)

    return Tool(name=name, description=description, schema=model.model_json_schema(), run=run, ask=ask)
