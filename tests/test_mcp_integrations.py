"""MCP services as tools (ADR-041), against a real MCP server on a local port."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from brain.config import McpServiceSettings, McpSettings, settings
from brain.core.agent import Agent
from brain.core.dispatcher import Dispatcher
from brain.integrations import McpIntegrations
from brain.llm.types import Message, ToolCall
from brain.tools.base import Tier
from brain.tools.registry import ToolRegistry
from tests.test_agent import FakeProvider

CALLS: list[tuple[str, dict[str, Any]]] = []


def _server() -> MCPServer:
    mcp = MCPServer("ledger")

    @mcp.tool(name="summary", description="Resumo do mês.", structured_output=False)
    def summary(month: str = "") -> str:
        CALLS.append(("summary", {"month": month}))
        return "saldo R$ 123,45"

    @mcp.tool(name="add", description="Lança uma despesa.", structured_output=False)
    def add(amount: float, description: str) -> str:
        CALLS.append(("add", {"amount": amount, "description": description}))
        if amount <= 0:
            raise ToolError("valor inválido")
        return "lançado"

    @mcp.tool(name="wipe", description="Apaga tudo.", structured_output=False)
    def wipe() -> str:
        CALLS.append(("wipe", {}))
        return "apagado"

    return mcp


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    app = _server().streamable_http_app(stateless_http=True, json_response=True)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(autouse=True)
def _clean() -> None:
    CALLS.clear()


def _config(url: str, **over: Any) -> McpServiceSettings:
    values: dict[str, Any] = {
        "url": url,
        "timeout_seconds": 5,
        "tools": {"summary": "read", "add": "write", "wipe": "forbidden"},
    }
    return McpServiceSettings(**{**values, **over})


async def _loaded(config: McpServiceSettings) -> tuple[McpIntegrations, ToolRegistry]:
    registry = ToolRegistry()
    integrations = McpIntegrations({"ledger": config}, registry)
    await integrations.start()
    return integrations, registry


def _call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(f"c_{name}", name, arguments)


async def test_tools_are_registered_with_the_configured_risk(url: str) -> None:
    integrations, registry = await _loaded(_config(url))
    tools = {cls.name: cls for cls in registry.all()}
    assert set(tools) == {"ledger_summary", "ledger_add"}  # forbidden is never offered
    assert tools["ledger_summary"].tier is Tier.READ and not tools["ledger_summary"].always_asks
    assert tools["ledger_add"].tier is Tier.WRITE and tools["ledger_add"].always_asks
    assert tools["ledger_add"].parameters["required"] == ["amount", "description"]
    await integrations.stop()
    assert registry.all() == []


async def test_a_tool_the_configuration_does_not_name_is_a_write(url: str) -> None:
    integrations, registry = await _loaded(_config(url, tools={}))
    assert {(c.tier, c.always_asks) for c in registry.all()} == {(Tier.WRITE, True)}
    await integrations.stop()


async def test_reading_runs_at_once_and_writing_waits_for_the_yes(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings.agent, "confirm_actions", False)
    integrations, registry = await _loaded(_config(url))
    dispatcher = Dispatcher(conversational=True, tool_registry=registry)

    read = await dispatcher.dispatch(_call("ledger_summary"))
    assert read.content == "saldo R$ 123,45" and dispatcher.tainted
    write = await dispatcher.dispatch(_call("ledger_add", amount=50, description="feira"))
    assert write.content is not None and write.content.startswith("PENDENTE")
    assert [c[0] for c in CALLS] == ["summary"]
    assert dispatcher.pending is not None
    [(_, result)] = await dispatcher.execute_pending(dispatcher.pending)
    assert result.success and CALLS[-1] == ("add", {"amount": 50, "description": "feira"})
    await integrations.stop()


async def test_the_service_refusal_reaches_her_as_an_error(url: str) -> None:
    integrations, registry = await _loaded(_config(url))
    tool = registry.get("ledger_add")
    assert tool is not None
    result = await tool().run(amount=-1, description="x")
    assert not result.success and "valor inválido" in (result.error or "")
    await integrations.stop()


async def test_a_service_that_is_down_does_not_stop_her_and_is_retried(url: str) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed = f"http://127.0.0.1:{probe.getsockname()[1]}/mcp"
    registry = ToolRegistry()
    config = _config(closed)
    integrations = McpIntegrations({"ledger": config}, registry, retry_seconds=0.05)
    await integrations.start()
    assert registry.all() == []
    config.url = url  # the service came back
    async with asyncio.timeout(5):
        while not registry.all():
            await asyncio.sleep(0.02)
    config.url = closed  # and went away again
    tool = registry.get("ledger_add")
    assert tool is not None
    result = await tool().run(amount=1, description="x")
    assert not result.success
    assert "não respondeu" in (result.error or "") and "confira" in (result.error or "")
    await integrations.stop()


async def test_the_token_goes_in_the_header(url: str, tmp_path: Path) -> None:
    from brain.integrations.client import McpService

    token = tmp_path / "token"
    token.write_text("segredo\n")
    service = McpService("ledger", _config(url, token_file=token))
    async with service._connect() as client:
        assert client is not None
    assert service._token() == "segredo"


async def test_personal_data_stays_out_of_memory_and_logs(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings.agent, "confirm_actions", False)
    logged: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "brain.core.dispatcher.event_log.log", lambda kind, **f: logged.append({"kind": kind, **f})
    )
    integrations, registry = await _loaded(_config(url))
    provider = FakeProvider(
        [
            ((), (_call("ledger_summary"),)),
            (("Seu saldo é R$ 123,45.",), ()),
            (("De nada, o saldo segue 123,45.",), ()),
        ]
    )
    turns: list[str] = []
    agent = Agent(
        provider,
        Dispatcher(conversational=True, tool_registry=registry),
        tool_registry=registry,
        turn_sink=lambda _, turn: turns.append(turn.assistant),
    )

    await agent.run("quanto sobrou?")
    assert agent.drain_turns() == [] and turns == []  # the turn that read it
    await agent.run("valeu, e lembra que gosto de café")
    [later] = agent.drain_turns()
    assert later.user.startswith("valeu") and later.assistant == "" and later.used_tools
    [call] = [e for e in logged if e["kind"] == "tool_call"]
    assert "123,45" not in str(call) and call["output"].startswith("[")
    await integrations.stop()


async def test_asking_for_a_write_already_keeps_the_turn_out(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "brain.core.dispatcher.event_log.log", lambda kind, **f: logged.append({"kind": kind, **f})
    )
    integrations, registry = await _loaded(_config(url))
    add = _call("ledger_add", amount=50, description="feira")
    provider = FakeProvider(
        [((), (add,)), (("Posso lançar R$ 50,00 da feira?",), ()), (("Lançado.",), ())]
    )
    agent = Agent(
        provider,
        Dispatcher(conversational=True, tool_registry=registry),
        tool_registry=registry,
    )
    await agent.run("lança 50 da feira")
    assert agent.drain_turns() == [] and CALLS == []
    await agent.run("sim")
    assert [c[0] for c in CALLS] == ["add"] and agent.drain_turns() == []
    assert "feira" not in str([e for e in logged if e["kind"] == "tool_call"])
    await integrations.stop()


async def test_a_resumed_conversation_keeps_the_guard_even_with_the_service_down(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings.mcp, "services", {"ledger": _config(url)})
    dispatcher = Dispatcher(conversational=True, tool_registry=ToolRegistry())
    dispatcher.restore_web_guard(
        [Message("tool", "saldo R$ 1,00", tool_call_id="c", name="ledger_summary")]
    )
    assert dispatcher.tainted and dispatcher.private_calls == 1


def test_the_wire_log_hides_what_involves_a_private_service(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from brain import httplog
    from brain.eventlog import mark_private

    mark_private(False)
    monkeypatch.setattr(settings.mcp, "services", {"ledger": _config(url)})
    logged: list[Any] = []
    monkeypatch.setattr(httplog.event_log, "log", lambda kind, **f: logged.append(f["body"]))

    def request(body: Any) -> None:
        httplog._log_request("r", "llm", "POST", "http://x", {}, body)

    def response(body: Any) -> None:
        httplog._log_response("r", "llm", 200, {}, body, ttfb_ms=1, total_ms=1, body_bytes=1)

    schema = {"function": {"name": "ledger_add"}}
    plain = {"messages": [{"role": "user", "content": "oi"}], "tools": [schema]}
    request(plain)  # offering the tool is not using it
    response('{"message": {"content": "oi"}}')
    assert logged == [plain, '{"message": {"content": "oi"}}']

    logged.clear()
    call = {"function": {"name": "ledger_add", "arguments": {"amount": 1}}}
    request({"messages": [{"role": "assistant", "tool_calls": [call]}]})
    response('data: {"delta": {"tool_calls": [{"function": {"name": "ledger_add"}}]}}')
    mark_private()
    request(plain)
    response("saldo R$ 1,00")
    mark_private(False)
    assert logged == [httplog.PRIVATE] * 4


def test_bad_configuration_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpSettings(services={"Meu_Banco": {"url": "http://x/mcp"}})
    with pytest.raises(ValidationError):
        McpServiceSettings(url="ftp://x")
    with pytest.raises(ValidationError):
        McpServiceSettings(url="http://x", tools={"a": "admin"})
