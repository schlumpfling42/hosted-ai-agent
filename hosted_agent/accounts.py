"""Each user's own account at a service that a plugin works with. See AccountPlugin in plugins/base.py."""

import asyncio
import base64
import hashlib
import json
import logging
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import delete, select

from .config import Settings
from .db import Database, PluginAccount
from .plugins.base import AccountPlugin, Plugin

logger = logging.getLogger(__name__)
SIGN_IN_SECONDS = 600
NAMES_SECONDS = 3


class SignInError(Exception):
    """The sign-in could not be finished."""


class PluginAccounts:
    def __init__(self, db: Database, settings: Settings, plugins: list[Plugin]) -> None:
        self.db = db
        self.callback = f"{settings.base_url}/api/connectors/plugins/%s/callback"
        key = hashlib.sha256(b"plugin-accounts:" + settings.secret_key.encode()).digest()
        self.cipher = Fernet(base64.urlsafe_b64encode(key))
        self.states = URLSafeTimedSerializer(settings.secret_key, salt="plugin-sign-in")
        # A plugin without tools is not set up, so there is nothing to sign in to.
        self.plugins = {p.name: p for p in plugins if isinstance(p, AccountPlugin) and p.tools()}

    async def get(self, user_id: str, plugin: str) -> dict[str, Any] | None:
        async with self.db.session() as session:
            secret = await session.scalar(
                select(PluginAccount.secret).where(
                    PluginAccount.user_id == user_id, PluginAccount.plugin == plugin
                )
            )
        if secret is None:
            return None
        try:
            return json.loads(self.cipher.decrypt(secret.encode()))
        except InvalidToken:
            return None  # SECRET_KEY has changed.

    async def forget(self, user_id: str, plugin: str) -> None:
        async with self.db.session.begin() as session:
            await session.execute(
                delete(PluginAccount).where(PluginAccount.user_id == user_id, PluginAccount.plugin == plugin)
            )

    async def spoken_names(self, user_id: str) -> list[str]:
        """What the plugins' services know by name. Raises nothing, because speech works without it too."""
        names: list[str] = []
        for name, plugin in self.plugins.items():
            try:
                async with asyncio.timeout(NAMES_SECONDS):
                    if account := await self.get(user_id, name):
                        names += await plugin.spoken_names(account)
            except Exception as exc:
                logger.warning("Plugin %s could not list names: %s", name, type(exc).__name__)
        return names

    async def sign_out(self, user_id: str, plugin: str) -> None:
        account = await self.get(user_id, plugin)
        await self.forget(user_id, plugin)
        if account:
            try:
                await self.plugins[plugin].sign_out(account)
            except Exception as exc:
                logger.warning("Plugin %s could not end a sign-in: %s", plugin, type(exc).__name__)

    def start_sign_in(self, user_id: str, session_id: str, plugin: str) -> str:
        # Signed and tied to this login, so that nobody can finish the sign-in in another person's browser.
        state = self.states.dumps([user_id, session_id, plugin])
        return self.plugins[plugin].sign_in_url(self.callback % plugin, state)

    async def finish_sign_in(self, user_id: str, session_id: str, plugin: str, code: str, state: str) -> None:
        try:
            started = self.states.loads(state, max_age=SIGN_IN_SECONDS)
        except BadData:
            raise SignInError("The sign-in took too long, or was not started here") from None
        if started != [user_id, session_id, plugin] or plugin not in self.plugins or not code:
            raise SignInError("The sign-in was not started here")
        try:
            account = await self.plugins[plugin].finish_sign_in(self.callback % plugin, code)
        except Exception as exc:
            logger.warning("Sign-in for plugin %s failed: %s", plugin, exc)
            raise SignInError("The service did not accept the sign-in") from exc
        secret = self.cipher.encrypt(json.dumps(account).encode()).decode()
        async with self.db.session.begin() as session:
            await session.merge(PluginAccount(user_id=user_id, plugin=plugin, secret=secret))
