"""Lets the agent search the web through SearXNG, and read the pages that it finds."""

import asyncio
import io
import json
import os
import re
from typing import Any, Literal

import httpx2
from pydantic import BaseModel, Field

from ..network import PrivateAddressError, PublicOnlyTransport
from ..providers.base import HistoryMessage
from .base import Plugin, Tool, ToolContext, ToolError, tool

PAGE = 15_000
# Tools that bring nothing private into a chat. Any other plugin's tool might.
HARMLESS = {"web_search", "read_web_page", "create_document", "create_spreadsheet", "create_presentation"}
MAX_BYTES = 10_000_000
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; HostedAgent/1.0)", "Accept-Language": "en,*;q=0.5"}


class Search(BaseModel):
    query: str = Field(min_length=1, max_length=400, description="What to search for, in a few words")
    category: Literal["general", "news", "science", "it"] = "general"
    time_range: Literal["day", "month", "year"] | None = Field(
        default=None, description="Only results from the last day, month or year"
    )
    page: int = Field(default=1, ge=1, le=10)


class ReadPage(BaseModel):
    url: str = Field(max_length=4000)
    offset: int = Field(default=0, ge=0, description="Character to start from")


def _plain(url: str) -> str:
    return re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE).partition("#")[0].rstrip("/")


def _addresses(text: str) -> set[str]:
    """Everything in the text that could be an address, with and without the punctuation around it."""
    outer = re.split(r"[\s<>\"'`|]+", text)
    inner = re.split(r"[\s<>\"'`|()\[\]]+", text)
    links = [w[w.find("http") :] for w in outer if "](" in w]  # [text](address)
    found = set()
    for word in [*outer, *inner, *links]:
        bare = word.strip(".,;:!?*_")
        found |= {_plain(word), _plain(bare), _plain(bare.strip("()[]")), _plain(bare.removesuffix(")"))}
    return found


def made_up_address(arguments: dict[str, Any], history: list[HistoryMessage]) -> str | None:
    """Ask before opening an address that could carry private data to whoever runs the site.

    A web page can talk the agent into putting what it knows into an address. That needs private data in the
    chat, and an address that the agent wrote itself. One that the user or a web page wrote word for word is
    harmless. Results of other tools don't count, because they can repeat what the agent sent them.
    """
    private, known, from_web = False, set(), set()
    for message in history:
        calls = [b for b in message.blocks if b["type"] == "tool_call"]
        private = private or any(c["name"] not in HARMLESS for c in calls)
        if message.role == "assistant":
            # Models may use an id again in a later turn.
            web, other = set(), set()
            for item in calls:
                (web if item["name"] in ("web_search", "read_web_page") else other).add(item["id"])
            from_web = web - other
        for block in message.blocks:
            if block["type"] == "file":
                private = True
            elif block["type"] == "text" and message.role == "user":
                known |= _addresses(block["text"])
            elif block["type"] == "tool_result" and block["id"] in from_web and not block["is_error"]:
                known |= _addresses(block["text"])
    if not private or _plain(arguments["url"]) in known:
        return None
    return (
        "The agent wrote this address itself, and this chat has private data in it, such as files or "
        "what a plugin or connector returned. "
        "Allow it only if you see nothing private in the address."
    )


