"""A simulated week of Memória V4: no category explosion, ladder only with evidence, a portrait that
changes with a reason (ADR-039, acceptance). Scripted model and embedder: it proves the rules, not
the behavior with the real ones."""

from __future__ import annotations

from datetime import timedelta

from brain.config import V2CategorySettings
from brain.memory.v2.categories import CategoryBook
from brain.memory.v2.ladder import SelfLadderPhase
from brain.memory.v2.portrait import PortraitBook, PortraitPhase
from brain.memory.v2.store import InMemoryDocStore, V2Data
from tests.test_extraction import FakeEmbedder
from tests.test_v2_ladder import NOW, ctx_for, level
from tests.test_v2_portrait import Writer, held, phase_ctx
from tests.test_v2_reflect import Reflector

DEF = "Uma definição de uma linha"
CAPS = {"user": 12, "self": 8, "world": 15}


def test_a_week_of_new_categories_never_explodes_the_layers() -> None:
    data = V2Data.over(InMemoryDocStore())
    now = [NOW]
    book = CategoryBook(data, FakeEmbedder(), V2CategorySettings(), lambda: now[0])
    for day in range(7):
        now[0] = NOW + timedelta(days=day)
        book.start_night()
        created = dict.fromkeys(CAPS, 0)
        for layer in CAPS:
            for i in range(5):  # the model keeps inventing names
                text = f"assunto{day}{layer}{i} termo{day}{i} palavra{day * 7 + i}"
                result = book.assign(layer, text, f"tema {day} {i} {layer}", DEF)
                created[layer] += result.created
        assert all(n <= 1 for n in created.values())  # at most one new per night per layer
    assert all(book.count(layer) <= cap for layer, cap in CAPS.items())
    assert all(book.count(layer) <= 7 for layer in CAPS)  # 7 nights, 1 per night


async def test_the_ladder_only_climbs_with_the_evidence_it_asks_for() -> None:
    data = V2Data.over(InMemoryDocStore())
    # level 2 on a single day, and level 3 without two held level-2 beliefs, are both refused
    llm = Reflector({"proposals": [level(2), level(3, statement="Sou confiável para ele.")]})
    await SelfLadderPhase().run(ctx_for(llm, data=data))
    assert data.beliefs.list({"about": "self"}) == []


async def test_the_portrait_changes_only_with_a_reason() -> None:
    data = V2Data.over(InMemoryDocStore())
    writer = Writer({"retrato": "Ele é metódico.", "mudou": "primeiro retrato"})
    for text in ("gosta de café", "corre de manhã", "lê à noite"):
        held(data, f"O Petrus {text}")
    day = [NOW]
    await PortraitPhase("user").run(phase_ctx(data, writer, clock=lambda: day[0]))
    for n in range(1, 4):  # quiet days: nothing changed, so no new version
        day[0] = NOW + timedelta(days=n)
        await PortraitPhase("user").run(phase_ctx(data, writer, clock=lambda: day[0]))
    assert [p.version for p in PortraitBook(data).history("user")] == [1]
    held(data, "O Petrus toca violão")
    held(data, "O Petrus cozinha aos domingos")
    writer.reply = {"retrato": "Ele é criativo.", "mudou": "agora toca e cozinha"}
    await PortraitPhase("user").run(phase_ctx(data, writer, clock=lambda: day[0]))
    history = PortraitBook(data).history("user")
    assert [p.version for p in history] == [1, 2] and history[1].changed
