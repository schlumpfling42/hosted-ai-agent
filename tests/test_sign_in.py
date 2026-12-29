import httpx2
import pytest

from hosted_agent import auth
from hosted_agent.config import Settings

from .conftest import free_port, serve
from .fakes import FakeGoogle


@pytest.fixture
async def google(monkeypatch):
    port = free_port()
    fake = FakeGoogle(f"http://127.0.0.1:{port}")
    monkeypatch.setattr(auth, "GOOGLE", f"{fake.url}/metadata")
    async with serve(fake.app, port):
        yield fake


def start(make_agent, **settings):
    return make_agent(sign_in=False, google_client_id="id", google_client_secret="secret", **settings)


async def test_google_sign_in_and_revoking(make_agent, google):
    async with start(make_agent, allowed_emails="Rico@example.com") as agent:
        await agent.call("GET", "/api/me", 401)
        page = await agent.http.get("/auth/login", follow_redirects=True)
        assert page.url.path == "/" and not page.url.query
        assert (await agent.call("GET", "/api/me"))["email"] == "rico@example.com"

        old = dict(agent.http.cookies)["agent_session"]
        agent.http.cookies.clear()
        await agent.http.get("/auth/login", follow_redirects=True)
        sessions = await agent.call("GET", "/api/login-sessions")
        assert [s["current"] for s in sessions] == [True, False]
        await agent.call("DELETE", f"/api/login-sessions/{sessions[1]['id']}", 204)
        async with httpx2.AsyncClient(
            base_url=agent.http.base_url, cookies={"agent_session": old}
        ) as revoked:
            assert (await revoked.get("/api/me")).status_code == 401

        agent.app.state.settings.allowed_emails = ""
        await agent.call("GET", "/api/me", 401)


@pytest.mark.parametrize(
    "claims,allowed",
    [
        ({}, {}),
        ({"email": "eve@example.org"}, {"allowed_domains": "example.com"}),
        ({"email": "rico@evil-example.com"}, {"allowed_domains": "example.com"}),
        ({"email_verified": False}, {"allowed_domains": "example.com"}),
    ],
)
async def test_people_who_are_not_allowed(make_agent, google, claims, allowed):
    google.claims |= claims
    async with start(make_agent, **allowed) as agent:
        page = await agent.http.get("/auth/login", follow_redirects=True)
        assert page.url.query == b"error=not_allowed"
        await agent.call("GET", "/api/me", 401)


async def test_sign_in_must_start_in_the_same_browser(make_agent, google):
    async with start(make_agent, allowed_domains="example.com") as agent:
        step = await agent.http.get("/auth/login")
        step = await agent.http.get(step.headers["location"])
        async with httpx2.AsyncClient() as victim:
            response = await victim.get(step.headers["location"])
        assert response.headers["location"] == "/?error=sign_in_failed"


def test_dev_login_only_on_localhost():
    with pytest.raises(ValueError, match="localhost"):
        Settings(_env_file=None, secret_key="k" * 32, base_url="https://a.example", dev_login_email="a@b.c")
