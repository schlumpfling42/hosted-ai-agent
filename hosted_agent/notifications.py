"""What people haven't seen yet: answers, results of scheduled tasks, and questions that the agent waits with.

`Conversation.unread` is the one place that knows. Whatever shows a conversation to its owner clears it. If
nothing did so within a few seconds, the owner isn't looking, and their phones and browsers get a message.
"""

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import delete, or_, select

from .config import Settings
from .db import Conversation, Database, LoginSession, PushSubscription, User, now
from .push import Address, Gone, PushSender

logger = logging.getLogger(__name__)
GRACE_SECONDS = 5
"""How long a page that shows the conversation has to say so."""
MAX_BODY = 300
SHOWN = 100


def kind(conversation: Conversation) -> str:
    if conversation.schedule_id:
        return "scheduled"
    return "quick" if conversation.quick else "chat"


def path(conversation: Conversation, waiting: bool) -> str:
    """The page that shows it. A quick prompt asks its questions in its own panel."""
    if conversation.schedule_id:
        return f"/scheduled/{conversation.id}"
    if conversation.quick:
        return "/quick" if waiting else f"/history/{conversation.id}"
    return f"/chat/{conversation.id}"


class NotificationService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.sender = PushSender(settings)
        self._pending: dict[str, asyncio.Task] = {}

    async def close(self) -> None:
        tasks = list(self._pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.sender.close()

    # --- What is new ---

    async def list_for(self, user_id: str, waiting: set[str], running: set[str]) -> list[Conversation]:
        """Questions first, then the newest. `waiting` and `running` are ids of conversations."""
        async with self.db.session() as session:
            rows = await session.scalars(
                select(Conversation)
                .where(
                    Conversation.user_id == user_id,
                    or_(Conversation.unread, Conversation.id.in_(waiting)),
                    Conversation.id.not_in(running - waiting),
                )
                .order_by(Conversation.updated_at.desc())
                .limit(SHOWN)
            )
            return sorted(rows, key=lambda c: c.id not in waiting)

    async def ask(self, conversation_id: str, question: str) -> None:
        """The agent is about to ask something, and can't go on without an answer."""
        async with self.db.session.begin() as session:
            if conversation := await session.get(Conversation, conversation_id):
                conversation.unread = True
        self.announce(conversation_id, question)

    def announce(self, conversation_id: str, question: str | None = None) -> None:
        """Send a push message unless the person sees it now. Without a question, it is about the outcome."""
        if earlier := self._pending.pop(conversation_id, None):
            earlier.cancel()
        task = asyncio.create_task(self._announce(conversation_id, question))
        self._pending[conversation_id] = task

        def finished(_: asyncio.Task) -> None:
            if self._pending.get(conversation_id) is task:
                del self._pending[conversation_id]

        task.add_done_callback(finished)

    async def _announce(self, conversation_id: str, question: str | None) -> None:
        await asyncio.sleep(GRACE_SECONDS)
        try:
            async with self.db.session() as session:
                conversation = await session.get(Conversation, conversation_id)
            if conversation is None or not conversation.unread:
                return
            waiting = question is not None
            body = question if waiting else conversation.note or "Finished"
            message = {
                "id": conversation.id,
                "title": f"Question: {conversation.title}" if waiting else conversation.title,
                "body": body if len(body) <= MAX_BODY else f"{body[:MAX_BODY]}…",
                "path": path(conversation, waiting),
                "waiting": waiting,
            }
            await self._push(conversation.user_id, message, conversation.id)
        except Exception:
            logger.exception("Could not send a notification about %s", conversation_id)

    # --- Phones and browsers ---

    async def _push(self, user_id: str, message: dict[str, Any], topic: str) -> None:
        async with self.db.session() as session:
            user = await session.get(User, user_id)
            found = await session.scalars(
                select(PushSubscription)
                .join(LoginSession, LoginSession.id == PushSubscription.login_session_id)
                .where(LoginSession.user_id == user_id, LoginSession.expires_at > now())
            )
            subscriptions = list(found)
        if not self.settings.may_sign_in(user.email):
            return
        results = await asyncio.gather(
            *(self._send(s, message, topic) for s in subscriptions), return_exceptions=True
        )
        for result in results:
            if isinstance(result, Exception):
                logger.warning("A notification did not arrive: %s", result)

    async def _send(self, subscription: PushSubscription, message: dict[str, Any], topic: str) -> None:
        keys = {"p256dh": subscription.p256dh, "auth": subscription.auth}
        address = Address(endpoint=subscription.endpoint, keys=keys)
        try:
            data = json.dumps(message, ensure_ascii=False).encode()
            await self.sender.send(address, data, topic)
        except Gone:
            async with self.db.session.begin() as session:
                await session.execute(
                    delete(PushSubscription).where(PushSubscription.endpoint == subscription.endpoint)
                )
            raise

    async def subscribe(self, login_session_id: str, address: Address, greet: bool) -> None:
        """Remember where this browser takes messages. Raises PushError if `greet` is set and that fails."""
        subscription = PushSubscription(
            login_session_id=login_session_id,
            endpoint=address.endpoint,
            p256dh=address.keys.p256dh,
            auth=address.keys.auth,
        )
        if greet:
            message = {
                "id": "welcome",
                "title": "Notifications are on",
                "body": "You hear from me here when there is something that you haven't seen.",
                "path": "/notifications",
                "waiting": False,
            }
            await self._send(subscription, message, "welcome")
        async with self.db.session.begin() as session:
            # The same browser may have signed in again, and must not get everything twice.
            await session.execute(
                delete(PushSubscription).where(
                    or_(
                        PushSubscription.login_session_id == login_session_id,
                        PushSubscription.endpoint == address.endpoint,
                    )
                )
            )
            session.add(subscription)

    async def unsubscribe(self, login_session_id: str) -> None:
        async with self.db.session.begin() as session:
            await session.execute(
                delete(PushSubscription).where(PushSubscription.login_session_id == login_session_id)
            )
