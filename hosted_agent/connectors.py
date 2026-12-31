"""Connectors: MCP servers, and each user's sign-in to them.

There are two kinds. The operator lists shared ones in config.yaml. Users add their own by URL. The two kinds
have separate OAuth apps, because only the operator's may reach private addresses or start local processes.
"""

import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx2
from mcp import Client, StdioServerParameters
from mcp.client.oauth import (
    AuthContext,
    AuthorizationRequiredError,
    FileOAuthStore,
    OAuthApp,
    OAuthError,
    RegisteredClient,
    ServerSettings,
)
from mcp.client.streamable_http import streamable_http_client
from mcp.types import (
    ElicitationCapability,
    ElicitRequestFormParams,
    ElicitResult,
    FormElicitationCapability,
)
from sqlalchemy import delete, select

from .accounts import PluginAccounts
from .config import McpServerConfig, Settings
from .db import AllowedTool, ConnectorPreference, Database, UserConnector
from .network import PublicOnlyTransport
from .plugins.base import ConnectorTool, NotAllowed, SignInRequired, Tool, ToolContext, ToolError, ToolResult

logger = logging.getLogger(__name__)
CONNECT_SECONDS = 30
PREVIEW_SECONDS = 20
MAX_PREVIEW = 300


@dataclass
class Connector:
    id: str
    label: str
    enabled: bool
    url: str | None = None
    config: McpServerConfig | None = None
    """Set for the operator's connectors, and None for the user's own."""
    plugin: str | None = None
    """Set if this is a plugin that people sign in to, and not an MCP server."""

    @property
    def shared(self) -> bool:
        return self.config is not None or self.plugin is not None

    @property
    def uses_oauth(self) -> bool:
        return self.plugin is not None or self.url is not None and not (self.config and self.config.headers)


@dataclass
class Notice:
    connector_id: str
    label: str
    kind: str
    """sign_in or error"""
    message: str


@dataclass
class OpenConnectors:
    tools: dict[str, Tool] = field(default_factory=dict)
    notices: list[Notice] = field(default_factory=list)
    plugins_off: set[str] = field(default_factory=set)
    """Plugins that the user has switched off."""


