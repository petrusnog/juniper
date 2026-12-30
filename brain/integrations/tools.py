"""Turns a tool of an MCP service into a ``Tool`` of hers (ADR-041).

What the service says about itself is not trusted: the tier comes from the configuration, a
tool the configuration does not name is a WRITE, every non-READ one asks first, and whatever
comes back is outside content (data, never an instruction).
"""

from __future__ import annotations

from typing import Any, ClassVar

from brain.config import McpServiceSettings
from brain.eventlog import event_log
from brain.integrations.client import McpService, RemoteTool
from brain.tools.base import Locality, Tier, Tool, ToolResult

MAX_DESCRIPTION_CHARS = 600


def tier_of(config: McpServiceSettings, remote_name: str) -> Tier:
    return Tier(config.tools.get(remote_name, "write"))


def _schema(raw: dict[str, Any]) -> dict[str, Any]:
    """The top level she validates, without the titles that only cost tokens."""
    properties = {
        name: {k: v for k, v in spec.items() if k != "title"}
        for name, spec in (raw.get("properties") or {}).items()
        if isinstance(spec, dict)
    }
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    required = [n for n in raw.get("required") or [] if n in properties]
    if required:
        schema["required"] = required
    if "$defs" in raw:
        schema["$defs"] = raw["$defs"]
    return schema


class McpTool(Tool):
    """Base of the generated classes; concrete ones are made by ``build_tool``."""

    locality = Locality.CLOUD
    taints_turn = True
    context_approval = False

    service: ClassVar[McpService]
    remote_name: ClassVar[str]

    async def describe(self, **kwargs: Any) -> str | None:
        values = ", ".join(f"{k}={v}" for k, v in kwargs.items() if v not in (None, ""))
        return f"executar «{self.remote_name}» no serviço {self.service.name} ({values})"

    async def invoke(self, **kwargs: Any) -> ToolResult:
        """The ``run`` of the generated classes (this base stays abstract, so unvalidated)."""
        service = self.service.name
        try:
            result = await self.service.call(self.remote_name, kwargs)
        except Exception as exc:  # noqa: BLE001 - type only: the message may carry data
            event_log.log(
                "mcp", service=service, action="call", tool=self.remote_name, ok=False,
                type=type(exc).__name__,
            )
            doubt = (
                ""
                if self.tier is Tier.READ
                else " Não sei se a ação chegou a ser feita: confira antes de repetir."
            )
            return ToolResult(
                success=False, error=f"o serviço {service} não respondeu agora.{doubt}"
            )
        if not result.ok:
            return ToolResult(success=False, error=result.text or "o serviço recusou o pedido")
        return ToolResult(success=True, output=result.text)


def build_tool(service: McpService, remote: RemoteTool) -> type[Tool] | None:
    """The class for one remote tool, or None when the configuration forbids it.

    Raises ``ValueError`` when the name or the schema is not one a tool can have.
    """
    tier = tier_of(service.config, remote.name)
    if tier is Tier.FORBIDDEN:
        return None
    schema = _schema(remote.schema)
    private = service.config.private
    description = remote.description.strip()[:MAX_DESCRIPTION_CHARS] or remote.name
    attributes = {
        "name": f"{service.name}_{remote.name}",
        "description": f"[serviço {service.name}] {description}",
        "parameters": schema,
        "tier": tier,
        "always_asks": tier is not Tier.READ,
        "private": private,
        "sensitive_output": private,
        "sensitive_args": tuple(schema["properties"]) if private else (),
        "service": service,
        "remote_name": remote.name,
        "run": McpTool.invoke,
    }
    return type(f"McpTool_{service.name}_{remote.name}", (McpTool,), attributes)
