"""A Evolução V4: categorias, retratos, escada e a semana, no dashboard e no CLI (ADR-039)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from brain.clients.cli import app
from brain.dashboard.routes import build_api
from brain.dashboard.sources import Sources
from brain.memory.v2 import confidence as conf
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.categories import CategoryBook
from brain.memory.v2.evolution import categories_overview, ladder, week
from brain.memory.v2.models import Evidence, JournalEntry
from brain.memory.v2.portrait import PortraitBook
from brain.memory.v2.store import InMemoryDocStore, V2Data
from tests.test_extraction import FakeEmbedder

NOW = datetime.now(UTC)
ASSETS = Path(__file__).resolve().parent.parent / "brain" / "dashboard" / "static" / "assets"


class World:
    def __init__(self) -> None:
        self.data = V2Data.over(InMemoryDocStore())
        self.api = build_api(Sources(data=self.data, transcripts=True))
        self.book = BeliefBook(self.data, FakeEmbedder(), clock=lambda: NOW)
        self.cats = CategoryBook(self.data, FakeEmbedder(), clock=lambda: NOW)

    async def get(self, path: str, **params: Any) -> tuple[int, Any]:
        status, body = await self.api.handle(path, {k: [str(v)] for k, v in params.items()})
        json.dumps(body)
        return status, body

    def belief(self, text: str, layer: str = "user", category: str = "gostos", **attrs: Any) -> str:
        self.cats.assign(layer, text, category, "Uma definição")
        belief, _ = self.book.create(
            text,
            category,
            Evidence("observation", "s1", 1, at=NOW - timedelta(days=1)),
            about=layer,
            merge=False,
            attributes={"category": category, **attrs},
        )
        self.cats.place(belief)
        self.data.beliefs.update(belief.id, status="active")
        return belief.id


@pytest.fixture
def world() -> World:
    return World()


# --- categories ---------------------------------------------------------------------------------


async def test_categories_come_by_layer_with_count_valence_and_intensity(world: World) -> None:
    world.belief("Acho que o Petrus gosta de café", valence=1.0)
    world.belief("Acho que o Petrus gosta de chá", valence=-1.0)
    world.belief("Percebo que eu discordo com cuidado", "self", "discordância", depth=1)
    status, body = await world.get("/evolution/categories")
    assert status == 200 and set(body) == {"user", "self", "world"}
    (row,) = body["user"]["categories"]
    assert row["name"] == "gostos" and row["beliefs"] == 2 and row["valence"] == 0.0
    assert body["user"]["cap"] == 12 and body["user"]["count"] == 1
    assert body["world"]["categories"] == [] and body["self"]["count"] == 1


# --- portraits ----------------------------------------------------------------------------------


async def test_portraits_are_listed_newest_first_with_what_changed(world: World) -> None:
    pb = PortraitBook(world.data, clock=lambda: NOW)
    pb.save("user", "Ele é metódico.", "primeiro", ["a"])
    pb.save("user", "Ele é metódico e curioso.", "ficou curioso", ["a", "b"])
    status, body = await world.get("/evolution/portraits", layer="user")
    assert status == 200 and [p["version"] for p in body["items"]] == [2, 1]
    assert body["items"][0]["changed"] == "ficou curioso" and body["items"][0]["beliefs"] == 2
    assert (await world.get("/evolution/portraits", layer="self"))[1]["items"] == []
    assert (await world.get("/evolution/portraits", layer="world"))[0] == 400


# --- the ladder ---------------------------------------------------------------------------------


async def test_the_ladder_shows_levels_their_evidence_and_the_tensions(world: World) -> None:
    low = world.belief("Percebo que eu discordo dele", "self", "discordância", depth=1)
    high = world.belief("Percebo que eu protejo o Petrus", "self", "cuidado", depth=3)
    world.book.add_evidence(high, Evidence("self_observation", ref=f"belief:{low}", at=NOW))
    world.book.add_self_observation(high, "affect:abc")
    stored = world.data.beliefs.get(high)
    stored.tensions = [low]  # type: ignore[union-attr]
    world.data.beliefs.save(stored)  # type: ignore[arg-type]

    _, body = await world.get("/evolution/ladder")

    assert body["total"] == 2 and len(body["levels"]["1"]) == 1 and len(body["levels"]["3"]) == 1
    (top,) = body["levels"]["3"]
    assert [s["id"] for s in top["supports"]] == [low] and top["corroboration"] == ["affect:abc"]
    assert [t["id"] for t in top["tensions"]] == [low] and top["turns"][0]["turn"] == 1
    assert body["levels"]["2"] == []


# --- the week -----------------------------------------------------------------------------------


async def test_the_week_counts_new_reinforced_weakened_superseded_and_merged(world: World) -> None:
    old = world.belief("Acho que o Petrus acorda cedo")
    stored = world.data.beliefs.get(old)
    stored.created_at = NOW - timedelta(days=30)  # type: ignore[union-attr]
    stored.evidence_for[0].at = NOW - timedelta(days=30)  # type: ignore[union-attr]
    world.data.beliefs.save(stored)  # type: ignore[arg-type]
    world.book.add_evidence(old, Evidence("observation", "s9", 3, at=NOW))  # reinforced
    world.belief("Acho que o Petrus toca violão")  # new
    stale = world.belief("Acho que o Petrus mora longe")
    fresh = world.belief("Acho que o Petrus mudou de cidade")
    world.book.supersede(stale, fresh, "a nova se firmou")
    world.data.journal.save(
        JournalEntry(
            "note", "fundidas", day=NOW.date().isoformat(),
            data={"categories_merged": ["lazer → gostos"]}, at=NOW,
        )
    )  # fmt: skip

    _, body = await world.get("/evolution/week")

    assert (
        body["counts"]["superseded"] == 1 and body["superseded"][0]["reason"] == "a nova se firmou"
    )
    assert body["counts"]["reinforced"] == 1 and body["reinforced"][0]["id"] == old
    assert body["counts"]["new"] == 2 and body["merged"] == ["lazer → gostos"]
    assert week(world.data, NOW, days=1)["counts"]["new"] == 2


# --- the certainty bar and its words ------------------------------------------------------------


async def test_the_bar_and_the_words_of_certainty_come_from_the_same_number(world: World) -> None:
    sure = world.belief("Acho que o Petrus gosta de planilhas")
    for i in range(6):  # six more days of evidence: from "acho que" to "tenho bastante certeza"
        world.book.add_evidence(
            sure, Evidence("observation", f"s{i}", i, at=NOW - timedelta(days=i + 2))
        )
    weak = world.belief("Acho que o Petrus gosta de jazz")
    world.data.beliefs.update(weak, alpha=1.2, beta=2.0)

    _, body = await world.get("/beliefs")

    rows = {r["id"]: r for r in body["items"]}
    for row in rows.values():
        assert row["certainty"]["fraction"] == row["confidence"]
        assert row["certainty"]["label"] == row["words"]
    assert rows[sure]["words"] == conf.WORD_CERTEZA
    assert rows[sure]["certainty"]["fraction"] >= conf.CERTEZA_FROM  # a full bar for that label
    assert rows[weak]["words"] == conf.WORD_TALVEZ and rows[weak]["certainty"]["fraction"] < 0.45


async def test_every_belief_row_carries_the_v4_attributes(world: World) -> None:
    world.belief("Acho que o Petrus gosta de café", valence=0.5)
    _, body = await world.get("/beliefs")
    (row,) = body["items"]
    assert row["category"] == "gostos" and row["valence"] == 0.5 and "intensity" in row


def test_the_bar_is_a_block_so_it_never_collapses_inside_a_list_item() -> None:
    css = (ASSETS / "app.css").read_text()
    assert ".bar { display: block;" in css and ".certainty {" in css
    page = (ASSETS / "pages" / "evolution.js").read_text()
    for needle in (
        "/evolution/categories",
        "/evolution/portraits",
        "/evolution/ladder",
        "/evolution/week",
    ):
        assert needle in page


def test_the_overview_function_works_without_a_book() -> None:
    assert categories_overview(V2Data.over(InMemoryDocStore()))["user"]["count"] == 0
    assert ladder(V2Data.over(InMemoryDocStore()))["total"] == 0


# --- the CLI ------------------------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, world: World) -> World:
    monkeypatch.setattr("brain.clients.memory_v2_cli.require_v2", lambda: None)
    monkeypatch.setattr("brain.clients.memory_v2_cli.open_v2_data", lambda: world.data)
    from brain.clients.cli import console

    monkeypatch.setattr(console, "width", 300, raising=False)
    return world


def run(*args: str) -> Any:
    return CliRunner().invoke(app, ["memory", *args])


def test_memory_categories_lists_each_layer(cli: World) -> None:
    cli.belief("Acho que o Petrus gosta de café", valence=1.0)
    result = run("categories")
    assert result.exit_code == 0, result.output
    assert "gostos" in result.output and "user" in result.output and "provisória" in result.output
    only = run("categories", "--camada", "world")
    assert "Ainda não há categorias" in only.output
    assert run("categories", "--camada", "mars").exit_code == 1


def test_memory_portrait_shows_the_current_one_and_the_history(cli: World) -> None:
    pb = PortraitBook(cli.data, clock=lambda: NOW)
    assert "Ainda não escrevi" in run("portrait").output
    pb.save("user", "Ele é metódico.", "primeiro", [])
    pb.save("user", "Ele é metódico e curioso.", "ficou curioso", [])
    current = run("portrait")
    assert "Versão 2" in current.output and "curioso" in current.output
    assert "Versão 1" not in current.output
    history = run("portrait", "user", "--historico")
    assert "Versão 1" in history.output and "ficou curioso" in history.output
    assert run("portrait", "mars").exit_code == 1


def test_the_commands_say_so_when_the_v2_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from brain.memory.errors import MemoryUnavailableError

    def off() -> None:
        raise MemoryUnavailableError("A memória V2 está desligada.")

    monkeypatch.setattr("brain.clients.memory_v2_cli.require_v2", off)
    assert run("categories").exit_code == 1 and run("portrait").exit_code == 1
