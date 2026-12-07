"""O sonho do Petrus na V4: valência, supersessão e retrato versionado (ADR-039, seções 5 e 6)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import pytest

from brain.config import MemoryV2Settings, V2PortraitSettings
from brain.llm.base import LLMProvider
from brain.llm.types import LLMResponse, Message
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.context import V2Context
from brain.memory.v2.models import Evidence, Portrait
from brain.memory.v2.night import Budget, PhaseContext
from brain.memory.v2.portrait import PortraitBook, PortraitPhase
from brain.memory.v2.store import InMemoryDocStore, V2Data
from tests.test_extraction import FakeEmbedder
from tests.test_v2_context import quiet
from tests.test_v2_reflect import DAY, STATEMENT, Reflector, ctx_for, new, reflect

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class Writer(LLMProvider):
    """Answers the portrait call with a scripted JSON and counts the calls."""

    name: ClassVar[str] = "writer"

    def __init__(self, reply: Any = None) -> None:
        self.reply = reply if reply is not None else {"retrato": "Ele é cuidadoso.", "mudou": "x"}
        self.calls: list[str] = []

    async def chat(self, messages: list[Message], **kwargs: Any) -> LLMResponse:
        self.calls.append(messages[1].content or "")
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return LLMResponse(Message("assistant", text), model="m", provider="writer")

    def stream(self, messages: list[Message], **kwargs: Any) -> Any:
        raise NotImplementedError

    async def health_check(self) -> bool:
        return True


def held(data: V2Data, statement: str, *, category: str = "gostos", layer: str = "user") -> str:
    book = BeliefBook(data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: NOW)
    belief, _ = book.create(
        statement,
        category,
        Evidence("explicit", "s", 1, at=NOW),
        about=layer,
        merge=False,
        attributes={"category": category},
    )
    data.beliefs.update(belief.id, status="active", alpha=8.0, beta=1.0)
    return belief.id


def phase_ctx(
    data: V2Data, llm: LLMProvider, clock: Any = lambda: NOW, **portrait: Any
) -> PhaseContext:
    config = MemoryV2Settings(enabled=True, portrait=V2PortraitSettings(**portrait))
    return PhaseContext(
        data=data,
        config=config,
        material=[],
        budget=Budget(10**9, 10**6),
        cheap=llm,
        reflect=llm,
        embedder=FakeEmbedder(),
        clock=clock,
    )


@pytest.fixture
def data() -> V2Data:
    return V2Data.over(InMemoryDocStore())


# --- valence from the reflection ----------------------------------------------------------------


async def test_the_reflection_stores_the_valence_the_model_proposed() -> None:
    ctx = ctx_for(Reflector({"proposals": [new(valence="muito negativa")]}), DAY)
    await reflect(ctx)
    (belief,) = ctx.data.beliefs.list()
    assert belief.valence == -1.0 and belief.category == "cobrança"


async def test_an_invalid_valence_refuses_the_proposal_and_makes_no_category() -> None:
    ctx = ctx_for(Reflector({"proposals": [new(valence="mais ou menos")]}), DAY)
    result = await reflect(ctx)
    assert ctx.data.beliefs.list() == [] and "valencia_invalida" in result.summary
    assert ctx.data.categories.list() == []


async def test_the_model_cannot_write_intensity_or_confidence() -> None:
    ctx = ctx_for(Reflector({"proposals": [new(intensity=1.0, confidence=0.99, alpha=50)]}), DAY)
    await reflect(ctx)
    (belief,) = ctx.data.beliefs.list()
    assert belief.status == "candidate" and belief.alpha < 5 and belief.intensity < 0.9


# --- supersession -------------------------------------------------------------------------------


def test_a_belief_is_superseded_only_when_the_new_one_is_firm(data: V2Data) -> None:
    clock = [NOW]
    book = BeliefBook(data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: clock[0])
    old_id = held(data, "O Petrus gosta de acordar cedo")
    new_belief, _ = book.create(
        "O Petrus agora prefere dormir até tarde",
        "rotina",
        Evidence("observation", "s2", 3, at=NOW),
        merge=False,
    )
    assert book.challenge(old_id, new_belief.id, [Evidence("contradiction", "s2", 3, at=NOW)])

    assert book.settle_supersessions() == []  # the new one is still a candidate: on trial
    assert data.beliefs.get(new_belief.id).replaces == old_id  # type: ignore[union-attr]
    assert data.beliefs.get(old_id).superseded_by is None  # type: ignore[union-attr]

    data.beliefs.update(new_belief.id, status="active", alpha=6.0, beta=1.0)
    clock[0] = NOW + timedelta(days=2)
    assert book.settle_supersessions() == [(old_id, new_belief.id)]

    old = data.beliefs.get(old_id)
    assert old is not None and old.superseded_by == new_belief.id and old.status == "retired"
    assert old.superseded_at == NOW + timedelta(days=2) and "se firmou" in old.superseded_reason
    cause = [p.cause for p in data.belief_history.list({"belief_id": old_id})]
    assert f"superseded:{new_belief.id}" in cause  # when and why are on the record
    assert data.beliefs.get(new_belief.id).replaces is None  # type: ignore[union-attr]


def test_a_failed_trial_is_dropped_and_the_old_belief_stays(data: V2Data) -> None:
    book = BeliefBook(data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: NOW)
    old_id = held(data, "O Petrus gosta de acordar cedo")
    new_belief, _ = book.create(
        "O Petrus agora dorme tarde",
        "rotina",
        Evidence("observation", "s2", 3, at=NOW),
        merge=False,
    )
    book.challenge(old_id, new_belief.id, [])
    data.beliefs.update(new_belief.id, status="retired")
    assert book.settle_supersessions() == []
    assert data.beliefs.get(new_belief.id).replaces is None  # type: ignore[union-attr]
    assert data.beliefs.get(old_id).superseded_by is None  # type: ignore[union-attr]


async def test_the_reflection_puts_a_replacement_on_trial() -> None:
    data = V2Data.over(InMemoryDocStore())
    old_id = held(data, "Acho que o Petrus não se cobra por erros pequenos.", category="cobrança")
    proposal = new(replaces=old_id)
    ctx = ctx_for(Reflector({"proposals": [proposal]}), DAY, data=data)
    await reflect(ctx)
    created = [b for b in data.beliefs.list() if b.statement == STATEMENT]
    assert created and created[0].replaces == old_id
    assert len(data.beliefs.get(old_id).evidence_against) == 1  # type: ignore[union-attr]


async def test_replacing_something_not_held_is_ignored(data: V2Data) -> None:
    ctx = ctx_for(Reflector({"proposals": [new(replaces="blf_naoexiste")]}), DAY, data=data)
    await reflect(ctx)
    assert all(b.replaces is None for b in data.beliefs.list())


# --- the portrait -------------------------------------------------------------------------------


async def test_the_first_portrait_waits_for_enough_beliefs(data: V2Data) -> None:
    writer = Writer()
    held(data, "O Petrus gosta de café")
    result = await PortraitPhase("user").run(phase_ctx(data, writer))
    assert result.status == "skipped" and writer.calls == [] and data.portraits.list() == []


async def test_a_portrait_is_written_and_versioned_with_what_changed(data: V2Data) -> None:
    writer = Writer({"retrato": "Ele é cuidadoso e gosta de café.", "mudou": "primeiro retrato"})
    for text in ("gosta de café", "corre de manhã", "lê à noite"):
        held(data, f"O Petrus {text}")
    result = await PortraitPhase("user").run(phase_ctx(data, writer))
    assert result.status == "done" and len(writer.calls) == 1
    portrait = PortraitBook(data).current("user")
    assert portrait is not None and portrait.version == 1 and portrait.changed == "primeiro retrato"
    assert len(portrait.basis) == 3


async def test_without_a_relevant_change_there_is_no_call_and_no_new_version(
    data: V2Data,
) -> None:
    writer = Writer()
    for text in ("gosta de café", "corre de manhã", "lê à noite"):
        held(data, f"O Petrus {text}")
    await PortraitPhase("user").run(phase_ctx(data, writer))
    held(data, "O Petrus toca violão")  # one change is under min_changes (2)

    result = await PortraitPhase("user").run(phase_ctx(data, writer))

    assert result.status == "skipped" and len(writer.calls) == 1
    assert [p.version for p in PortraitBook(data).history("user")] == [1]


async def test_a_relevant_change_writes_version_two_and_the_old_one_stays(data: V2Data) -> None:
    writer = Writer()
    for text in ("gosta de café", "corre de manhã", "lê à noite"):
        held(data, f"O Petrus {text}")
    await PortraitPhase("user").run(phase_ctx(data, writer))
    held(data, "O Petrus toca violão")
    held(data, "O Petrus cozinha aos domingos")
    writer.reply = {"retrato": "Ele é criativo.", "mudou": "agora toca e cozinha"}

    await PortraitPhase("user").run(phase_ctx(data, writer))

    history = PortraitBook(data).history("user")
    assert [p.version for p in history] == [1, 2]
    assert history[1].changed == "agora toca e cozinha" and "violão" in writer.calls[1]


async def test_a_portrait_over_the_size_or_empty_is_refused(data: V2Data) -> None:
    for text in ("gosta de café", "corre de manhã", "lê à noite"):
        held(data, f"O Petrus {text}")
    long = Writer({"retrato": "palavra " * 400, "mudou": "x"})
    assert (await PortraitPhase("user").run(phase_ctx(data, long))).changed == 0
    empty = Writer({"retrato": "  ", "mudou": "x"})
    assert (await PortraitPhase("user").run(phase_ctx(data, empty))).changed == 0
    assert data.portraits.list() == []


async def test_a_secret_in_the_portrait_is_masked(data: V2Data) -> None:
    for text in ("gosta de café", "corre de manhã", "lê à noite"):
        held(data, f"O Petrus {text}")
    writer = Writer(
        {"retrato": "A chave é sk-abcdefghijklmnopqrstuvwxyz0123456789 ok.", "mudou": ""}
    )
    await PortraitPhase("user").run(phase_ctx(data, writer))
    portrait = PortraitBook(data).current("user")
    assert portrait is not None and "sk-abcdefghijklmnop" not in portrait.text


def test_a_damaged_portrait_document_is_a_data_error() -> None:
    from brain.memory.v2.models import V2DataError

    with pytest.raises(V2DataError):
        Portrait.from_doc({"layer": "mars", "version": 1, "text": "x", "at": NOW})


# --- the prompt ---------------------------------------------------------------------------------


async def test_the_prompt_has_the_portrait_and_at_most_three_beliefs(data: V2Data) -> None:
    for i in range(6):
        held(data, f"Acho que o Petrus gosta de planilhas número {i}")
    PortraitBook(data).save("user", "Ele é metódico e curioso.", "primeiro", [])
    PortraitBook(data).save("self", "Eu sou direta e curiosa.", "primeiro", [])
    ctx = V2Context(data, FakeEmbedder(), config=quiet(), clock=lambda: NOW)

    sections = dict(await ctx.preview("o Petrus gosta de planilhas"))

    assert "Ele é metódico e curioso." in sections["retratos"]
    assert "Eu sou direta e curiosa." in sections["retratos"]
    assert sections["opinioes"].count("\n- ") <= 3


async def test_the_prompt_ranks_by_relevance_intensity_and_certainty(data: V2Data) -> None:
    sure = held(data, "Acho que o Petrus gosta de planilhas de custos")
    weak = held(data, "Acho que o Petrus gosta de planilhas de custos mensais")
    data.beliefs.update(weak, alpha=1.2, beta=1.0)
    ctx = V2Context(data, FakeEmbedder(), config=quiet(), relevance=0.1, clock=lambda: NOW)
    first = (ctx._relevant("planilhas de custos"))[0]
    assert first.id == sure


async def test_showing_a_belief_in_the_chat_activates_it_but_a_preview_does_not(
    data: V2Data,
) -> None:
    belief_id = held(data, "Acho que o Petrus gosta de planilhas")
    ctx = V2Context(data, FakeEmbedder(), config=quiet(), relevance=0.1, clock=lambda: NOW)
    await ctx.preview("planilhas")
    assert data.beliefs.get(belief_id).activation == 0.0  # type: ignore[union-attr]
    await ctx.context_for("planilhas")
    assert data.beliefs.get(belief_id).activation > 0.0  # type: ignore[union-attr]


async def test_without_portraits_there_is_no_block(data: V2Data) -> None:
    ctx = V2Context(data, FakeEmbedder(), config=quiet(), clock=lambda: NOW)
    assert "retratos" not in dict(await ctx.preview("oi"))
