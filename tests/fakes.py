"""Stand-ins for a model server, Google, and an MCP server with its own OAuth."""

import asyncio
import json
import secrets
import time

from joserfc import jwt
from joserfc.jwk import RSAKey
from mcp.server.auth.provider import AccessToken, AuthorizationCode, RefreshToken
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.mcpserver import MCPServer
from mcp.shared.auth import OAuthToken
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, StreamingResponse
from starlette.routing import Route


def call(name: str, id: str = "call_1", **arguments) -> dict:
    return {"tool": name, "id": id, "arguments": json.dumps(arguments)}


class FakeOpenAI:
    """Answers with the scripted replies in order. A reply is text, or a list of tool calls."""

    def __init__(self) -> None:
        self.url = ""
        self.replies: list = []
        self.requests: list[dict] = []
        self.hold = asyncio.Event()
        self.hold.set()
        self.app = Starlette(routes=[Route("/v1/chat/completions", self.complete, methods=["POST"])])

    async def complete(self, request: Request) -> StreamingResponse:
        self.requests.append(await request.json())
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(self.requests[-1])

        def chunk(delta: dict, finish: str | None = None) -> str:
            choice = {"index": 0, "delta": delta, "finish_reason": finish}
            body = {
                "id": "1",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "fake",
                "choices": [choice],
            }
            return f"data: {json.dumps(body)}\n\n"

        async def stream():
            if isinstance(reply, str):
                half = len(reply) // 2
                yield chunk({"content": reply[:half]})
                await self.hold.wait()
                yield chunk({"content": reply[half:]})
                yield chunk({}, "stop")
            else:
                for index, item in enumerate(reply):
                    function = {"name": item["tool"], "arguments": ""}
                    yield chunk({"tool_calls": [{"index": index, "id": item["id"], "function": function}]})
                    for part in (item["arguments"][:5], item["arguments"][5:]):
                        yield chunk({"tool_calls": [{"index": index, "function": {"arguments": part}}]})
                yield chunk({}, "tool_calls")
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream")


class FakeGoogle:
    def __init__(self, url: str) -> None:
        self.url = url
        self.key = RSAKey.generate_key(2048, {"kid": "1", "alg": "RS256", "use": "sig"})
        self.claims = {"sub": "123", "email": "rico@example.com", "email_verified": True, "name": "Rico"}
        self.codes: dict[str, dict] = {}
        self.app = Starlette(
            routes=[
                Route("/metadata", self.metadata),
                Route("/authorize", self.authorize),
                Route("/token", self.token, methods=["POST"]),
                Route("/keys", lambda _: JSONResponse({"keys": [self.key.as_dict(private=False)]})),
            ]
        )

    async def metadata(self, _: Request) -> JSONResponse:
        return JSONResponse(
            {
                "issuer": self.url,
                "authorization_endpoint": f"{self.url}/authorize",
                "token_endpoint": f"{self.url}/token",
                "jwks_uri": f"{self.url}/keys",
                "id_token_signing_alg_values_supported": ["RS256"],
            }
        )

    async def authorize(self, request: Request) -> RedirectResponse:
        code = secrets.token_hex(8)
        self.codes[code] = dict(request.query_params)
        return RedirectResponse(
            f"{request.query_params['redirect_uri']}?code={code}&state={request.query_params['state']}"
        )

    async def token(self, request: Request) -> JSONResponse:
        sent = self.codes.pop((await request.form())["code"])
        claims = {
            "iss": self.url,
            "aud": sent["client_id"],
            "nonce": sent["nonce"],
            "iat": int(time.time()),
            "exp": int(time.time()) + 600,
            **self.claims,
        }
        token = jwt.encode({"alg": "RS256", "kid": "1"}, claims, self.key)
        return JSONResponse({"access_token": "a", "token_type": "Bearer", "id_token": token})


class FakeOAuth:
    """An authorization server that approves everyone at once."""

    def __init__(self) -> None:
        self.clients, self.codes, self.tokens, self.refreshes = {}, {}, {}, {}
        self.lifetime = 3600

    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def register_client(self, client_info):
        self.clients[client_info.client_id] = client_info

    async def authorize(self, client, params):
        code = secrets.token_hex(16)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + 60,
            client_id=client.client_id,
            **params.model_dump(include={"code_challenge", "redirect_uri_provided_explicitly", "resource"}),
            redirect_uri=params.redirect_uri,
        )
        return f"{params.redirect_uri}?code={code}&state={params.state}&iss={self.issuer}"

    async def load_authorization_code(self, client, authorization_code):
        return self.codes.get(authorization_code)

    async def exchange_authorization_code(self, client, authorization_code):
        del self.codes[authorization_code.code]
        return self.issue(client.client_id, authorization_code.scopes, authorization_code.resource)

    def issue(self, client_id, scopes, resource):
        access, refresh = secrets.token_hex(16), secrets.token_hex(16)
        expires = int(time.time()) + self.lifetime
        shared = {"client_id": client_id, "scopes": scopes, "resource": resource}
        self.tokens[access] = AccessToken(token=access, expires_at=expires, **shared)
        self.refreshes[refresh] = RefreshToken(token=refresh, **shared)
        return OAuthToken(
            access_token=access, refresh_token=refresh, expires_in=self.lifetime, scope=" ".join(scopes)
        )

    async def load_refresh_token(self, client, refresh_token):
        return self.refreshes.get(refresh_token)

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        del self.refreshes[refresh_token.token]
        return self.issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token):
        return self.tokens.get(token)

    async def revoke_token(self, token):
        self.tokens.pop(token.token, None)


def mcp_server(url: str, oauth: FakeOAuth | None = None) -> MCPServer:
    options = {}
    if oauth:
        oauth.issuer = url
        options = {
            "auth_server_provider": oauth,
            "auth": AuthSettings(
                issuer_url=url,
                resource_server_url=f"{url}/mcp",
                client_registration_options=ClientRegistrationOptions(enabled=True),
            ),
        }
    server = MCPServer("notes", **options)

    @server.tool()
    def add_note(title: str) -> str:
        """Add a note."""
        return f"Added {title}"

    @server.tool()
    def broken() -> str:
        """Always fails."""
        raise ValueError("the disk is full")

    return server
