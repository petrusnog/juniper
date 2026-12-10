"""O diário exato do sonho (T-246): o que cada fase gravou, em ids e códigos, nunca em texto."""

from __future__ import annotations

import json
from typing import Any

import pytest

from brain.memory.v2 import changelog
from brain.memory.v2.changelog import RecordingDocStore
from brain.memory.v2.guards import Rejection
from brain.memory.v2.models import (
    AFFECTS,
    BELIEF_HISTORY,
    BELIEFS,
    DREAM_RUNS,
    JOURNAL,
    PERSONA_STATE,
    DreamRun,
)
from brain.memory.v2.night import PhaseResult
from brain.memory.v2.store import InMemoryDocStore
from tests.test_acceptance_memory_v2 import World  # noqa: F401  (the whole night, real phases)


def store() -> tuple[RecordingDocStore, InMemoryDocStore]:
    inner = InMemoryDocStore()
    recorder = RecordingDocStore(inner)
    recorder.phase = "p"
    return recorder, inner


def entries(recorder: RecordingDocStore, phase: str = "p") -> list[dict[str, Any]]:
    return recorder.take(phase)


# --- the recorder -------------------------------------------------------------------------------


def test_a_write_is_created_the_first_time_and_updated_after() -> None:
    recorder, inner = store()
    recorder.put(AFFECTS, {"_id": "aff_1", "kind": "alegria"})
    inner.put(AFFECTS, {"_id": "aff_old", "kind": "raiva"})
    recorder.put(AFFECTS, {"_id": "aff_old", "kind": "raiva", "intensity": 0.2})
    assert entries(recorder) == [
        {"kind": "affect", "id": "aff_1", "op": "created", "hint": "alegria"},
        {"kind": "affect", "id": "aff_old", "op": "updated", "hint": "raiva"},
    ]


def test_one_entry_per_document_and_the_net_effect_wins() -> None:
    recorder, _ = store()
    recorder.put(AFFECTS, {"_id": "a", "kind": "x"})
    recorder.update(AFFECTS, "a", {"intensity": 0.5})  # created then updated: still created
    recorder.put(AFFECTS, {"_id": "b", "kind": "y"})
    recorder.delete(AFFECTS, "b")  # born and gone in the same phase: nothing to say
    result = entries(recorder)
    assert [(e["id"], e["op"]) for e in result] == [("a", "created")]


def test_deleted_and_written_again_is_an_update() -> None:
    recorder, inner = store()
    inner.put(AFFECTS, {"_id": "a", "kind": "x"})
    recorder.delete(AFFECTS, "a")
    recorder.put(AFFECTS, {"_id": "a", "kind": "x"})
    assert [(e["id"], e["op"]) for e in entries(recorder)] == [("a", "updated")]


def test_a_deleted_document_leaves_only_its_id_and_hint() -> None:
    recorder, inner = store()
    inner.put(AFFECTS, {"_id": "aff_9", "kind": "tristeza", "about": "texto-sensivel-do-petrus"})
    assert recorder.delete(AFFECTS, "aff_9") is True
    (entry,) = entries(recorder)
    assert entry == {"kind": "affect", "id": "aff_9", "op": "deleted", "hint": "tristeza"}
    assert "texto-sensivel" not in json.dumps(entry)
    assert recorder.delete(AFFECTS, "aff_9") is False  # nothing left: nothing recorded
    assert entries(recorder) == []


def test_delete_many_notes_each_document() -> None:
    recorder, inner = store()
    for n in range(3):
        inner.put(AFFECTS, {"_id": f"a{n}", "kind": "k", "intensity": n})
    assert recorder.delete_many(AFFECTS, {"intensity": {"$lt": 2}}) == 2
    assert sorted(e["id"] for e in entries(recorder)) == ["a0", "a1"]


def test_a_belief_only_updated_is_not_listed_but_its_creation_and_curve_are() -> None:
    recorder, inner = store()
    inner.put(BELIEFS, {"_id": "bel_old", "statement": "segredo-da-crenca"})
    recorder.put(BELIEFS, {"_id": "bel_old", "statement": "segredo-da-crenca", "alpha": 2})
    recorder.put(BELIEFS, {"_id": "bel_new", "statement": "outro-segredo"})
    recorder.put(BELIEF_HISTORY, {"_id": "bpt_1", "belief_id": "bel_old", "cause": "decay"})
    result = entries(recorder)
    assert [(e["kind"], e["id"], e["op"]) for e in result] == [
        ("belief", "bel_new", "created"),
        ("belief_point", "bpt_1", "created"),
    ]
    assert "segredo" not in json.dumps(result)  # ids and codes, never the text


def test_bookkeeping_collections_are_not_part_of_what_the_dream_changed() -> None:
    recorder, _ = store()
    recorder.put(DREAM_RUNS, {"_id": "run_1"})
    recorder.put(JOURNAL, {"_id": "jrn_1", "text": "diário"})
    recorder.put("dream_watermarks", {"_id": "s"})
    recorder.put("transcript_turns", {"_id": "t"})
    recorder.put("persona_history", {"_id": "v1"})
    assert entries(recorder) == []


