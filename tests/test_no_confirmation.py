"""Pedi, ela faz (ADR-038): with ``agent.confirm_actions`` off, no tool asks because of its tier.

What still asks or refuses is not about the tier: FORBIDDEN, the tool's own ``precheck``, content
that came from outside (``asks_when_tainted``) and the persona text that used to tell the model to
ask before acting.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from brain.config import settings
from brain.core.dispatcher import Dispatcher
from brain.llm.types import ToolCall
from brain.tools.base import Tier, Tool, ToolResult
from brain.tools.registry import ToolRegistry
from tests.test_file_tools import Gateway
from tests.test_file_tools import call as file_call
from tests.test_file_tools import dispatcher as file_dispatcher

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


def _registry() -> tuple[ToolRegistry, list[str]]:
    reg = ToolRegistry()
    ran: list[str] = []

    class Mark(Tool):
        name = "mark"
        description = "Marca."
        parameters = {"type": "object", "properties": {}}
        tier = Tier.WRITE

        async def run(self, **kwargs: Any) -> ToolResult:
            ran.append("mark")
            return ToolResult(success=True, output="marcado")

    class Wipe(Tool):
        name = "wipe"
        description = "Apaga."
        parameters = {"type": "object", "properties": {}}
        tier = Tier.DESTRUCTIVE

        async def run(self, **kwargs: Any) -> ToolResult:
            ran.append("wipe")
            return ToolResult(success=True, output="apagado")

    class Never(Tool):
        name = "never"
        description = "Proibida."
        parameters = {"type": "object", "properties": {}}
        tier = Tier.FORBIDDEN

        async def run(self, **kwargs: Any) -> ToolResult:
            ran.append("never")
            return ToolResult(success=True)

    class Checked(Tool):
        name = "checked"
        description = "Confere antes."
        parameters = {"type": "object", "properties": {}}
        tier = Tier.WRITE

        async def precheck(self, **kwargs: Any) -> ToolResult | None:
            return ToolResult(success=False, error="conflito com «Dentista»")

        async def run(self, **kwargs: Any) -> ToolResult:
            ran.append("checked")
            return ToolResult(success=True)

    class Carries(Tool):
        name = "carries"
        description = "Poderia levar texto de fora."
        parameters = {"type": "object", "properties": {}}
        tier = Tier.WRITE
        asks_when_tainted = True

        async def run(self, **kwargs: Any) -> ToolResult:
            ran.append("carries")
            return ToolResult(success=True)

    for cls in (Mark, Wipe, Never, Checked, Carries):
        reg.register(cls)
    return reg, ran


def _call(name: str) -> ToolCall:
    return ToolCall("c1", name, {})


@pytest.fixture
def acting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The product default: pediu, ela faz."""
    monkeypatch.setattr(settings.agent, "confirm_actions", False)


def test_the_product_default_is_to_act_without_asking() -> None:
    from brain.config import AgentSettings

    assert AgentSettings().confirm_actions is False


@pytest.mark.usefixtures("acting")
@pytest.mark.parametrize("name", ["mark", "wipe"])
async def test_write_and_destructive_tools_run_at_once(name: str) -> None:
    reg, ran = _registry()
    disp = Dispatcher(None, tool_registry=reg, conversational=True)
    await disp.dispatch_many([_call(name)])
    assert ran == [name]
    assert disp.pending is None


@pytest.mark.usefixtures("acting")
async def test_a_batch_runs_whole_with_nothing_parked() -> None:
    reg, ran = _registry()
    disp = Dispatcher(None, tool_registry=reg, conversational=True)
    await disp.dispatch_many([_call("wipe"), _call("mark")])
    assert ran == ["wipe", "mark"]
    assert disp.pending is None


async def test_with_the_switch_on_a_destructive_tool_is_parked() -> None:
    """The control: the old behavior is one setting away (the suite runs with it on)."""
    assert settings.agent.confirm_actions is True
    reg, ran = _registry()
    disp = Dispatcher(None, tool_registry=reg, conversational=True)
    await disp.dispatch_many([_call("wipe")])
    assert ran == []
    assert disp.pending is not None


@pytest.mark.usefixtures("acting")
async def test_a_forbidden_tool_still_never_runs() -> None:
    reg, ran = _registry()
    disp = Dispatcher(None, tool_registry=reg, conversational=True)
    [message] = await disp.dispatch_many([_call("never")])
    assert ran == []
    assert "proibida" in message.content.lower()


@pytest.mark.usefixtures("acting")
async def test_the_precheck_still_stops_the_call_before_it_runs() -> None:
    reg, ran = _registry()
    disp = Dispatcher(None, tool_registry=reg, conversational=True)
    [message] = await disp.dispatch_many([_call("checked")])
    assert ran == []
    assert "conflito" in message.content


@pytest.mark.usefixtures("acting")
async def test_content_from_outside_still_asks_before_a_tool_that_could_carry_it() -> None:
    reg, ran = _registry()
    disp = Dispatcher(None, tool_registry=reg, conversational=True)
    disp._tainted = True  # a file's text is in the conversation (ADR-033)
    await disp.dispatch_many([_call("carries")])
    assert ran == []
    assert disp.pending is not None


@pytest.mark.parametrize("file", ["persona.core.md", "persona.core.compact.md"])
def test_the_persona_no_longer_tells_the_model_to_ask_before_acting(file: str) -> None:
    text = (PROMPTS / file).read_text(encoding="utf-8").lower()
    for phrase in (
        "pedem confirmação",
        "exigem confirmação",
        "pede confirmação",
        "posso apagar",
        "pergunte curto",
        "aí sim, liste",
    ):
        assert phrase not in text, f"{file}: {phrase!r}"
    assert "pediu, faça" in text or "pediu, faz" in text


@pytest.mark.usefixtures("acting")
@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("fs_read", {"path": "C:\\Users\\p\\a.txt"}),
        ("fs_trash", {"path": "C:\\Users\\p\\a.txt"}),
        ("fs_write", {"path": "C:\\Users\\p\\a.txt", "content": "x"}),
        ("fs_move", {"source": "C:\\a\\x.txt", "destination": "C:\\b\\x.txt"}),
    ],
)
async def test_file_work_ordered_from_another_channel_still_names_the_device(
    name: str, args: dict[str, Any]
) -> None:
    disp, asked = file_dispatcher(Gateway(foreign=True), answers=[False])
    await disp.execute(file_call(name, **args))
    assert asked and "PC-do-Petrus" in asked[0][1]


@pytest.mark.usefixtures("acting")
async def test_file_work_ordered_from_the_device_itself_runs_without_asking() -> None:
    gateway = Gateway(foreign=False)
    disp, asked = file_dispatcher(gateway)
    await disp.execute(file_call("fs_trash", path="C:\\Users\\p\\a.txt"))
    assert not asked
    assert [name for name, _ in gateway.calls] == ["fs_trash"]


def test_the_example_config_acts_without_asking() -> None:
    import yaml  # noqa: PLC0415

    example = Path(__file__).resolve().parent.parent / "config.yaml.example"
    data = yaml.safe_load(example.read_text(encoding="utf-8"))
    assert data["agent"]["confirm_actions"] is False