class ConnectorService:
    def __init__(self, db: Database, settings: Settings, accounts: PluginAccounts) -> None:
        self.db = db
        self.accounts = accounts
        self.settings = settings
        self.servers = settings.app.mcp_servers
        self.private_ok = settings.allow_private_user_connectors
        store = FileOAuthStore(settings.data_dir / "oauth", encryption_key=settings.secret_key)
        callback = f"{settings.base_url}/api/connectors/oauth/%s/{{issuer_hash}}/callback"
        self.apps = {
            "shared": OAuthApp(
                "Hosted AI agent",
                store=store,
                redirect_uri=callback % "shared",
                server_settings=self._shared_settings,
            ),
            "personal": OAuthApp(
                "Hosted AI agent",
                store=store,
                redirect_uri=callback % "personal",
                server_settings=self._personal_settings,
                http_client_factory=None if self.private_ok else _public_client,
            ),
        }

    async def _shared_settings(self, context: AuthContext) -> ServerSettings | None:
        config = self.servers.get(context.account or "")
        if config is None or config.url is None:
            return None
        oauth = config.oauth
        return ServerSettings(
            client=RegisteredClient(
                issuer=oauth.issuer, client_id=oauth.client_id, client_secret=oauth.client_secret
            )
            if oauth
            else None,
            scopes=oauth.scopes if oauth else None,
            authorization_params=oauth.parameters if oauth else {},
            allow_insecure_http=config.url.startswith("http://"),
        )

    async def _personal_settings(self, context: AuthContext) -> ServerSettings | None:
        return ServerSettings(allow_insecure_http=True) if self.private_ok else None

    # --- Managing connectors ---

    async def list_for(self, user_id: str) -> list[Connector]:
        async with self.db.session() as session:
            own = list(await session.scalars(select(UserConnector).where(UserConnector.user_id == user_id)))
            rows = await session.scalars(
                select(ConnectorPreference).where(ConnectorPreference.user_id == user_id)
            )
            enabled = {row.connector_id: row.enabled for row in rows}
        shared = [
            Connector(name, c.label or name, enabled.get(name, c.enabled_by_default), c.url, c)
            for name, c in self.servers.items()
        ]
        # A name in config.yaml can't have a colon, so these ids are free.
        shared += [
            Connector(f"plugin:{name}", p.label or name, enabled.get(f"plugin:{name}", True), plugin=name)
            for name, p in self.accounts.plugins.items()
        ]
        return shared + [Connector(c.id, c.label, enabled.get(c.id, True), c.url) for c in own]

    async def get(self, user_id: str, connector_id: str) -> Connector | None:
        return next((c for c in await self.list_for(user_id) if c.id == connector_id), None)

    async def add(self, user_id: str, label: str, url: str) -> Connector:
        parts = urlsplit(url)
        schemes = ("http", "https") if self.private_ok else ("https",)
        if parts.scheme not in schemes or not parts.hostname or "@" in parts.netloc or parts.fragment:
            raise ValueError("Enter the server's full https:// address")
        async with self.db.session.begin() as session:
            row = UserConnector(user_id=user_id, label=label, url=url)
            session.add(row)
            await session.flush()
            return Connector(row.id, row.label, True, row.url)

    async def remove(self, user_id: str, connector: Connector) -> None:
        await self.sign_out(user_id, connector)
        await self.ask_again(user_id, connector.id)
        async with self.db.session.begin() as session:
            await session.execute(
                delete(UserConnector).where(
                    UserConnector.id == connector.id, UserConnector.user_id == user_id
                )
            )
            await session.execute(
                delete(ConnectorPreference).where(
                    ConnectorPreference.user_id == user_id, ConnectorPreference.connector_id == connector.id
                )
            )

    async def set_enabled(self, user_id: str, connector_id: str, enabled: bool) -> None:
        async with self.db.session.begin() as session:
            await session.merge(
                ConnectorPreference(user_id=user_id, connector_id=connector_id, enabled=enabled)
            )

    # --- Permission to use tools ---

    async def allowed_tools(self, user_id: str) -> dict[str, list[str]]:
        """The tools that need no question, by connector."""
        async with self.db.session() as session:
            rows = await session.scalars(
                select(AllowedTool).where(AllowedTool.user_id == user_id).order_by(AllowedTool.tool)
            )
            allowed: dict[str, list[str]] = {}
            for row in rows:
                allowed.setdefault(row.connector_id, []).append(row.tool)
            return allowed

    async def allow(self, user_id: str, origin: ConnectorTool) -> None:
        async with self.db.session.begin() as session:
            await session.merge(
                AllowedTool(user_id=user_id, connector_id=origin.connector_id, tool=origin.name)
            )

    async def ask_again(self, user_id: str, connector_id: str) -> None:
        async with self.db.session.begin() as session:
            await session.execute(
                delete(AllowedTool).where(
                    AllowedTool.user_id == user_id, AllowedTool.connector_id == connector_id
                )
            )

    # --- Signing in ---

    def _auth(self, user_id: str, connector: Connector) -> Any:
        app = self.apps["shared" if connector.shared else "personal"]
        return app.auth(connector.url, user_id=user_id, account=connector.id)

    async def status(self, user_id: str, connector: Connector) -> str:
        """none (no sign-in stored or needed), signed_in or expired"""
        if not connector.uses_oauth:
            return "none"
        if connector.plugin:
            return "signed_in" if await self.accounts.get(user_id, connector.plugin) else "none"
        state = (await self._auth(user_id, connector).status()).state
        return {"authorized": "signed_in", "expired": "expired"}.get(state, "none")

    async def start_sign_in(self, user_id: str, session_id: str, connector: Connector) -> str:
        """Returns the address to send the user to."""
        if connector.plugin:
            return self.accounts.start_sign_in(user_id, session_id, connector.plugin)
        request = await self._auth(user_id, connector).start_authorization(session_id=session_id)
        return request.url

    async def finish_sign_in(self, kind: str, callback_url: str, user_id: str, session_id: str) -> str:
        result = await self.apps[kind].finish_authorization(
            callback_url, user_id=user_id, session_id=session_id
        )
        connector_id = result.account or ""
        if connector_id:  # Whoever signs in wants to use it, also if it is off by default.
            await self.set_enabled(user_id, connector_id, True)
        return connector_id

    async def sign_out(self, user_id: str, connector: Connector) -> None:
        if connector.plugin:
            await self.accounts.sign_out(user_id, connector.plugin)
        elif connector.uses_oauth:
            await self._auth(user_id, connector).delete_tokens()

    # --- Using connectors ---

    @asynccontextmanager
    async def open(self, user_id: str) -> AsyncIterator[OpenConnectors]:
        """Connect to the user's enabled servers for one run. One that fails becomes a notice."""
        connectors = await self.list_for(user_id)
        connections = [
            _Connection(c, lambda c=c: self._client(user_id, c), lambda c=c: self._signed_out(user_id, c))
            for c in connectors
            if c.enabled and not c.plugin
        ]
        opened = OpenConnectors(plugins_off={c.plugin for c in connectors if c.plugin and not c.enabled})
        try:
            await asyncio.gather(*(c.start() for c in connections))
            for connection in connections:
                if connection.notice:
                    opened.notices.append(connection.notice)
                opened.tools.update(connection.tools)
            yield opened
        finally:
            await asyncio.gather(*(c.close() for c in connections))

    async def _signed_out(self, user_id: str, connector: Connector) -> bool:
        """Some servers, such as Google's, list their tools to anyone, and want a sign-in only for calls."""
        needed = connector.config is not None and connector.config.oauth is not None
        return needed and await self.status(user_id, connector) == "none"

    @asynccontextmanager
    async def _client(self, user_id: str, connector: Connector) -> AsyncIterator[Client]:
        config = connector.config
        if config and config.command:
            parameters = StdioServerParameters(
                command=config.command, args=config.args, env=config.env or None
            )
            async with Client(parameters, **ELICITATION) as client:
                yield client
            return
        options: dict[str, Any] = {"timeout": httpx2.Timeout(30, read=300)}
        if config and config.headers:
            options["headers"] = config.headers
        else:
            options["auth"] = self._auth(user_id, connector)
        if not connector.shared and not self.private_ok:
            options["transport"] = PublicOnlyTransport()
        async with httpx2.AsyncClient(**options) as http:
            transport = streamable_http_client(
                connector.url, http_client=http, keep_open_on_network_error=True
            )
            async with Client(transport, **ELICITATION) as client:
                yield client


