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
    history: list[HistoryMessage]
    """The chat so far."""
    time_zone: str
    """Where the person is, such as Europe/Berlin."""

    async def account(self) -> dict[str, Any]:
        """What finish_sign_in returned for this user. Only for an AccountPlugin. Raises SignInRequired."""
        ...

    async def ask(self, note: str) -> None:
        """Wait until the user allows this call. Raises NotAllowed if they don't. Use this instead of `ask=`
        when the question depends on something that the tool has to look up first."""
        ...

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


class SignInRequired(ToolError):
    """The user has to sign in to the plugin's service, for the first time or again."""

    def __init__(self) -> None:
        super().__init__("The user has to sign in first, on the Connectors page. Tell them, and stop there.")


class NotAllowed(ToolError):
    """The user did not allow the call."""

    def __init__(self) -> None:
        super().__init__(
            "The user did not allow this call, so it was not made. Don't repeat it or look for a way "
            "around it. Go on without it, or ask what they want instead."
        )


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
    every_time: bool = False
    """The user has to allow each call, and can't allow the tool for good."""


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]
    run: Handler
    """Gets the context and the checked arguments as a dict."""
    ask: Ask = False
    origin: ConnectorTool | None = None
    plugin: str = ""
    """The plugin that it comes from. The loader fills it in."""
    preview: Callable[[dict[str, Any]], Awaitable[str]] | None = None
    """Says what the arguments stand for, when the user is asked."""


OUTSIDE_TOOLS = ("web_search", "read_web_page", "read_note")


def has_outside_text(history: list[HistoryMessage]) -> bool:
    """Whether a web page or a connector had a chance to talk the agent into something.

    Notes count too, because a scheduled task may have written one from mail."""
    return any(
        b["type"] == "tool_call" and (b["name"] in OUTSIDE_TOOLS or "__" in b["name"])
        for message in history
        for b in message.blocks
    )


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


class AccountPlugin(Plugin):
    """A plugin for a service where each user has their own account. It is listed on the Connectors page,
    where people sign in, and its tools get the account from `context.account()`."""

    label: str = ""
    """What people know the service as."""

    def sign_in_url(self, redirect_uri: str, state: str) -> str:
        """Where to send the user. The service sends them back to redirect_uri with `code` and `state`."""
        raise NotImplementedError

    async def finish_sign_in(self, redirect_uri: str, code: str) -> dict[str, Any]:
        """Exchange the code for what the tools need. It is stored encrypted, and must fit in JSON."""
        raise NotImplementedError

    async def spoken_names(self, account: dict[str, Any]) -> list[str]:
        """Names that the user is likely to say, the most likely first. They help to understand speech."""
        return []

    async def sign_out(self, account: dict[str, Any]) -> None:
        """Tell the service that the account is no longer used, if it wants to know."""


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
