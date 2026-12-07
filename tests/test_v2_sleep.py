"""O sonho V2: crenças do mundo, crenças sobre si, REM e poda (T-178, ADR-030)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from brain.config import MemoryV2Settings
from brain.memory.extraction import MemoryExtractor
from brain.memory.longterm import LongTermMemory
from brain.memory.mongo import MongoVectorStore
from brain.memory.v2.affect import AffectBook
from brain.memory.v2.ladder import SelfLadderPhase
from brain.memory.v2.models import Trait, TranscriptTurn, Watermark
from brain.memory.v2.night import (
    CHANGE_PHASES,
    Budget,
    NightRunner,
    PhaseContext,
    default_phases,
)
from brain.memory.v2.sleep import (
    EmotionRestPhase,
    PrunePhase,
)
from brain.memory.v2.store import InMemoryDocStore, V2Data
from brain.memory.vector import Memory
from tests.test_extraction import MODEL, FakeEmbedder
from tests.test_v2_reflect import Reflector
from tests.test_vector_store import FakeConnection

NOW = datetime(2026, 11, 2, 3, 0, tzinfo=UTC)
CLAIM = "A psicodelia surgiu nos anos 60."


def ctx_over(data: V2Data, memory: Any = None, **kw: Any) -> PhaseContext:
    return PhaseContext(
        data=data,
        config=MemoryV2Settings(enabled=True),
        material=[],
        budget=Budget(10**9, 10**6),
        embedder=FakeEmbedder(),
        memory=memory,
        clock=lambda: kw.pop("now", NOW),
    )


# --- the order of the night ----------------------------------------------------------------------


def test_the_night_goes_nrem_then_rem_then_prune() -> None:
    names = [p.name for p in default_phases()]
    assert names == [
        "observe", "reflect", "portrait", "affect", "persona", "self", "portrait_self",
        "world", "refine", "rem", "prune",
    ]  # fmt: skip
    assert set(CHANGE_PHASES) <= set(names)


# --- REM and the pruning -------------------------------------------------------------------------


def memory_with(feelings: list[dict[str, Any]]) -> tuple[LongTermMemory, Memory]:
    store = MongoVectorStore(FakeConnection(), embedding_model=MODEL)
    extractor = MemoryExtractor(None, FakeEmbedder(), store, None)  # type: ignore[arg-type]
    memory = LongTermMemory(store, FakeEmbedder(), extractor, None)  # type: ignore[arg-type]
    item = Memory(
        text="Petrus perdeu a avó.",
        type="fact",
        embedding=FakeEmbedder().embed("avó"),
        embedding_model=MODEL,
        status_reflexao="refinada",
        sentimento=feelings,
    )
    store.add(item)
    return memory, item


async def test_the_charge_of_a_memory_cools_but_the_fact_and_the_floor_stay() -> None:
    memory, item = memory_with(
        [
            {"kind": "tristeza", "valence": -0.8, "intensity": 0.8},
            {"kind": "carinho", "valence": 0.5, "intensity": 0.16},
        ]
    )
    data = V2Data.over(InMemoryDocStore())
    store = memory.extractor.store
    for _ in range(3):
        result = await EmotionRestPhase().run(ctx_over(data, memory))
    kept = store.get(item.id)
    assert kept is not None and kept.text == "Petrus perdeu a avó."  # the fact never changes
    sad, soft = kept.sentimento
    assert sad["intensity"] == pytest.approx(0.8 * 0.9**3, abs=1e-3) and sad["valence"] == -0.8
    assert soft["intensity"] == pytest.approx(0.15)  # never below the floor
    assert "lembrança(s)" in result.summary


async def test_a_dry_run_cools_nothing() -> None:
    memory, item = memory_with([{"kind": "tristeza", "valence": -0.8, "intensity": 0.8}])
    ctx = ctx_over(V2Data.over(InMemoryDocStore()), memory)
    ctx.dry_run = True
    result = await EmotionRestPhase().run(ctx)
    assert result.changed == 1
    assert memory.extractor.store.get(item.id).sentimento[0]["intensity"] == 0.8  # type: ignore[union-attr]


async def test_without_refined_memory_the_rem_is_skipped() -> None:
    result = await EmotionRestPhase().run(ctx_over(V2Data.over(InMemoryDocStore())))
    assert result.status == "skipped"


async def test_the_pruning_takes_faded_feelings() -> None:
    data = V2Data.over(InMemoryDocStore())
    book = AffectBook(data, clock=lambda: NOW)
    book.record("tédio", -0.2, 0.05, ["turn:s:1"], occurred_at=NOW - timedelta(days=30))
    result = await PrunePhase().run(ctx_over(data))
    assert data.affects.count() == 0
    assert "1 sentimento(s) esgotado(s)" in result.summary


# --- the diary -----------------------------------------------------------------------------------


async def test_the_diary_tells_how_she_changed() -> None:
    data = V2Data.over(InMemoryDocStore())
    llm = Reflector(
        {
            "proposals": [
                {
                    "level": 1,
                    "statement": "Percebo que eu discordo do Petrus com cuidado.",
                    "category": "discordância",
                    "category_definition": "Como ela discorda",
                    "evidence": ["S1:t1"],
                }
            ]
        }
    )
    turns = [TranscriptTurn("s", 1, "me culpei", "Discordei com calma.", at=NOW)]
    data.watermarks.save(Watermark("s", turns_total=2, turns_read=1, last_turn_at=NOW))
    for t in turns:
        data.transcripts.save(t)
    runner = NightRunner(
        data,
        config=MemoryV2Settings(enabled=True),
        phases=[SelfLadderPhase()],
        cheap=llm,
        reflect=llm,
        embedder=FakeEmbedder(),
        clock=lambda: NOW,
    )
    report = await runner.run()
    assert report.journal is not None
    assert "Como mudei:" in report.journal and "acharia (sobre mim, nível 1)" in report.journal


def test_trait_values_exist_for_the_self_phase() -> None:
    assert Trait(0.5, 0.5, 0, 1).value == 0.5
