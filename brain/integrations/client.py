"""One MCP service over Streamable HTTP: list its tools and call them (ADR-041).

Each operation opens its own short connection: the services are on the private network, and a
service that restarted or went away never leaves a broken session behind.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from brain.config import McpServiceSettings

MAX_OUTPUT_CHARS = 20_000
MAX_TOOLS = 40


@dataclass(frozen=True)
class RemoteTool:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class RemoteResult:
    ok: bool
    text: str


class McpService:
    def __init__(self, name: str, config: McpServiceSettings) -> None:
        self.name = name
        self.config = config

    def _token(self) -> str | None:
        if self.config.token_file is None:
            return None
        return self.config.token_file.expanduser().read_text(encoding="utf-8").strip() or None

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[Client]:
        token = self._token()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        seconds = self.config.timeout_seconds
        # trust_env=False: a proxy from the environment must never see a private service's data.
        async with (
            httpx2.AsyncClient(headers=headers, timeout=seconds, trust_env=False) as http,
            Client(
                streamable_http_client(self.config.url, http_client=http),
                read_timeout_seconds=seconds,
            ) as client,
        ):
            yield client

    async def list_tools(self) -> list[RemoteTool]:
        async with asyncio.timeout(self.config.timeout_seconds), self._connect() as client:
            listed = await client.list_tools()
        return [
            RemoteTool(t.name, t.description or "", dict(t.input_schema or {}))
            for t in listed.tools[:MAX_TOOLS]
        ]

    async def call(self, tool: str, arguments: dict[str, Any]) -> RemoteResult:
        async with asyncio.timeout(self.config.timeout_seconds), self._connect() as client:
            result = await client.call_tool(tool, arguments)
        text = "\n".join(b.text for b in result.content if isinstance(b, TextContent))
        if len(text) > MAX_OUTPUT_CHARS:
            text = text[:MAX_OUTPUT_CHARS] + "\n[resposta cortada]"
        return RemoteResult(not result.is_error, text)
