"""Categorias das crenças: reuso primeiro, portões em código, provisória e fusão (ADR-039)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from brain.config import V2BeliefSettings, V2CategorySettings
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.categories import DECISIONS, CategoryBook
from brain.memory.v2.models import Category, Evidence, V2DataError
from brain.memory.v2.reflect import REFLECT_SYSTEM
from brain.memory.v2.store import InMemoryDocStore, V2Data
from tests.test_extraction import FakeEmbedder

DAY0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
DEF = "Uma definição de uma linha"


class Clock:
    def __init__(self) -> None:
        self.now = DAY0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def data() -> V2Data:
    return V2Data.over(InMemoryDocStore())


def cats(data: V2Data, clock: Clock, **cfg: object) -> CategoryBook:
    return CategoryBook(data, FakeEmbedder(), V2CategorySettings(**cfg), clock)  # type: ignore[arg-type]


def believe(data: V2Data, clock: Clock, book: CategoryBook, text: str, category: str, layer="user"):
    beliefs = BeliefBook(data, FakeEmbedder(), V2BeliefSettings(), clock)
    belief, _ = beliefs.create(
        text,
        category,
        Evidence("observation", "s1", 0, at=DAY0),
        about=layer,
        merge=False,
        attributes={"category": category},
    )
    book.place(belief)
    return belief


# --- reuse first --------------------------------------------------------------------------------


def test_an_existing_category_is_reused_whatever_the_case(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    first = book.assign("user", "ele gosta de café", "Gostos", DEF)
    assert first.created and first.category == "gostos"
    again = book.assign("user", "ele gosta de chá", "GOSTOS")
    assert not again.created and not again.forced and again.category == "gostos"
    assert book.count("user") == 1


def test_the_offer_lists_names_and_the_nearest(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    book.assign("user", "ele corre de manhã", "corrida", DEF)
    believe(data, clock, book, "ele corre de manhã cedo", "corrida")
    offer = book.offer("user", "ele corre de manhã")
    assert offer.names == ["corrida"] and offer.nearest == ["corrida"] and not offer.full
    assert "corrida" in offer.text({"corrida": "esportes"})


# --- the gates ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("definition", "reason"),
    [("", "sem_definicao"), ("a\nb", "definicao_longa"), ("x" * 500, "definicao_longa")],
)
def test_a_new_category_needs_a_one_line_definition(
    data: V2Data, clock: Clock, definition: str, reason: str
) -> None:
    book = cats(data, clock)
    book.assign("user", "ele corre", "corrida", DEF)  # the layer has a home now
    result = book.assign("user", "ele lê muito", "leitura", definition)
    assert result.forced and result.reason == reason and result.category == "corrida"
    assert book.get("user", "leitura") is None


def test_at_most_one_new_category_per_night_per_layer(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    one = book.assign("user", "alfa beta gama", "alfa", DEF)
    two = book.assign("user", "delta epsilon zeta", "delta", DEF)
    other_layer = book.assign("world", "eta teta iota", "eta", DEF)
    assert one.created and two.forced and two.reason == "limite_noite"
    assert other_layer.created  # the limit is per layer
    book.start_night()
    assert book.assign("user", "delta epsilon zeta", "delta", DEF).created


def test_a_category_too_close_to_an_existing_one_is_not_created(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock, max_new_per_night=5)
    book.assign("user", "cafe sem acucar pela manha", "cafe", DEF)
    believe(data, clock, book, "cafe sem acucar pela manha", "cafe")
    result = book.assign("user", "cafe sem acucar pela manha", "bebidas", DEF)
    assert result.forced and result.reason == "parecida" and result.category == "cafe"


def test_no_layer_passes_its_cap_over_many_nights(data: V2Data, clock: Clock) -> None:
    """Every night the model proposes a brand new category in every layer."""
    book = cats(data, clock)
    caps = {"user": 12, "self": 8, "world": 15}
    for night in range(40):
        book.start_night()
        clock.now = DAY0 + timedelta(days=night)
        for layer in caps:
            word = f"assunto{night}{layer} termo{night} palavra{night * 7}"
            book.assign(layer, word, f"tema {night} {layer}", DEF)
        for layer, cap in caps.items():
            assert book.count(layer) <= cap
    assert {layer: book.count(layer) for layer in caps} == caps


def test_a_full_layer_says_so_and_forces_the_closest(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock, cap_self=1)
    book.assign("self", "alfa beta", "primeira", DEF)
    assert book.offer("self").full
    result = book.assign("self", "gama delta", "segunda", DEF)
    assert result.forced and result.reason == "teto" and result.category == "primeira"


def test_an_empty_layer_gets_a_general_home_instead_of_nothing(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    result = book.assign("world", "algo", "", "")
    assert result.forced and result.category == "geral"
    assert book.get("world", "geral") is not None and not book.get("world", "geral").provisional  # type: ignore[union-attr]


def test_decisions_are_a_fixed_category_of_the_user_layer(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    category = book.ensure_fixed("user", DECISIONS, "Decisões do Petrus")
    assert category.id == "user:decisões" and not category.provisional
    assert book.ensure_fixed("user", DECISIONS, "outra").definition == "Decisões do Petrus"


def test_an_unknown_layer_is_refused(data: V2Data, clock: Clock) -> None:
    with pytest.raises(ValueError, match="camada"):
        cats(data, clock).assign("mars", "x", "y", DEF)


def test_a_damaged_category_document_is_a_data_error() -> None:
    with pytest.raises(V2DataError):
        Category.from_doc({"layer": "mars", "name": "x"})


# --- provisional and consolidation --------------------------------------------------------------


def test_a_provisional_category_without_three_beliefs_is_merged(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock, max_new_per_night=5)
    book.assign("user", "cafe manha", "cafe", DEF)
    book.assign("user", "corrida parque fim", "corrida", DEF)
    for i in range(3):
        believe(data, clock, book, f"cafe manha {i}", "cafe")
    believe(data, clock, book, "corrida parque fim", "corrida")
    clock.now = DAY0 + timedelta(days=15)

    report = book.consolidate()

    assert ("user:corrida", "user:cafe") in report.merged
    assert book.get("user", "corrida") is None
    assert "user:cafe" in report.confirmed and not book.get("user", "cafe").provisional  # type: ignore[union-attr]
    assert {b.category for b in data.beliefs.list()} == {"cafe"}


def test_a_provisional_category_inside_its_window_is_left_alone(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock, max_new_per_night=5)
    book.assign("user", "cafe manha", "cafe", DEF)
    book.assign("user", "corrida parque fim", "corrida", DEF)
    clock.now = DAY0 + timedelta(days=13)
    assert book.consolidate().merged == []
    assert book.count("user") == 2


def test_the_last_category_is_never_merged_away(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    book.assign("user", "cafe manha", "cafe", DEF)
    clock.now = DAY0 + timedelta(days=30)
    assert book.consolidate().merged == [] and book.count("user") == 1


def test_near_twin_categories_are_merged_and_the_bigger_stays(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    vector = FakeEmbedder().embed("cafe sem acucar")
    for name in ("cafes", "bebidas"):  # made apart (the gate would refuse the second)
        data.categories.save(Category("user", name, DEF, vector, 1, FakeEmbedder.model_id))
    believe(data, clock, book, "cafe sem acucar", "cafes")
    believe(data, clock, book, "cafe sem acucar", "cafes")
    believe(data, clock, book, "cafe sem acucar", "bebidas")

    report = book.consolidate()

    assert report.merged == [("user:bebidas", "user:cafes")]
    assert {b.category for b in data.beliefs.list()} == {"cafes"}


def test_the_decisions_category_is_never_merged_away(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    vector = FakeEmbedder().embed("comprei um carro")
    data.categories.save(
        Category("user", DECISIONS, "Decisões", vector, 1, FakeEmbedder.model_id, False)
    )
    data.categories.save(Category("user", "carros", DEF, vector, 1, FakeEmbedder.model_id))
    believe(data, clock, book, "comprei um carro", DECISIONS)
    believe(data, clock, book, "comprei um carro", "carros")
    book.consolidate()
    assert book.get("user", DECISIONS) is not None


def test_a_big_category_is_flagged(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock, large=3)
    book.assign("user", "cafe", "cafe", DEF)
    for i in range(4):
        believe(data, clock, book, f"cafe numero {i}", "cafe")
    assert book.consolidate().large == ["user:cafe"]


def test_the_centroid_is_the_running_mean_of_the_members(data: V2Data, clock: Clock) -> None:
    book = cats(data, clock)
    book.assign("user", "cafe", "cafe", DEF)
    start = book.get("user", "cafe").centroid_n  # type: ignore[union-attr]
    believe(data, clock, book, "cafe quente", "cafe")
    after = book.get("user", "cafe")
    assert after is not None and after.centroid_n == start + 1


def test_the_reflection_prompt_no_longer_asks_for_a_free_topic() -> None:
    assert '"topic"' not in REFLECT_SYSTEM and "categoria" in REFLECT_SYSTEM.lower()