class WebPlugin(Plugin):
    """Settings: `searxng_url` (or the environment variable SEARXNG_URL) and `max_results`."""

    name = "web"

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)
        self.url = (config.get("searxng_url") or os.environ.get("SEARXNG_URL", "")).rstrip("/")
        self.max_results = int(config.get("max_results", 8))

    async def startup(self) -> None:
        # SearXNG is the operator's own server, so it may have a private address. Pages may not.
        self.search_client = httpx2.AsyncClient(timeout=30, trust_env=False)
        self.page_client = httpx2.AsyncClient(
            timeout=20,
            transport=self.page_transport(),
            headers=HEADERS,
            follow_redirects=True,
            max_redirects=5,
        )

    async def shutdown(self) -> None:
        await self.search_client.aclose()
        await self.page_client.aclose()

    def page_transport(self) -> httpx2.AsyncBaseTransport:
        return PublicOnlyTransport()

    def tools(self) -> list[Tool]:
        return super().tools() if self.url else []

    @tool(
        "web_search",
        "Search the web. Use it for anything recent, or that you are not sure about. It returns titles, "
        "addresses and short extracts; open the best ones with read_web_page before you rely on details. "
        "In your answer, link the pages that you used.",
    )
    async def web_search(self, context: ToolContext, args: Search) -> str:
        params: dict[str, Any] = {
            "q": args.query,
            "format": "json",
            "categories": args.category,
            "pageno": args.page,
        }
        if args.time_range:
            params["time_range"] = args.time_range
        try:
            response = await self.search_client.get(f"{self.url}/search", params=params)
            response.raise_for_status()
            found = response.json()
        except httpx2.HTTPStatusError as exc:
            hint = " JSON is not in its search.formats setting." if exc.response.status_code == 403 else ""
            raise ToolError(f"The search engine refused the search.{hint}") from exc
        except (httpx2.HTTPError, json.JSONDecodeError) as exc:
            raise ToolError("The search engine can't be reached. Say so, and answer without it.") from exc

        parts = [f"Answer: {a['answer']}" for a in found.get("answers", []) if a.get("answer")]
        for result in found.get("results", [])[: self.max_results]:
            date = f" ({result['publishedDate'][:10]})" if result.get("publishedDate") else ""
            extract = " ".join((result.get("content") or "").split())[:500]
            parts.append(f"{result.get('title')}{date}\n{result.get('url')}\n{extract}".strip())
        if parts:
            return "\n\n".join(parts)
        if failed := found.get("unresponsive_engines"):
            raise ToolError(
                "No results. These engines failed: " + ", ".join(f"{e[0]} ({e[1]})" for e in failed)
            )
        return "No results. Try other words."

    @tool(
        "read_web_page",
        "Read the text of a public web page or PDF. Long pages come in parts; pass the offset that the "
        "previous part gives.",
        ask=made_up_address,
    )
    async def read_web_page(self, context: ToolContext, args: ReadPage) -> str:
        url = args.url.strip()
        if url.startswith("http://"):
            url = "https://" + url.removeprefix("http://")
        if not url.startswith("https://"):
            raise ToolError("Give the full address of a web page, starting with https://")
        try:
            async with asyncio.timeout(45):
                kind, data, encoding = await self._download(url)
        except PrivateAddressError as exc:
            raise ToolError(str(exc)) from exc
        except (httpx2.HTTPError, httpx2.InvalidURL, TimeoutError) as exc:
            raise ToolError(f"The page could not be loaded ({type(exc).__name__}). Try another one.") from exc

        text = await asyncio.to_thread(_page_text, kind, data, encoding, url)
        if not text:
            return "This page has no readable text. It may need a browser or a sign-in."
        part = text[args.offset : args.offset + PAGE]
        end = args.offset + len(part)
        more = f"\n\n[Continues. Next offset: {end} of {len(text)}]" if end < len(text) else ""
        return part + more

    async def _download(self, url: str) -> tuple[str, bytes, str]:
        async with self.page_client.stream("GET", url) as response:
            if response.status_code >= 400:
                raise ToolError(f"The page answered with error {response.status_code}. Try another one.")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise ToolError("The page is too large to read.")
            kind = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            return kind, bytes(data), response.charset_encoding or "utf-8"


def _page_text(kind: str, data: bytes, encoding: str, url: str) -> str:
    if kind == "application/pdf" or data.startswith(b"%PDF-"):
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            return "\n\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages).strip()
        except PyPdfError:
            return ""
    if kind in ("text/html", "application/xhtml+xml", ""):
        import trafilatura

        # It finds the main part of a page, without menus and footers.
        return trafilatura.extract(data, url=url, output_format="markdown", include_links=True) or ""
    if kind.startswith("text/") or kind.endswith(("json", "xml")):
        try:
            return data.decode(encoding, errors="replace")
        except LookupError:
            return data.decode("utf-8", errors="replace")
    return ""
