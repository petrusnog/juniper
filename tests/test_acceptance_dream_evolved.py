"""Aceite do sonho evoluído (ADR-018): refinamento e sentimentos em tempo real, de ponta a ponta
sobre o mesmo cenário do marco."""

from __future__ import annotations

import pytest

from brain.memory.v2.live import LiveReactor
from tests.test_acceptance_memory_v2 import FACT, NIGHT, RECENT, World, morning  # noqa: F401
from tests.test_v2_live_affect import PROVOKE, Judge, config


async def test_the_dream_refined_the_raw_fact_into_a_remembered_one(morning: World) -> None:  # noqa: F811
    everything = morning.store.list_memories(None, True)
    raw = next(m for m in everything if m.status_reflexao == "bruta")
    (refined,) = morning.store.list_memories(None, False)

    assert raw.status == "superseded" and raw.superseded_by == refined.id
    assert refined.text == raw.text == FACT  # the fact itself was not rewritten
    assert refined.status_reflexao == "refinada" and refined.refinada_de == raw.id
    assert refined.contexto and refined.relevancia == 0.6
    assert refined.como_eu_era["versao"] == 2  # the personality the dream had just moved
    assert refined.session_id == RECENT and refined.turn == 0  # provenance survives


async def test_a_provocation_in_the_conversation_is_subtle_and_chains(morning: World) -> None:  # noqa: F811
    from brain.core.session import Turn

    live = LiveReactor(morning.data, Judge(PROVOKE), config=morning.config, clock=lambda: NIGHT)
    for i in range(3):
        await live.react("20261023-100000-cccccc", Turn("você falhou de novo", index=i))

    reactions = [a for a in morning.data.affects.list() if a.origin == "conversa"]
    assert len(reactions) == 3 and all(a.intensity <= 0.6 for a in reactions)
    dream = [a for a in morning.data.affects.list() if a.origin == "sonho"]
    assert dream and dream[0].intensity >= 0.6  # the intense one came from the dream
    assert config().affect.live_max_intensity == pytest.approx(0.6)
