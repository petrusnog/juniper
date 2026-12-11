"""A página Crenças (T-244): filtros, resumo por categoria, «superficiais» e remoção em lote."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from brain.config import MemoryV2Settings
from brain.dashboard import beliefs as rules
from brain.eventlog import event_log
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.models import Belief, Evidence
from tests.test_dashboard_api import NOW, World
from tests.test_dashboard_memory_actions import MemEnv
from tests.test_extraction import FakeEmbedder


def book_of(world: World) -> BeliefBook:
    return BeliefBook(world.data, FakeEmbedder(), MemoryV2Settings().beliefs, lambda: NOW)


def make(
    world: World,
    statement: str,
    *,
    about: str = "user",
    category: str = "gostos",
    valence: float = 0.0,
    evidence: int = 1,
) -> Belief:
    """A belief with ``evidence`` distinct references (turns of one conversation)."""
    book = book_of(world)
    attributes: dict[str, Any] = {"valence": valence, "category": category}
    if about == "self":
        attributes["depth"] = 1
    belief, _ = book.create(
        statement, category, Evidence("observation", "s", 1), about=about, attributes=attributes
    )
    for turn in range(2, evidence + 1):
        book.add_evidence(belief.id, Evidence("observation", "s", turn))
    return book.get(belief.id) or belief


@pytest.fixture
def world() -> World:
    return World()


# --- the rule -----------------------------------------------------------------------------------


def test_superficial_means_light_thinly_backed_and_not_confirmed() -> None:
    light = Belief("x", evidence_for=[Evidence("observation", "s", 1)], status="candidate")
    assert rules.is_superficial(light, 0.0)
    assert rules.is_superficial(light, rules.SUPERFICIAL_MAX_INTENSITY)
    assert not rules.is_superficial(light, rules.SUPERFICIAL_MAX_INTENSITY + 0.01)  # it weighs
    light.user_confirmed = "confirmed"
    assert not rules.is_superficial(light, 0.0)  # the owner said it is right
    light.user_confirmed = "denied"
    assert rules.is_superficial(light, 0.0)
    backed = Belief("y", evidence_for=[Evidence("observation", "s", n) for n in range(1, 5)])
    assert not rules.is_superficial(backed, 0.0)  # a lot of evidence
    retired = Belief("z", status="retired")
    assert not rules.is_superficial(retired, 0.0)  # already out of circulation


def test_batch_ids_are_trimmed_deduplicated_and_keep_their_order() -> None:
    assert rules.parse_ids(" a, b ,a,, c ") == ["a", "b", "c"]
    assert rules.parse_ids("") == [] and rules.parse_ids(None) == []


# --- the list -----------------------------------------------------------------------------------


async def get(world: World, path: str, **params: Any) -> tuple[int, Any]:
    return await world.api.handle(path, {k: [str(v)] for k, v in params.items()})


async def test_the_list_filters_by_layer_category_and_superficial(world: World) -> None:
    jazz = make(world, "Petrus gosta de jazz")  # light, one piece of evidence
    code = make(world, "Petrus ama programar", category="trabalho", valence=1.0, evidence=6)
    pick = make(world, "Petrus decidiu largar o café", category="decisões")
    pick_doc = world.data.beliefs.get(pick.id)
    assert pick_doc is not None
    pick_doc.about = "decision"  # a decision belongs to the user layer
    world.data.beliefs.save(pick_doc)
    own = make(world, "Eu me sinto curiosa", about="self", category="curiosidade")

    _, user = await get(world, "/beliefs", layer="user")
    assert {b["id"] for b in user["items"]} == {jazz.id, code.id, pick.id}
    assert {b["layer"] for b in user["items"]} == {"user"}
    _, mine = await get(world, "/beliefs", layer="self")
    assert [b["id"] for b in mine["items"]] == [own.id]

    _, work = await get(world, "/beliefs", category="trabalho")
    assert [b["id"] for b in work["items"]] == [code.id]
    assert work["items"][0]["category"] == "trabalho" and work["items"][0]["valence"] == 1.0

    _, light = await get(world, "/beliefs", layer="user", superficial=1)
    assert {b["id"] for b in light["items"]} == {jazz.id, pick.id}
    assert all(b["superficial"] for b in light["items"])
    assert code.id not in {b["id"] for b in light["items"]}


async def test_the_list_orders_by_intensity_and_confidence_and_hides_the_retired(
    world: World,
) -> None:
    weak = make(world, "Petrus gosta de jazz")
    strong = make(world, "Petrus ama programar", category="trabalho", valence=1.0, evidence=6)
    gone = make(world, "Petrus usa Windows")
    world.data.beliefs.save(Belief(**{**gone.__dict__, "status": "retired"}))

    _, by_intensity = await get(world, "/beliefs", status="live", order="intensity")
    assert [b["id"] for b in by_intensity["items"]] == [strong.id, weak.id]
    _, by_confidence = await get(world, "/beliefs", status="live", order="confidence")
    assert by_confidence["items"][0]["id"] == strong.id
    _, everything = await get(world, "/beliefs")
    assert {b["id"] for b in everything["items"]} == {weak.id, strong.id, gone.id}


async def test_bad_filters_are_typed_answers(world: World) -> None:
    status, body = await get(world, "/beliefs", layer="outro")
    assert status == 400 and "layer" in body["error"]
    status, body = await get(world, "/beliefs", order="aleatorio")
    assert status == 400 and "order" in body["error"]


async def test_the_summary_counts_each_layer_and_only_categories_with_beliefs(
    world: World,
) -> None:
    make(world, "Petrus gosta de jazz")
    make(world, "Petrus ama programar", category="trabalho", valence=1.0, evidence=6)
    make(world, "Eu me sinto curiosa", about="self", category="curiosidade")
    status, summary = await get(world, "/beliefs/summary")
    assert status == 200
    user, own, outside = (summary["layers"][k] for k in ("user", "self", "world"))
    assert user["total"] == 2 and own["total"] == 1 and outside["total"] == 0
    assert user["superficial"] == 1 and own["superficial"] == 1
    assert summary["rule"]["max_intensity"] == rules.SUPERFICIAL_MAX_INTENSITY
    assert all(
        c["beliefs"] > 0 for layer in summary["layers"].values() for c in layer["categories"]
    )
    assert outside["categories"] == []


async def test_a_belief_without_category_is_counted_but_has_no_chip(world: World) -> None:
    world.data.beliefs.save(Belief("Petrus gosta de jazz"))  # as a migrated belief arrives
    _, summary = await get(world, "/beliefs/summary")
    user = summary["layers"]["user"]
    assert user["total"] == 1 and user["uncategorised"] == 1 and user["categories"] == []


async def test_the_summary_is_off_without_the_v2_layer() -> None:
    from brain.dashboard.routes import build_api
    from brain.dashboard.sources import Sources

    status, body = await build_api(Sources()).handle("/beliefs/summary", {})
    assert status == 503 and "desligada" in body["error"]


# --- removal ------------------------------------------------------------------------------------


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[MemEnv]:
    e = MemEnv(tmp_path, World())
    assert await e.server.start()
    yield e
    await e.server.stop()


def ids_of(*beliefs: Belief) -> str:
    return ",".join(b.id for b in beliefs)


async def test_forgetting_a_belief_also_removes_its_confidence_curve(world: World) -> None:
    belief = make(world, "Petrus gosta de jazz")
    book = book_of(world)
    assert book.history(belief.id)  # the curve was started at creation
    assert book.forget(belief.id) is True
    assert world.data.beliefs.get(belief.id) is None and book.history(belief.id) == []
    assert book.forget(belief.id) is False


async def test_the_batch_needs_the_count_typed_and_removes_exactly_those(env: MemEnv) -> None:
    one, two, keep = (make(env.world, f"Crença {n}") for n in ("um", "dois", "três"))
    cookie, csrf = await env.session(env.owner.bearer)
    path = f"/api/memory/beliefs/forget-many?ids={ids_of(one, two)}"

    status, body = await env.post(path, cookie, csrf)
    assert status == 400 and "Confirme" in body["error"]
    assert (await env.post(f"{path}&confirm=3", cookie, csrf))[0] == 400  # wrong count
    assert env.world.data.beliefs.get(one.id) is not None  # nothing happened yet

    status, body = await env.post(f"{path}&confirm=2", cookie, csrf)
    assert status == 200 and body["removed"] == 2
    assert env.world.data.beliefs.get(one.id) is None and env.world.data.beliefs.get(two.id) is None
    assert env.world.data.beliefs.get(keep.id) is not None


async def test_a_stale_selection_deletes_nothing(env: MemEnv) -> None:
    one = make(env.world, "Crença um")
    cookie, csrf = await env.session(env.owner.bearer)
    status, body = await env.post(
        f"/api/memory/beliefs/forget-many?ids={one.id},bel_20200101000000abcdef&confirm=2",
        cookie,
        csrf,
    )
    assert status == 404 and "recarregue" in body["error"]
    assert env.world.data.beliefs.get(one.id) is not None  # all or nothing


async def test_the_batch_refuses_an_empty_or_oversized_list(env: MemEnv) -> None:
    cookie, csrf = await env.session(env.owner.bearer)
    assert (await env.post("/api/memory/beliefs/forget-many?confirm=0", cookie, csrf))[0] == 400
    many = ",".join(f"bel_{n:014d}abcdef" for n in range(rules.MAX_BATCH + 1))
    status, body = await env.post(
        f"/api/memory/beliefs/forget-many?ids={many}&confirm={rules.MAX_BATCH + 1}", cookie, csrf
    )
    assert status == 400 and str(rules.MAX_BATCH) in body["error"]


async def test_only_the_owner_with_csrf_can_remove_in_batch(env: MemEnv) -> None:
    one = make(env.world, "Crença um")
    env.auth.allow_testers = True
    tester = env.auth.create_user("Ana", "tester")
    tcookie, tcsrf = await env.session(tester.bearer)
    path = f"/api/memory/beliefs/forget-many?ids={one.id}&confirm=1"
    assert (await env.post(path, tcookie, tcsrf))[0] == 403
    cookie, _ = await env.session(env.owner.bearer)
    status, _ = await env.call(path, method="POST", headers=cookie)  # no CSRF header
    assert status == 403
    assert env.world.data.beliefs.get(one.id) is not None


async def test_the_audit_lists_the_ids_and_never_the_text(env: MemEnv) -> None:
    one = make(env.world, "Segredo-muito-pessoal-do-Petrus")
    cookie, csrf = await env.session(env.owner.bearer)
    await env.post(f"/api/memory/beliefs/forget-many?ids={one.id}&confirm=1", cookie, csrf)
    text = "".join(f.read_text() for f in event_log.directory.glob("*"))
    assert '"op": "beliefs_forget_many"' in text and one.id in text
    assert "Segredo-muito-pessoal" not in text


async def test_the_summary_reports_how_many_beliefs_the_vector_search_can_see(
    world: World,
) -> None:
    make(world, "Petrus gosta de jazz")
    status, summary = await get(world, "/beliefs/summary")
    assert status == 200
    vectors = summary["vectors"]
    assert (
        vectors["held"]
        == vectors["with_vector"] + vectors["without_vector"] + vectors["other_model"]
    )