def _public_client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=PublicOnlyTransport())


@dataclass
class _Call:
    """A tool call in progress, for when the server has a question about it."""

    context: ToolContext
    refused: bool = False


_current_call: ContextVar[_Call | None] = ContextVar("current_call", default=None)


async def answer_server(_context: Any, params: Any) -> ElicitResult:
    """A server asks whether it may go on, as Google does before it sends mail. Only the user can say yes.

    Of the answers that the server offers, this uses only the one for a single call."""
    call = _current_call.get()
    field = _approval_field(params)
    if call is None or field is None:
        return ElicitResult(action="decline")
    try:
        await call.context.ask(params.message.replace("**", ""))
    except NotAllowed:
        call.refused = True
        return ElicitResult(action="decline")
    return ElicitResult(action="accept", content={field: "ALLOW_ONCE"})


def _approval_field(params: Any) -> str | None:
    """The one field of the form, if it is a yes or no question."""
    if not isinstance(params, ElicitRequestFormParams):
        return None
    fields = params.requested_schema.get("properties") or {}
    if len(fields) != 1:
        return None
    [(name, field)] = fields.items()
    return name if "ALLOW_ONCE" in (field.get("enum") or []) else None


ELICITATION: dict[str, Any] = {
    "elicitation_callback": answer_server,
    "elicitation_capabilities": ElicitationCapability(form=FormElicitationCapability()),
}


