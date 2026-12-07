"""O sonho do mundo: consultas do dia em lote, corroboração por domínio, volatilidade e poda."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from brain.config import MemoryV2Settings
from brain.core.agent import Agent
from brain.core.session import Turn, WebRead
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.models import Consultation, Evidence, TranscriptTurn
from brain.memory.v2.night import Budget, PhaseContext, SessionMaterial
from brain.memory.v2.store import InMemoryDocStore, V2Data
from brain.memory.v2.transcripts import TranscriptWriter, domains_of
from brain.memory.v2.world import WorldPhase, open_questions, todays_reads
from tests.test_extraction import FakeEmbedder
from tests.test_v2_reflect import Reflector

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)
CLAIM = "Acho que a versão 3.14 do Python saiu em outubro."
SEARCH = (
    "1. Python 3.14 chega | https://www.python.org/news | Lançamento\n"
    "2. O que mudou | https://g1.globo.com/tec/py | Resumo"
)


def mat() -> list[SessionMaterial]:
    return [
        SessionMaterial(
            "sess", [TranscriptTurn("sess", 0, "saiu o python novo?", "Vou ver.", at=NOW)]
        )
    ]


def ctx_for(llm: Any, data: V2Data | None = None, material: Any = None) -> PhaseContext:
    return PhaseContext(
        data=data or V2Data.over(InMemoryDocStore()),
        config=MemoryV2Settings(enabled=True),
        material=mat() if material is None else material,
        budget=Budget(10**9, 10**6),
        cheap=llm,
        reflect=llm,
        embedder=FakeEmbedder(),
        clock=lambda: NOW,
    )


def read(data: V2Data, seq: int = 0, text: str = SEARCH, tool: str = "web_search") -> None:
    data.consultations.save(
        Consultation(
            "sess", 0, seq, tool, "python 3.14", domains_of(tool, "https://x.org", text), text, NOW
        )
    )


def new(**kw: Any) -> dict[str, Any]:
    return {
        "action": "new",
        "statement": CLAIM,
        "category": "tecnologia",
        "category_definition": "Fatos de tecnologia",
        "valence": "neutra",
        "volatility": "atual",
        "sources": ["C1"],
        **kw,
    }


# --- capturing the reads ------------------------------------------------------------------------


def test_the_domains_of_a_search_and_of_a_fetch() -> None:
    assert domains_of("web_search", "q", SEARCH) == ["python.org", "g1.globo.com"]
    assert domains_of("web_fetch", "https://www.exemplo.com/a", "texto") == ["exemplo.com"]


def test_the_transcript_writer_keeps_the_reads_cut_and_masked() -> None:
    data = V2Data.over(InMemoryDocStore())
    secret = "sk-abcdefghijklmnopqrstuvwxyz0123456789"
    turn = Turn(
        "oi",
        "ok",
        index=0,
        used_tools=True,
        consultations=(WebRead("web_search", "python", f"{SEARCH}\n{secret}" + "x" * 5000),),
    )
    TranscriptWriter(data, clock=lambda: NOW).write("sess", turn)
    (stored,) = data.consultations.list()
    assert len(stored.text) <= 1500 and secret not in stored.text
    assert stored.domains == ["python.org", "g1.globo.com"] and stored.id == "sess:000000:0"


def test_the_agent_collects_only_successful_web_reads() -> None:
    from brain.llm.types import Message, ToolCall

    agent = Agent.__new__(Agent)
    agent._web_reads = []
    calls = (
        ToolCall("1", "web_search", {"query": "python"}),
        ToolCall("2", "web_fetch", {"url": "https://a.org"}),
        ToolCall("3", "read_file", {"path": "x"}),
        ToolCall("4", "web_fetch", {"url": "https://b.org"}),
    )
    results = [
        Message("tool", "resultado", tool_call_id="1", name="web_search"),
        Message("tool", "ERRO: fora do ar", tool_call_id="2", name="web_fetch"),
        Message("tool", "segredo do arquivo", tool_call_id="3", name="read_file"),
        Message("tool", "página", tool_call_id="4", name="web_fetch"),
    ]
    agent._note_web_reads(calls, results)
    assert [(r.tool, r.target) for r in agent._web_reads] == [
        ("web_search", "python"),
        ("web_fetch", "https://b.org"),
    ]


def test_the_reads_of_the_day_are_only_the_ones_being_read_and_at_most_ten() -> None:
    data = V2Data.over(InMemoryDocStore())
    for i in range(14):
        read(data, seq=i)
    data.consultations.save(Consultation("other", 7, 0, "web_search", "x", [], "fora", NOW))
    found = todays_reads(ctx_for(Reflector(), data))
    assert len(found) == 10 and all(c.session_id == "sess" for c in found)


# --- the dream ----------------------------------------------------------------------------------


async def test_two_sources_of_different_domains_corroborate() -> None:
    data = V2Data.over(InMemoryDocStore())
    read(data)
    llm = Reflector({"proposals": [new()]})
    await WorldPhase().run(ctx_for(llm, data))
    (belief,) = data.beliefs.list()
    domains = {e.domain for e in belief.evidence_for if e.kind == "source"}
    assert domains == {"python.org", "g1.globo.com"}
    assert (
        belief.about == "world" and belief.volatility == "atual" and belief.category == "tecnologia"
    )
    one = BeliefBook(V2Data.over(InMemoryDocStore()), FakeEmbedder())
    lone, _ = one.create("x", "t", Evidence("source", domain="python.org", at=NOW), about="world")
    assert belief.alpha > lone.alpha


async def test_ten_pages_of_one_site_are_one_voice() -> None:
    data = V2Data.over(InMemoryDocStore())
    text = "\n".join(f"{i}. p | https://python.org/p{i} | x" for i in range(6))
    read(data, text=text)
    await WorldPhase().run(ctx_for(Reflector({"proposals": [new()]}), data))
    (belief,) = data.beliefs.list()
    assert [e.domain for e in belief.evidence_for] == ["python.org"]


async def test_a_citation_that_does_not_exist_is_refused() -> None:
    data = V2Data.over(InMemoryDocStore())
    read(data)
    llm = Reflector(
        {
            "proposals": [
                new(sources=["C9"]),
                new(sources=[], evidence=["S9:t9"]),
                new(domains=["inventado.com"]),
                new(sources=[], evidence=[]),
            ]
        }
    )
    result = await WorldPhase().run(ctx_for(llm, data))
    assert data.beliefs.list() == [] and "citacao_inexistente" in result.summary
    assert "sem_evidencia" in result.summary and "dominio_inexistente" in result.summary


async def test_a_line_of_the_conversation_is_evidence_without_any_read() -> None:
    data = V2Data.over(InMemoryDocStore())
    llm = Reflector({"proposals": [new(sources=[], evidence=["S1:t0"], volatility=None)]})
    await WorldPhase().run(ctx_for(llm, data))
    (belief,) = data.beliefs.list()
    assert belief.volatility == "estavel" and belief.evidence_for[0].turn == 0


async def test_an_invalid_volatility_or_valence_is_refused() -> None:
    data = V2Data.over(InMemoryDocStore())
    read(data)
    llm = Reflector({"proposals": [new(volatility="eterna"), new(valence="meh")]})
    await WorldPhase().run(ctx_for(llm, data))
    assert data.beliefs.list() == []


async def test_without_lines_or_reads_the_layer_does_not_call_the_model() -> None:
    llm = Reflector({"proposals": [new()]})
    result = await WorldPhase().run(ctx_for(llm, material=[]))
    assert result.status == "skipped" and llm.calls == []


async def test_the_reads_reach_the_model_as_data_cut_to_the_limit() -> None:
    data = V2Data.over(InMemoryDocStore())
    read(data, text=SEARCH + " " + "z" * 4000)
    llm = Reflector({"proposals": []})
    await WorldPhase().run(ctx_for(llm, data))
    sent = llm.calls[0][1]
    assert "C1 (web_search: python 3.14" in sent and "z" * 1600 not in sent


# --- reinforcing, expiring and open questions ---------------------------------------------------


def world_belief(data: V2Data, volatility: str, days_old: int) -> str:
    book = BeliefBook(data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: NOW)
    then = NOW - timedelta(days=days_old)
    belief, _ = book.create(
        f"Acho que o fato {volatility} {days_old}",
        "tecnologia",
        Evidence("source", domain="a.org", at=then),
        about="world",
        merge=False,
        attributes={"volatility": volatility},
    )
    data.beliefs.update(belief.id, status="active", alpha=5.0, beta=1.0)
    return belief.id


async def test_a_stale_news_belief_is_pruned_but_a_stable_one_stays() -> None:
    data = V2Data.over(InMemoryDocStore())
    stale = world_belief(data, "noticia", 5)
    fresh = world_belief(data, "noticia", 1)
    stable = world_belief(data, "estavel", 400)
    result = await WorldPhase().run(ctx_for(Reflector(), data, material=[]))
    assert data.beliefs.get(stale).status == "retired"  # type: ignore[union-attr]
    assert data.beliefs.get(fresh).status == "active"  # type: ignore[union-attr]
    assert data.beliefs.get(stable).status == "active"  # type: ignore[union-attr]
    assert "1 vencida(s)" in result.summary
    causes = [p.cause for p in data.belief_history.list({"belief_id": stale})]
    assert "expired" in causes


async def test_news_loses_certainty_faster_than_a_stable_fact() -> None:
    data = V2Data.over(InMemoryDocStore())
    news = world_belief(data, "noticia", 0)
    stable = world_belief(data, "estavel", 0)
    later = BeliefBook(
        data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: NOW + timedelta(days=6)
    )
    later.review_all()
    assert data.beliefs.get(news).alpha < data.beliefs.get(stable).alpha  # type: ignore[union-attr]


async def test_a_read_can_reinforce_a_belief_she_already_has() -> None:
    data = V2Data.over(InMemoryDocStore())
    belief_id = world_belief(data, "atual", 2)
    read(data)
    proposal = {"action": "reinforce", "target": belief_id, "sources": ["C1"], "evidence": []}
    await WorldPhase().run(ctx_for(Reflector({"proposals": [proposal]}), data))
    domains = {e.domain for e in data.beliefs.get(belief_id).evidence_for}  # type: ignore[union-attr]
    assert {"python.org", "g1.globo.com", "a.org"} <= domains


def test_an_unsure_belief_that_weighs_a_lot_is_an_open_question() -> None:
    data = V2Data.over(InMemoryDocStore())
    unsure = world_belief(data, "atual", 0)
    sure = world_belief(data, "estavel", 0)
    data.beliefs.update(unsure, alpha=1.2, beta=1.5, valence=1.0, activation=1.0)
    data.beliefs.update(sure, alpha=9.0, beta=1.0, valence=1.0, activation=1.0)
    book = BeliefBook(data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: NOW)
    asking = open_questions(data, book, MemoryV2Settings())
    assert [b.id for b in asking] == [unsure]


async def test_an_open_question_comes_back_when_the_conversation_touches_it() -> None:
    from brain.memory.v2.context import V2Context
    from tests.test_v2_context import quiet

    data = V2Data.over(InMemoryDocStore())
    unsure = world_belief(data, "atual", 0)
    data.beliefs.update(
        unsure,
        statement="Acho que o preço do dólar passou de seis reais",
        alpha=1.2,
        beta=1.5,
        valence=1.0,
        activation=1.0,
        status="candidate",
    )
    belief = data.beliefs.get(unsure)
    belief.embedding = FakeEmbedder().embed(belief.statement)  # type: ignore[union-attr]
    data.beliefs.save(belief)  # type: ignore[arg-type]
    ctx = V2Context(data, FakeEmbedder(), config=quiet(), relevance=0.1, clock=lambda: NOW)
    sections = dict(await ctx.preview("e o preço do dólar, passou de seis reais?"))
    assert "dólar" in sections["opinioes"]
