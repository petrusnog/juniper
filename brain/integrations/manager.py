"""Registers the tools of the configured MCP services and keeps trying the absent ones."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping

from brain.config import McpServiceSettings
from brain.eventlog import event_log
from brain.integrations.client import McpService
from brain.integrations.tools import build_tool
from brain.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

RETRY_SECONDS = 30.0


class McpIntegrations:
    def __init__(
        self,
        services: Mapping[str, McpServiceSettings],
        registry: ToolRegistry,
        retry_seconds: float = RETRY_SECONDS,
    ) -> None:
        self._registry = registry
        self._retry_seconds = retry_seconds
        self._missing = [McpService(name, cfg) for name, cfg in services.items()]
        self._registered: list[str] = []
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """One attempt now; what did not answer is retried in the background."""
        await self.refresh()
        if self._missing:
            self._task = asyncio.get_running_loop().create_task(self._retry())

    async def refresh(self) -> None:
        results = await asyncio.gather(*(self._load(s) for s in self._missing))
        self._missing = [s for s, ok in zip(self._missing, results, strict=True) if not ok]

    async def _retry(self) -> None:
        while self._missing:
            await asyncio.sleep(self._retry_seconds)
            await self.refresh()

    async def _load(self, service: McpService) -> bool:
        try:
            remote_tools = await service.list_tools()
        except Exception as exc:  # noqa: BLE001 - a service that is down must not stop her
            event_log.log(
                "mcp", service=service.name, action="list", ok=False, type=type(exc).__name__
            )
            logger.warning("Serviço MCP %s indisponível (%s)", service.name, type(exc).__name__)
            return False
        count = 0
        for remote in remote_tools:
            try:
                cls = build_tool(service, remote)
                if cls is None:
                    continue
                self._registry.register(cls)
            except ValueError:
                logger.warning("Tool %r do serviço %s ignorada", remote.name, service.name)
                continue
            self._registered.append(cls.name)
            count += 1
        event_log.log("mcp", service=service.name, action="list", ok=True, tools=count)
        return True

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        for name in self._registered:
            self._registry.unregister(name)
        self._registered.clear()