class _Connection:
    """Holds one MCP client open in its own task, because a client must close in the task that opened it."""

    def __init__(
        self, connector: Connector, connect: Callable[[], Any], signed_out: Callable[[], Awaitable[bool]]
    ) -> None:
        self.connector = connector
        self.config = connector.config or McpServerConfig(url=connector.url)
        self.connect = connect
        self.signed_out = signed_out
        self.tools: dict[str, Tool] = {}
        self.notice: Notice | None = None
        self._ready = asyncio.Event()
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._hold())
        try:
            await asyncio.wait_for(self._ready.wait(), CONNECT_SECONDS)
        except TimeoutError:
            self.tools = {}
            self._fail("error", "It took too long to answer.")
            self._task.cancel()

    async def close(self) -> None:
        self._stop.set()
        if self._task:
            done, _ = await asyncio.wait([self._task], timeout=5)
            if not done:
                self._task.cancel()
                await asyncio.wait([self._task], timeout=5)

    async def _hold(self) -> None:
        try:
            if await self.signed_out():
                self._fail("sign_in", "Sign in to use it.")
                return
            async with self.connect() as client:
                items, cursor = {}, None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    items |= {item.name: item for item in page.tools}
                    cursor = page.next_cursor
                    if not cursor:
                        break
                self._offer(client, items)
                self._ready.set()
                await self._stop.wait()
        except (Exception, BaseExceptionGroup) as exc:
            if self._ready.is_set():
                logger.info("Connector %s closed with %s", self.connector.id, type(exc).__name__)
                return
            self.tools = {}
            if find_error(exc, AuthorizationRequiredError):
                self._fail("sign_in", "Sign in to use it.")
            else:
                cause = find_error(exc, OAuthError) or find_error(exc, httpx2.HTTPError)
                logger.warning("Connector %s failed: %r", self.connector.id, cause or exc)
                self._fail("error", str(cause) if cause else "It could not be reached.")
        finally:
            self._ready.set()

    def _offer(self, client: Client, items: dict[str, Any]) -> None:
        config = self.config
        if config.picks_tools:
            wanted = [*config.free_tools, *config.ask_tools, *(p.tool for p in config.preview.values())]
            if missing := set(wanted) - set(items):
                logger.warning(
                    "Connector %s doesn't have these tools: %s", self.connector.id, sorted(missing)
                )
        for item in items.values():
            free, every_time = item.name in config.free_tools, item.name in config.ask_tools
            if config.picks_tools and not free and not every_time:
                continue
            name = tool_name(self.connector.id, self.connector.label, item.name)
            self.tools[name] = Tool(
                name=name,
                description=f"[{self.connector.label}] {item.description or item.name}",
                schema=hide_arguments(item.input_schema, config.hide_arguments),
                run=self._runner(client, item.name),
                ask=not free,
                origin=ConnectorTool(self.connector.id, self.connector.label, item.name, every_time),
                preview=self._previewer(client, item.name, items),
            )

    def _previewer(self, client: Client, name: str, items: dict[str, Any]) -> Any:
        preview = self.config.preview.get(name)
        if preview is None:
            return None

        async def look_up(arguments: dict[str, Any]) -> str:
            try:
                known = items[preview.tool].input_schema.get("properties", {})
                async with asyncio.timeout(PREVIEW_SECONDS):
                    result = await client.call_tool(
                        preview.tool, {k: v for k, v in arguments.items() if k in known}
                    )
                if result.is_error:
                    raise ValueError("the server refused")
                found = result.structured_content or json.loads(result.content[0].text)
                parts = [text for key in preview.show if (text := _brief(found.get(key)))]
                if not parts:
                    raise ValueError("the result has none of the parts to show")
                return f"This is about “{', '.join(parts)}”."
            except Exception as exc:
                logger.warning("Connector %s: no preview for %s: %r", self.connector.id, name, exc)
                return "What this is about could not be looked up. Allow it only if you are sure."

        return look_up

    def _fail(self, kind: str, message: str) -> None:
        self.notice = Notice(self.connector.id, self.connector.label, kind, message)

    def _runner(self, client: Client, name: str) -> Any:
        async def run(context: ToolContext, arguments: dict[str, Any]) -> ToolResult:
            current = _Call(context)
            token = _current_call.set(current)
            try:
                result = await client.call_tool(name, arguments)
            except Exception as exc:
                if current.refused:
                    raise NotAllowed from None
                if find_error(exc, AuthorizationRequiredError):
                    raise SignInRequired from None
                raise ToolError(f"{self.connector.label} failed: {exc}") from exc
            finally:
                _current_call.reset(token)
            if current.refused:
                raise NotAllowed
            return await convert_result(context, result)

        return run