def test_a_failed_versioned_write_is_not_recorded_and_the_personality_keeps_its_version() -> None:
    recorder, inner = store()
    doc = {"_id": "current", "version": 2}
    assert recorder.put_if_version(PERSONA_STATE, doc, None) is True
    assert recorder.put_if_version(PERSONA_STATE, {"_id": "current", "version": 3}, 1) is False
    (entry,) = entries(recorder)
    assert entry == {"kind": "persona", "id": "current", "op": "created", "hint": "2"}
    assert inner.get(PERSONA_STATE, "current")["version"] == 2  # type: ignore[index]


def test_phases_are_kept_apart_and_taking_forgets() -> None:
    recorder, _ = store()
    recorder.put(AFFECTS, {"_id": "a", "kind": "k"})
    recorder.phase = "other"
    recorder.put(AFFECTS, {"_id": "b", "kind": "k"})
    assert [e["id"] for e in recorder.take("p")] == ["a"]
    assert recorder.take("p") == []
    assert [e["id"] for e in recorder.take("other")] == ["b"]


def test_reads_and_unknown_attributes_pass_through() -> None:
    recorder, inner = store()
    inner.put(AFFECTS, {"_id": "a", "kind": "k"})
    assert recorder.get(AFFECTS, "a") == {"_id": "a", "kind": "k"}
    assert recorder.count(AFFECTS) == 1 and len(recorder.find(AFFECTS)) == 1
    assert recorder._inner is inner


# --- what a phase result carries ----------------------------------------------------------------


def test_the_result_is_capped_but_the_total_stays_true(monkeypatch: pytest.MonkeyPatch) -> None:
    import brain.memory.v2.night as night

    monkeypatch.setattr(night, "MAX_CHANGES", 3)
    monkeypatch.setattr(night, "MAX_REFUSED", 1)
    result = PhaseResult("rem")
    for n in range(10):
        result.record("memory", f"mem_{n}", "cooled")
    result.rejected = [Rejection("a", "um"), Rejection("b", "dois")]
    doc = result.to_doc()
    assert len(doc["changes"]) == 3 and doc["changes_total"] == 10
    assert doc["refused"] == [{"why": "a", "reason": "um"}] and doc["refused_total"] == 2


def test_an_old_run_without_the_journal_still_loads() -> None:
    old = {
        "_id": "run_20261001000000aaaaaa",
        "started_at": "2026-10-01T03:00:00+00:00",
        "status": "done",
        "phases": [{"name": "observe", "status": "done", "summary": "", "changed": 0}],
    }
    run = DreamRun.from_doc(old)
    assert run.phases[0].get("changes") is None  # nothing to read, nothing broken


# --- the whole night, with the real phases ------------------------------------------------------


async def night_phases(dry_run: bool = False) -> tuple[World, dict[str, dict[str, Any]]]:
    world = World()
    report = await world.runner().run(dry_run=dry_run)
    assert report.run is not None
    return world, {p["name"]: p for p in report.run.phases}


async def test_the_real_night_records_what_each_phase_wrote() -> None:
    world, phases = await night_phases()

    def kinds(name: str) -> set[tuple[str, str]]:
        return {(c["kind"], c["op"]) for c in phases[name]["changes"]}

    assert kinds("observe") == {("fact", "created")}
    assert ("belief", "created") in kinds("reflect") and ("belief_point", "created") in kinds(
        "reflect"
    )
    assert ("affect", "created") in kinds("affect")
    assert ("persona", "created") in kinds("persona")
    assert kinds("refine") == {("memory", "refined")}

    # the ids are real: each one can be read back
    (belief,) = world.data.beliefs.list()
    created = [c for c in phases["reflect"]["changes"] if c["kind"] == "belief"]
    assert [c["id"] for c in created] == [belief.id]
    fact = phases["observe"]["changes"][0]["id"]
    assert world.store.get(fact) is not None
    refined = phases["refine"]["changes"][0]
    assert world.store.get(refined["id"]).refinada_de == refined["ref"]  # type: ignore[union-attr]
    (affect,) = [c for c in phases["affect"]["changes"] if c["kind"] == "affect"]
    assert world.data.affects.get(affect["id"]) is not None and affect["hint"] == "tristeza"
    # and the journal says nothing of what was said
    text = json.dumps(phases)
    assert "se cobra" not in text and belief.statement not in text


async def test_the_journal_is_saved_with_the_run() -> None:
    world, phases = await night_phases()
    (saved,) = world.data.runs.list()
    reflect = next(p for p in saved.phases if p["name"] == "reflect")
    assert reflect["changes"] == phases["reflect"]["changes"]
    assert reflect["changes_total"] == len(reflect["changes"])


async def test_a_dry_run_has_the_journal_of_what_it_would_write_and_writes_nothing() -> None:
    world, phases = await night_phases(dry_run=True)
    assert world.data.beliefs.count() == 0 and world.data.affects.count() == 0
    assert world.data.runs.count() == 0 and world.store.count() == 0
    created = [c for c in phases["reflect"]["changes"] if c["kind"] == "belief"]
    assert len(created) == 1 and world.data.beliefs.get(created[0]["id"]) is None  # only planned
    assert any(c["kind"] == "affect" for c in phases["affect"]["changes"])


async def test_the_phase_totals_agree_with_the_counts_it_reports() -> None:
    _, phases = await night_phases()
    for phase in phases.values():
        assert phase["changes_total"] == len(phase["changes"]) <= changelog.MAX_CHANGES
        assert isinstance(phase["refused"], list)
