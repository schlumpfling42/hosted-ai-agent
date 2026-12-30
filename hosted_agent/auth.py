"""Sign-in with Google, and login sessions."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select

from .config import Settings
from .db import Database, LoginSession, User, now

COOKIE = "agent_session"
GOOGLE = "https://accounts.google.com/.well-known/openid-configuration"
router = APIRouter()


@dataclass
class Identity:
    user: User
    session_id: str


def google_client(settings: Settings) -> OAuth:
    oauth = OAuth()
    oauth.register(
        "google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url=GOOGLE,
        client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
    )
    return oauth


async def current(request: Request) -> Identity:
    """FastAPI dependency: the signed-in user, or 401."""
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Please sign in")
    async with db.session.begin() as session:
        row = (
            await session.execute(
                select(LoginSession, User)
                .join(User, User.id == LoginSession.user_id)
                .where(LoginSession.token_hash == _hash(token), LoginSession.expires_at > now())
            )
        ).first()
        # Checked every time, so removing someone from the allowlist takes effect at once.
        if row is None or not settings.may_sign_in(row.User.email):
            raise HTTPException(401, "Please sign in")
        login = row.LoginSession
        if now() - login.last_seen_at > timedelta(hours=1):
            login.last_seen_at = now()
            login.expires_at = now() + timedelta(days=settings.session_days)
        return Identity(row.User, login.id)


async def sign_in(request: Request, subject: str, email: str, name: str) -> Response:
    settings: Settings = request.app.state.settings
    if not settings.may_sign_in(email):
        return RedirectResponse(f"{settings.base_path}/?error=not_allowed", 303)
    token = secrets.token_urlsafe(32)
    async with request.app.state.db.session.begin() as session:
        user = await session.scalar(select(User).where(User.subject == subject))
        if user is None:
            user = User(subject=subject)
            session.add(user)
        user.email, user.name = email, name
        await session.flush()
        await session.execute(delete(LoginSession).where(LoginSession.expires_at <= now()))
        session.add(
            LoginSession(
                token_hash=_hash(token),
                user_id=user.id,
                user_agent=request.headers.get("user-agent", "")[:255],
                expires_at=now() + timedelta(days=settings.session_days),
            )
        )
    response = RedirectResponse(f"{settings.base_path}/", 303)
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_days * 86400,
        path=settings.base_path or "/",
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )
    return response


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.get("/auth/login")
async def login(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if settings.dev_login_email:
        return await sign_in(
            request, f"dev:{settings.dev_login_email}", settings.dev_login_email, "Developer"
        )
    if not settings.google_client_id:
        raise HTTPException(
            503, "Google sign-in is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET."
        )
    return await request.app.state.google.google.authorize_redirect(
        request, f"{settings.base_url}/auth/callback"
    )


@router.get("/auth/callback")
async def callback(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    try:
        token = await request.app.state.google.google.authorize_access_token(request)
    except OAuthError:
        return RedirectResponse(f"{settings.base_path}/?error=sign_in_failed", 303)
    claims = token.get("userinfo") or {}
    if not claims.get("sub") or not claims.get("email") or claims.get("email_verified") is not True:
        return RedirectResponse(f"{settings.base_path}/?error=not_allowed", 303)
    return await sign_in(request, f"google:{claims['sub']}", claims["email"], claims.get("name", ""))


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, me: Identity = Depends(current)) -> None:
    async with request.app.state.db.session.begin() as session:
        await session.execute(delete(LoginSession).where(LoginSession.id == me.session_id))
    response.delete_cookie(COOKIE, path=request.app.state.settings.base_path or "/")


@router.get("/api/me")
async def get_me(me: Identity = Depends(current)) -> dict[str, str]:
    return {"id": me.user.id, "email": me.user.email, "name": me.user.name}


@router.get("/api/login-sessions")
async def list_sessions(request: Request, me: Identity = Depends(current)) -> list[dict]:
    async with request.app.state.db.session() as session:
        rows = await session.scalars(
            select(LoginSession)
            .where(LoginSession.user_id == me.user.id, LoginSession.expires_at > now())
            .order_by(LoginSession.last_seen_at.desc())
        )
        return [
            {
                "id": row.id,
                "user_agent": row.user_agent,
                "created_at": row.created_at,
                "last_seen_at": row.last_seen_at,
                "current": row.id == me.session_id,
            }
            for row in rows
        ]


@router.delete("/api/login-sessions/{session_id}", status_code=204)
async def revoke_session(session_id: str, request: Request, me: Identity = Depends(current)) -> None:
    async with request.app.state.db.session.begin() as session:
        await session.execute(
            delete(LoginSession).where(LoginSession.id == session_id, LoginSession.user_id == me.user.id)
        )