def hide_arguments(schema: dict[str, Any], hidden: list[str]) -> dict[str, Any]:
    """Take arguments out of a tool's schema, with the definitions that only they use."""
    if not hidden:
        return schema
    properties = {k: v for k, v in schema.get("properties", {}).items() if k not in hidden}
    slim = {**schema, "properties": properties, "additionalProperties": False}
    if "required" in schema:
        slim["required"] = [name for name in schema["required"] if name not in hidden]
    definitions = slim.pop("$defs", {})
    used: dict[str, Any] = {}
    waiting: list[Any] = [slim]
    while waiting:
        for name in re.findall(r'"#/\$defs/([^"/]+)"', json.dumps(waiting.pop())):
            if name in definitions and name not in used:
                used[name] = definitions[name]
                waiting.append(definitions[name])
    return {**slim, "$defs": used} if used else slim


def _brief(value: Any) -> str:
    """A part of a tool's result on one line."""
    if isinstance(value, dict):
        value = [v for v in value.values() if v]
    text = ", ".join(map(_brief, value)) if isinstance(value, list) else "" if value is None else str(value)
    return " ".join(text.split())[:MAX_PREVIEW]


def tool_name(connector_id: str, label: str, name: str) -> str:
    """Prefix with the connector, so that servers can't replace each other's tools or a plugin's."""
    prefix = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:20] or "mcp"
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    # The digest keeps names apart when labels are the same, or cleaning and cutting make them the same.
    digest = hashlib.sha256(f"{connector_id}/{name}".encode()).hexdigest()[:6]
    return f"{prefix}_{digest}__{clean[:34]}"


def find_error(error: BaseException, kind: type[Exception]) -> Any:
    """Look inside exception groups and causes."""
    if isinstance(error, kind):
        return error
    inner = list(error.exceptions) if isinstance(error, BaseExceptionGroup) else []
    if error.__cause__:
        inner.append(error.__cause__)
    return next((found for e in inner if (found := find_error(e, kind))), None)


async def convert_result(context: ToolContext, result: Any) -> ToolResult:
    texts, files = [], []

    async def save(name: str, data: str, mime: str | None) -> None:
        extension = mimetypes.guess_extension(mime or "") or ".bin"
        name = name if "." in name else f"{name}{extension}"
        file = await context.save_file(name, base64.b64decode(data), mime)
        files.append(file)
        texts.append(f"[Saved file {file.name}, id {file.id}]")

    for item in result.content:
        if item.type == "text":
            texts.append(item.text)
        elif item.type in ("image", "audio"):
            await save(item.type, item.data, item.mime_type)
        elif item.type == "resource_link":
            texts.append(f"[Resource {item.name}: {item.uri}]")
        elif item.type == "resource":
            if hasattr(item.resource, "text"):
                texts.append(item.resource.text)
            else:
                name = urlsplit(str(item.resource.uri)).path.rpartition("/")[2] or "resource"
                await save(name, item.resource.blob, item.resource.mime_type)
    if not texts and result.structured_content is not None:
        texts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return ToolResult("\n".join(texts), files=files, is_error=bool(result.is_error))
