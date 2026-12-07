"""The V4 migration: categories from topics, retired templates, study removal (ADR-039, sec. 10)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from brain.clients.cli import app
from brain.memory.v2 import migrate
from brain.memory.v2.models import Belief, Evidence, Interest, StudyNote
from brain.memory.v2.store import InMemoryDocStore, V2Data

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def ev(kind: str = "observation", ref: str | None = None) -> Evidence:
    return Evidence(kind=kind, at=NOW, session_id="s1", turn=1, ref=ref)


def belief(
    statement: str, topic: str, about: str = "user", vector: list[float] | None = None, **kw: Any
) -> Belief:
    return Belief(
        statement=statement,
        about=about,
        topic=topic,
        status=kw.pop("status", "active"),
        evidence_for=kw.pop("evidence_for", [ev()]),
        embedding=vector or [],
        embedding_model="m" if vector else "",
        **kw,
    )


@pytest.fixture
def data() -> V2Data:
    return V2Data.over(InMemoryDocStore())


def fill(data: V2Data) -> dict[str, Belief]:
    items = {
        "c1": belief("Gosta de café", "comida", vector=[1.0, 0.0]),
        "c2": belief("Gosta de pão", "comida", vector=[0.9, 0.1]),
        "c3": belief("Gosta de bolo", "comida", vector=[0.95, 0.05]),
        "odd": belief("Gosta de chá", "bebidas", vector=[0.8, 0.2]),
        "dec": belief("Vai usar Mongo", "banco", about="decision"),
        "tpl": belief(
            "Gosto de jazz.", "musica", about="self", evidence_for=[ev("self_observation", "r1")]
        ),
        "real": belief("Sou direta", "jeito", about="self", evidence_for=[ev("observation")]),
        "w": belief("Python 3.14 saiu", "python", about="world"),
        "done": belief("Já tem", "x", category="gostos"),
    }
    for item in items.values():
        data.beliefs.save(item)
    return items


def test_plan_groups_topics_and_writes_nothing(data: V2Data) -> None:
    items = fill(data)
    before = [b.to_doc() for b in data.beliefs.list()]
    plan = migrate.plan(data)
    assert [b.to_doc() for b in data.beliefs.list()] == before
    assert data.categories.count() == 0
    user = {c.name: c for c in plan.categories if c.layer == "user"}
    assert set(user["comida"].members) >= {items["c1"].id, items["odd"].id}  # nearest seed
    assert user["decisões"].members == [items["dec"].id]
    assert plan.already == 1
    assert [i for i, _ in plan.retired] == [items["tpl"].id]  # the real self belief stays
    assert plan.text()


def test_apply_is_idempotent_and_retires_not_deletes(data: V2Data) -> None:
    items = fill(data)
    first = migrate.apply(data, migrate.plan(data), NOW)
    assert first["categories"] >= 2 and first["retired"] == 1
    assert data.beliefs.get(items["c1"].id).category == "comida"
    assert data.beliefs.get(items["tpl"].id).status == "retired"
    assert data.beliefs.get(items["real"].id).status == "active"
    again = migrate.apply(data, migrate.plan(data), NOW)
    assert again == {"categories": 0, "beliefs": 0, "retired": 0, "volatility": 0}


def test_world_belief_inherits_the_volatility_of_its_note(data: V2Data) -> None:
    item = belief("Python 3.14 saiu", "python", about="world")
    data.beliefs.save(item)
    data.notes.save(
        StudyNote(
            interest_id="i",
            text="Python 3.14 saiu",
            source="web",
            url="https://a.dev",
            volatility="atual",
        )
    )
    plan = migrate.plan(data)
    assert plan.volatility == {item.id: "atual"}
    migrate.apply(data, plan, NOW)
    assert data.beliefs.get(item.id).volatility == "atual"


def test_drop_study_refuses_when_the_export_is_short(data: V2Data, tmp_path: Path) -> None:
    data.interests.save(Interest(topic="x"))
    data.notes.save(StudyNote(interest_id="i", text="n"))
    export = tmp_path / "e.json"
    export.write_text(json.dumps({"interests": [], "study_notes": []}))
    with pytest.raises(migrate.MigrationError):
        migrate.drop_study(data, export)
    assert data.interests.count() == 1 and data.notes.count() == 1
    export.write_text("not json")
    with pytest.raises(migrate.MigrationError):
        migrate.drop_study(data, export)
    assert data.interests.count() == 1


def test_drop_study_exports_first_then_deletes(data: V2Data, tmp_path: Path) -> None:
    data.interests.save(Interest(topic="x"))
    data.notes.save(StudyNote(interest_id="i", text="n"))
    export = tmp_path / "e.json"
    assert migrate.drop_study(data, export) == {"interests": 1, "notes": 1}
    saved = json.loads(export.read_text())
    assert len(saved["interests"]) == 1 and len(saved["study_notes"]) == 1
    assert data.interests.count() == 0


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, data: V2Data) -> V2Data:
    monkeypatch.setattr("brain.clients.memory_v2_cli.require_v2", lambda: None)
    monkeypatch.setattr("brain.clients.memory_v2_cli.open_v2_data", lambda: data)
    from brain.clients.cli import console

    monkeypatch.setattr(console, "width", 300, raising=False)
    return data


def run(*args: str) -> Any:
    return CliRunner().invoke(app, ["memory", "v4-migrate", *args])


def test_cli_dry_run_writes_nothing(cli: V2Data) -> None:
    fill(cli)
    result = run()
    assert result.exit_code == 0, result.output
    assert "só o plano" in result.output
    assert cli.categories.count() == 0
    assert all(b.status != "retired" for b in cli.beliefs.list())


def test_cli_drop_study_needs_apply_and_confirmation(cli: V2Data, tmp_path: Path) -> None:
    cli.interests.save(Interest(topic="x"))
    export = str(tmp_path / "e.json")
    assert run("--drop-study", "--export-file", export).exit_code == 1
    assert cli.interests.count() == 1
    declined = CliRunner().invoke(
        app,
        ["memory", "v4-migrate", "--apply", "--drop-study", "--export-file", export],
        input="y\nn\n",
    )
    assert declined.exit_code == 0 and cli.interests.count() == 1
    done = run("--apply", "--drop-study", "--export-file", export, "--yes")
    assert done.exit_code == 0, done.output
    assert cli.interests.count() == 0 and Path(export).exists()
