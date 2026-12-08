"""Aceite da Memória V3 (ADR-029 e 030), de ponta a ponta com modelos roteirizados.

Uma conversa irritante muda o humor; o humor muda a ordem de tom do prompt (e só ela); a noite
move a personalidade, forma uma crença sobre ela mesma e conta tudo no diário; o dashboard mostra
o caminho. Nada aqui chama um
modelo ou a rede de verdade.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from brain.config import MemoryV2Settings
from brain.core.session import Turn
from brain.dashboard.routes import build_api
from brain.dashboard.sources import Sources
from brain.eventlog import bind_session
from brain.llm.base import LLMProvider
from brain.llm.types import LLMResponse, Message
from brain.memory.v2.affect import AffectBook
from brain.memory.v2.context import V2Context
from brain.memory.v2.live import LiveReactor
from brain.memory.v2.models import TranscriptTurn, Watermark
from brain.memory.v2.night import NightRunner, default_phases
from brain.memory.v2.persona import PersonaBook
from brain.memory.v2.store import InMemoryDocStore, V2Data
from brain.tools.base import Tier
from tests.test_extraction import FakeEmbedder

DAY = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
NIGHT = DAY + timedelta(hours=15)


class Script(LLMProvider):
    """One model that plays the live judge and the personality."""

    name: ClassVar[str] = "script"

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def chat(self, messages: list[Message], **kwargs: Any) -> LLMResponse:
        system = messages[0].content or ""
        self.calls.append(system[:40])
        if system.startswith("Você é a Juniper, sentindo em tempo real"):
            out: Any = {
                "reaction": {
                    "kind": "irritação", "concern": "bem-estar-do-petrus", "effect": -0.9,
                    "novelty": 1.0, "about": "self", "grievance": False,
                }
            }  # fmt: skip
        elif system.startswith("Você é a Juniper, relendo como você foi"):
            label = "S1:t0"
            out = {"conversas": [{"conversa": "S1", "estados": [
                {"traco": "assertividade", "valor": 0.95, "evidencia": [label], "reacao": 0},
                {"traco": "entusiasmo", "valor": 0.1, "evidencia": [label], "reacao": -1},
            ]}], "marcou": ["Fiquei seca com ele."]}  # fmt: skip
        elif system.startswith("Você é a Juniper, refletindo à noite sobre o SEU PRÓPRIO"):
            out = {"proposals": [{
                "level": 1,
                "statement": "Percebo que eu respondo curto quando ele pede um assunto.",
                "category": "jeito de responder", "category_definition": "Como ela responde",
                "valence": "neutra", "evidence": ["S1:t0"],
            }]}  # fmt: skip
        else:
            out = {}
        return LLMResponse(Message("assistant", json.dumps(out)), model="m", provider="s")

    def stream(self, messages: list[Message], **kwargs: Any) -> Any:
        raise NotImplementedError

    async def health_check(self) -> bool:
        return True


@pytest.fixture
async def world(tmp_path: Path) -> Any:
    class W:
        data = V2Data.over(InMemoryDocStore())
        llm = Script()
        clock = [DAY]

        def now(self) -> datetime:
            return self.clock[0]

    return W()


async def test_a_provocation_changes_the_mood_the_mood_changes_the_voice_and_only_the_voice(
    world: Any,
) -> None:
    bind_session("sessao-v3")
    config = MemoryV2Settings(enabled=True)
    live = LiveReactor(world.data, world.llm, config=config, clock=world.now)
    context = V2Context(world.data, FakeEmbedder(), config=config, clock=world.now)

    before = dict(await context.preview("bom dia, tudo bem?"))
    assert "voz" not in before  # her usual self: no order of tone

    for index in range(2):
        assert await live.react("sessao-v3", Turn("você é uma inútil", "Poxa.", index=index))

    after = dict(await context.preview("bom dia, tudo bem?"))
    assert "hostil" in after["estado"] or "pra baixo" in after["estado"]
    assert "voz" in after and "secas" in after["voz"] and "sem emoji" in after["voz"]
    # the order is for the tone, and says so: the actions are not hers to bend
    assert "nunca a escolha de ferramentas" in after["voz"]
    assert "sinal" not in after  # nothing is held back from her: no gag, no welcome mode


async def test_the_night_forms_self_beliefs_and_tells_how_she_changed(
    world: Any,
) -> None:
    data = world.data
    PersonaBook(data, clock=lambda: DAY - timedelta(days=1)).ensure()
    data.transcripts.save(TranscriptTurn("sessA", 0, "me conta de jazz", "Conto sim.", at=DAY))
    data.watermarks.save(Watermark("sessA", 0, 1, DAY))
    book = AffectBook(data, clock=lambda: NIGHT)
    for hours in (1, 20, 30):  # the same feeling on more than one day
        book.record(
            "irritação", -0.6, 0.7, ["turn:sessA:0"], occurred_at=NIGHT - timedelta(hours=hours)
        )

    runner = NightRunner(
        data,
        config=MemoryV2Settings(enabled=True),
        phases=default_phases(),
        cheap=world.llm,
        reflect=world.llm,
        embedder=FakeEmbedder(),
        clock=lambda: NIGHT,
    )
    report = await runner.run()

    # REM: the states became traits and her own history became self-knowledge
    state = data.persona.current()
    assert state is not None and state.traits["assertividade"].value > 0.7
    assert state.traits["entusiasmo"].value < 0.6 and state.recent == ["Fiquei seca com ele."]
    (mine,) = data.beliefs.list({"about": "self"})
    assert mine.depth == 1 and mine.evidence_for[0].turn == 0  # born from a turn, not a template
    # and the diary says it
    assert report.journal is not None and "Como mudei:" in report.journal
    assert report.run is not None and report.run.status == "done"
    assert [r.name for r in report.results][-3:] == ["refine", "rem", "prune"]


async def test_the_dashboard_shows_the_road_she_took(world: Any) -> None:
    await test_the_night_forms_self_beliefs_and_tells_how_she_changed(world)
    api = build_api(Sources(data=world.data, transcripts=True))

    async def get(path: str, **params: Any) -> Any:
        status, body = await api.handle(path, {k: [str(v)] for k, v in params.items()})
        assert status == 200, (path, body)
        return body

    persona = await get("/persona")
    assert len(persona["history"]) >= 2 and "baselines" in persona["history"][-1]
    why = await get("/evolution/why", version=persona["state"]["version"])
    assert why["recent"] == ["Fiquei seca com ele."]
    mine = await get("/beliefs", about="self")
    assert mine["items"]
    detail = await get(f"/beliefs/{mine['items'][0]['id']}")
    assert detail["history"]
    assert (await get("/voice"))["active"]


def test_fala_livre_acao_protegida_the_tools_keep_their_tiers() -> None:
    """ADR-029: free speech, protected action. Reading the web asks nothing and writes nothing;
    nothing here widens what a tool may do."""
    from brain.tools.web import WebFetch, WebSearch

    assert WebSearch.tier is Tier.READ
    assert WebFetch.tier is Tier.READ


def test_httpx_is_the_only_network_door_of_the_web_module() -> None:
    import brain.web.fetch as fetch
    import brain.web.search as search

    assert fetch.httpx is httpx and search.httpx is httpx
