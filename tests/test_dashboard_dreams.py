"""A página Sonhos (T-245): o que cada sonho mudou, reconstruído pelo horário."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from brain.config import MemoryV2Settings
from brain.dashboard import dreams as ledger
from brain.dashboard.routes import build_api
from brain.dashboard.sources import Sources
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.models import (
    Affect,
    BeliefPoint,
    Concern,
    ConcernChange,
    DreamRun,
    Evidence,
    JournalEntry,
    Portrait,
    Watermark,
)
from brain.memory.v2.persona import PersonaBook
from tests.test_dashboard_api import World
from tests.test_extraction import FakeEmbedder

START = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)  # 03:00 in the agent's zone
END = START + timedelta(minutes=2)
INSIDE = START + timedelta(minutes=1)
BEFORE = START - timedelta(hours=6)
AFTER = END + timedelta(hours=6)


def run_of(world: World, **kw: Any) -> DreamRun:
    run = DreamRun(started_at=START, finished_at=END, status="done", **kw)
    world.data.runs.save(run)
    return run


def belief_at(world: World, moment: datetime, text: str, **kw: Any) -> Any:
    book = BeliefBook(world.data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: moment)
    belief, _ = book.create(
        text, "gostos", Evidence("observation", "s", 1), attributes={"category": "gostos"}, **kw
    )
    return belief


async def account(world: World, run: DreamRun) -> dict[str, Any]:
    status, body = await world.api.handle(f"/dreams/{run.id}", {})
    assert status == 200, body
    return body  # type: ignore[no-any-return]


@pytest.fixture
def world() -> World:
    return World()


# --- what falls inside the dream ----------------------------------------------------------------


async def test_only_what_happened_inside_the_dream_is_listed(world: World) -> None:
    run = run_of(world)
    old = world.memory_item("Petrus gosta de jazz.", created_at=BEFORE)
    fresh = world.memory_item("Petrus mora em Olinda.", created_at=INSIDE)
    later = world.memory_item("Petrus usa Linux.", created_at=AFTER)
    inside_belief = belief_at(world, INSIDE, "Petrus gosta de café")
    belief_at(world, BEFORE, "Petrus gosta de chá")
    belief_at(world, AFTER, "Petrus gosta de mate")

    body = await account(world, run)
    changes = body["changes"]
    assert changes["available"] and changes["source"] == "window"
    assert [f["id"] for f in changes["facts"]["items"]] == [fresh.id]
    assert old.id not in str(changes) and later.id not in str(changes)
    assert [b["id"] for b in changes["beliefs_new"]["items"]] == [inside_belief.id]
    assert changes["beliefs_new"]["items"][0]["layer"] == "user"


async def test_a_refined_memory_shows_the_lembranca_and_the_raw_it_came_from(
    world: World,
) -> None:
    run = run_of(world)
    raw = world.memory_item("Petrus compõe música.", created_at=BEFORE)
    refined = world.memory_item(
        "Petrus compõe música à noite.",
        created_at=INSIDE,
        status_reflexao="refinada",
        contexto="ele contou de passagem",
        sentimento=[{"kind": "admiração", "valence": 0.6, "intensity": 0.5}],
        como_eu_era={"versao": 2, "jeito": "um pouco mais reflexiva"},
        ligacoes={"memorias": [raw.id], "crencas": []},
        relevancia=0.7,
        refinada_de=raw.id,
        refinada_em=INSIDE,
    )
    changes = (await account(world, run))["changes"]
    (row,) = changes["refined"]["items"]
    assert row["id"] == refined.id and row["from"] == {"id": raw.id, "text": raw.text}
    assert row["contexto"] == "ele contou de passagem" and row["relevancia"] == 0.7
    assert row["links"] == {"memorias": 1}
    # the refined memory is not also counted as a "new fact"
    assert changes["facts"]["total"] == 0


async def test_the_daily_decay_is_not_a_change_but_evidence_and_retirement_are(
    world: World,
) -> None:
    run = run_of(world)
    strong = belief_at(world, BEFORE, "Petrus gosta de jazz")
    only_decay = belief_at(world, BEFORE, "Petrus gosta de rock")
    fading = belief_at(world, BEFORE, "Petrus usa Windows")
    replaced = belief_at(world, BEFORE, "Petrus mora em Recife")
    # creating a belief already put the first point (at BEFORE) on its curve
    first = {
        b.id: world.data.belief_history.list({"belief_id": b.id})[0]
        for b in (strong, only_decay, fading, replaced)
    }
    save = world.data.belief_history.save
    save(BeliefPoint(strong.id, 0.8, 5, "active", "observation", at=INSIDE))
    save(BeliefPoint(only_decay.id, 0.58, 3, "active", "decay", at=INSIDE))  # just the clock
    save(BeliefPoint(fading.id, 0.2, 4, "retired", "denial", at=INSIDE))
    doc = world.data.beliefs.get(replaced.id)
    assert doc is not None
    doc.superseded_by = "bel_20261209060100aaaaaa"
    world.data.beliefs.save(doc)
    save(BeliefPoint(replaced.id, 0.3, 4, "retired", "decay", at=INSIDE))

    moved = {r["id"]: r for r in (await account(world, run))["changes"]["beliefs_moved"]["items"]}
    assert only_decay.id not in moved  # the decay alone is not news
    assert moved[strong.id]["direction"] == "reforçada"
    assert moved[strong.id]["from"] == round(first[strong.id].confidence, 3)
    assert moved[strong.id]["to"] == 0.8
    assert moved[strong.id]["causes"] == [{"cause": "observação", "count": 1}]
    assert moved[fading.id]["direction"] == "aposentada"
    assert moved[fading.id]["status_from"] == first[fading.id].status != "retired"
    assert moved[fading.id]["status_to"] == "retired"
    assert moved[fading.id]["causes"] == [{"cause": "você negou", "count": 1}]
    assert moved[replaced.id]["direction"] == "substituída"  # retired because a new one took over


async def test_a_belief_born_tonight_is_new_not_moved(world: World) -> None:
    run = run_of(world)
    born = belief_at(world, INSIDE, "Petrus gosta de café")
    world.data.belief_history.save(BeliefPoint(born.id, 0.7, 2, "active", "observation", at=INSIDE))
    changes = (await account(world, run))["changes"]
    assert [b["id"] for b in changes["beliefs_new"]["items"]] == [born.id]
    assert changes["beliefs_moved"]["total"] == 0


async def test_feelings_portraits_concerns_diary_and_conversations(world: World) -> None:
    run = run_of(world)
    kept = Affect("alegria", 0.7, 0.6, ["fact:x"], origin="sonho", created_at=INSIDE)
    talk = Affect("raiva", -0.6, 0.5, [], origin="conversa", created_at=INSIDE)  # not the dream's
    undone = Affect(
        "mágoa", -0.5, 0.4, [], persistence="grievance", created_at=BEFORE, resolved_at=INSIDE
    )
    for a in (kept, talk, undone):
        world.data.affects.save(a)
    world.data.portraits.save(
        Portrait("user", 2, "Ele é curioso.", changed="mais curioso", at=INSIDE)
    )
    world.data.portraits.save(Portrait("user", 1, "Ele existe.", at=BEFORE))
    world.data.portraits.save(Portrait("self", 3, "Eu me vejo calma.", at=AFTER))
    world.data.concerns.save(
        Concern(
            "bem-estar",
            "Bem-estar",
            0.8,
            0.7,
            history=[
                ConcernChange(INSIDE, 0.05, "ele pareceu cansado", source="night"),
                ConcernChange(INSIDE, 0.2, "ajuste do dono", source="petrus"),
            ],
        )
    )
    world.data.journal.save(JournalEntry("dream", "Li 1 conversa.", at=INSIDE))
    world.data.journal.save(JournalEntry("dream", "Outra noite.", at=BEFORE))
    world.data.watermarks.save(Watermark("sess-1", turns_read=4, turns_total=4, updated_at=INSIDE))
    world.data.watermarks.save(Watermark("sess-2", turns_read=2, turns_total=9, updated_at=BEFORE))

    changes = (await account(world, run))["changes"]
    assert [a["kind"] for a in changes["affects"]["items"]] == ["alegria"]
    assert [a["kind"] for a in changes["resolved"]["items"]] == ["mágoa"]
    assert [(p["layer"], p["version"]) for p in changes["portraits"]["items"]] == [("user", 2)]
    assert [c["reason"] for c in changes["concerns"]["items"]] == ["ele pareceu cansado"]
    assert [j["text"] for j in changes["journal"]["items"]] == ["Li 1 conversa."]
    assert [(c["session_id"], c["turns"]) for c in changes["conversations"]["items"]] == [
        ("sess-1", 4)
    ]


async def test_the_personality_of_the_night_against_the_version_before(world: World) -> None:
    run = run_of(world)
    book = PersonaBook(world.data, MemoryV2Settings().persona, lambda: BEFORE)
    first = book.ensure()
    name = sorted(first.traits)[0]
    second = copy.deepcopy(first)
    second.version = 2
    second.updated_at = INSIDE
    second.traits[name].value = min(1.0, first.traits[name].value + 0.2)
    second.recent = ["ele agradeceu e ela se sentiu útil"]
    second.changed_by = ["evt1", "evt2"]
    assert world.data.persona.save(second, 1, "noite")

    persona = (await account(world, run))["changes"]["persona"]
    assert (persona["from_version"], persona["to_version"]) == (1, 2)
    assert persona["traits"][0]["name"] == name and persona["traits"][0]["delta"] > 0
    assert persona["marked"] == ["ele agradeceu e ela se sentiu útil"] and persona["events"] == 2


# --- special runs -------------------------------------------------------------------------------


async def test_a_rehearsal_has_no_account(world: World) -> None:
    run = DreamRun(started_at=START, finished_at=END, status="done", dry_run=True)
    world.data.runs.save(run)
    body = await account(world, run)
    assert body["changes"]["available"] is False and "Ensaio" in body["changes"]["reason"]
    assert body["summary"] == []


async def test_a_dream_still_running_reads_up_to_now(world: World) -> None:
    run = DreamRun(started_at=datetime.now(UTC) - timedelta(minutes=3), status="running")
    world.data.runs.save(run)
    world.memory_item("Petrus aprendeu a tocar piano.", created_at=datetime.now(UTC))
    changes = (await account(world, run))["changes"]
    assert changes["in_progress"] is True and changes["facts"]["total"] == 1


async def test_without_the_long_term_memory_the_rest_still_works() -> None:
    from brain.memory.v2.store import InMemoryDocStore, V2Data

    data = V2Data.over(InMemoryDocStore())
    api = build_api(Sources(data=data))
    run = DreamRun(started_at=START, finished_at=END, status="done")
    data.runs.save(run)
    belief = BeliefBook(data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: INSIDE)
    belief.create("Petrus gosta de café", "gostos", Evidence("observation", "s", 1))
    status, body = await api.handle(f"/dreams/{run.id}", {})
    assert status == 200 and body["changes"]["memory_layer"] is False
    assert body["changes"]["facts"]["total"] == 0 and body["changes"]["beliefs_new"]["total"] == 1


async def test_an_unknown_dream_is_a_typed_404(world: World) -> None:
    status, body = await world.api.handle("/dreams/run_nada", {})
    assert status == 404 and "sonho" in body["error"]


async def test_long_sections_are_cut_but_the_total_stays_true(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ledger, "MAX_ITEMS", 2)
    run = run_of(world)
    for n in range(5):
        world.memory_item(f"Fato número {n} distinto.", created_at=INSIDE)
    facts = (await account(world, run))["changes"]["facts"]
    assert facts["total"] == 5 and len(facts["items"]) == 2


# --- the list ----------------------------------------------------------------------------------


async def test_the_list_summary_and_the_detail_agree_and_dreams_do_not_mix(world: World) -> None:
    night1 = run_of(world)
    day2 = START + timedelta(days=1)
    night2 = DreamRun(started_at=day2, finished_at=day2 + timedelta(minutes=2), status="done")
    world.data.runs.save(night2)
    world.memory_item("Fato da primeira noite.", created_at=INSIDE)
    world.memory_item("Fato da segunda noite A.", created_at=day2 + timedelta(minutes=1))
    world.memory_item("Fato da segunda noite B.", created_at=day2 + timedelta(minutes=1))

    status, page = await world.api.handle("/dreams", {})
    assert status == 200
    rows = {r["id"]: r for r in page["items"]}
    assert [s["text"] for s in rows[night1.id]["summary"]] == ["+1 fato novo"]
    assert [s["text"] for s in rows[night2.id]["summary"]] == ["+2 fatos novos"]
    for run in (night1, night2):
        detail = await account(world, run)
        assert detail["summary"] == rows[run.id]["summary"]  # one calculation, one answer
    assert rows[night1.id]["phases"] == [] and "tokens_used" in rows[night1.id]  # still there


def test_the_summary_hides_zeros_and_pluralizes() -> None:
    def section(n: int) -> dict[str, Any]:
        return {"total": n, "items": [{"direction": "reforçada"}] * n}

    base = {
        k: section(0)
        for k in (
            "facts",
            "refined",
            "beliefs_new",
            "beliefs_moved",
            "affects",
            "resolved",
            "portraits",
            "concerns",
        )
    }
    changes = {"available": True, **base, "persona": None}
    assert ledger.summary(changes) == []  # nothing changed: nothing to say
    changes["facts"] = section(1)
    changes["refined"] = section(4)
    changes["beliefs_moved"] = section(3)
    changes["portraits"] = {"total": 1, "items": [{"layer": "self", "version": 2}]}
    changes["persona"] = {"to_version": 49, "traits": [1, 2, 3]}
    texts = [s["text"] for s in ledger.summary(changes)]
    assert texts == [
        "+1 fato novo",
        "+4 memórias refinadas",
        "3 crenças reforçadas",
        "retrato dela atualizado (v2)",
        "personalidade na v49 (3 traços mexeram)",
    ]
    assert ledger.summary({"available": False}) == []
