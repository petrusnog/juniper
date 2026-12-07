"""Os atributos da crença V4: valência, categoria, profundidade, volatilidade e intensidade."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from brain.config import V2BeliefSettings, V2IntensitySettings
from brain.memory.v2.attributes import parse_valence, proposed
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.intensity import extremity, faded, intensity_at
from brain.memory.v2.models import Belief, Evidence, V2DataError
from brain.memory.v2.store import InMemoryDocStore, V2Data
from tests.test_extraction import FakeEmbedder

DAY0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CFG = V2IntensitySettings()  # half-life 21 days, step 0.25


class Clock:
    def __init__(self) -> None:
        self.now = DAY0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, days: float) -> None:
        self.now += timedelta(days=days)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def book(clock: Clock) -> BeliefBook:
    data = V2Data.over(InMemoryDocStore())
    return BeliefBook(data, FakeEmbedder(), V2BeliefSettings(surprise=0.0), clock)


def make(book: BeliefBook, text: str = "O Petrus prefere café sem açúcar", **kw: Any) -> Belief:
    belief, _ = book.create(text, "gostos", Evidence("observation", "s1", 0, at=DAY0), **kw)
    return belief


# --- documents written before the V4 ------------------------------------------------------------


def test_a_document_without_the_new_fields_loads_with_neutral_defaults() -> None:
    old = Belief("O Petrus gosta de jazz", topic="gostos").to_doc()
    for name in (
        "category", "valence", "depth", "volatility", "superseded_by", "activation", "charge",
        "centrality", "intensity", "activated_at",
    ):  # fmt: skip
        old.pop(name)
    belief = Belief.from_doc(old)
    assert belief.category == "" and belief.valence == 0.0 and belief.intensity == 0.0
    assert belief.depth is None and belief.volatility is None and belief.superseded_by is None
    assert belief.activated_at is None


def test_the_new_fields_survive_a_round_trip() -> None:
    belief = Belief(
        "Eu tendo a hesitar", about="self", category="jeito", valence=-0.5, depth=2,
        superseded_by="bel_x", activation=0.5, charge=0.2, centrality=0.3, intensity=0.4,
        activated_at=DAY0,
    )  # fmt: skip
    again = Belief.from_doc(belief.to_doc())
    assert (again.category, again.valence, again.depth, again.superseded_by) == (
        "jeito", -0.5, 2, "bel_x",
    )  # fmt: skip
    assert again.activated_at == DAY0 and again.intensity == 0.4


# --- validation ---------------------------------------------------------------------------------


@pytest.mark.parametrize("valence", [0.3, 2.0, -0.75, 1.5])
def test_a_valence_outside_the_five_steps_is_refused(valence: float) -> None:
    with pytest.raises(V2DataError):
        Belief("x", valence=valence).to_doc()


@pytest.mark.parametrize("name", ["activation", "charge", "centrality", "intensity"])
def test_a_signal_outside_zero_to_one_is_refused(name: str) -> None:
    with pytest.raises(V2DataError):
        Belief("x", **{name: 1.2}).to_doc()  # type: ignore[arg-type]


def test_depth_is_only_for_self_and_volatility_only_for_the_world() -> None:
    Belief("x", about="self", depth=3).to_doc()
    Belief("x", about="world", volatility="noticia").to_doc()
    for bad in (
        Belief("x", about="user", depth=1),
        Belief("x", about="self", depth=4),
        Belief("x", about="user", volatility="atual"),
        Belief("x", about="world", volatility="rapida"),
    ):
        with pytest.raises(V2DataError):
            bad.to_doc()


def test_a_damaged_new_field_is_a_damaged_document() -> None:
    doc = Belief("x").to_doc()
    doc["valence"] = 0.3
    with pytest.raises(V2DataError):
        Belief.from_doc(doc)


# --- what the model may propose -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "step"),
    [("muito negativa", -1.0), ("Negativa", -0.5), ("neutra", 0.0), ("positiva", 0.5),
     ("muito  positiva", 1.0), (-0.5, -0.5), (1, 1.0), ("0,5", 0.5)],
)  # fmt: skip
def test_the_valence_comes_from_a_word_or_a_step(raw: Any, step: float) -> None:
    assert parse_valence(raw) == step


@pytest.mark.parametrize("raw", ["meio ruim", 0.3, 7, None, True, ""])
def test_an_invalid_valence_is_refused(raw: Any) -> None:
    with pytest.raises(V2DataError):
        parse_valence(raw)


def test_the_model_never_writes_intensity_or_confidence() -> None:
    got = proposed(
        {"valence": "positiva", "category": "gostos", "intensity": 0.99, "confidence": 1.0,
         "alpha": 50, "status": "active"},
        "user",
    )  # fmt: skip
    assert got == {"valence": 0.5, "category": "gostos"}


def test_a_proposal_for_the_wrong_layer_is_refused() -> None:
    with pytest.raises(V2DataError):
        proposed({"depth": 2}, "user")
    with pytest.raises(V2DataError):
        proposed({"volatility": "atual"}, "self")
    with pytest.raises(V2DataError):
        proposed({"category": "x" * 41}, "user")


def test_create_and_set_attributes_apply_the_proposal_and_ignore_the_numbers(
    book: BeliefBook,
) -> None:
    belief = make(book, attributes={"valence": "negativa", "category": "hábitos", "intensity": 1})
    assert (belief.valence, belief.category) == (-0.5, "hábitos")
    assert belief.intensity < 1  # ours, not the model's
    book.set_attributes(belief.id, {"valence": "muito positiva", "confidence": 1.0})
    stored = book.get(belief.id)
    assert stored is not None and stored.valence == 1.0
    with pytest.raises(V2DataError):
        book.set_attributes(belief.id, {"valence": 0.2})
    assert book.get(belief.id).valence == 1.0  # type: ignore[union-attr]  # nothing half applied


# --- intensity ----------------------------------------------------------------------------------


def test_extremity_grows_with_the_distance_from_neutral() -> None:
    assert [extremity(v) for v in (-1, -0.5, 0, 0.5, 1)] == [1.0, 0.5, 0.0, 0.5, 1.0]


def test_a_stronger_valence_weighs_more(book: BeliefBook) -> None:
    weak = make(book, "A", attributes={"valence": "neutra"})
    firm = make(book, "Zebra totalmente diferente", attributes={"valence": "muito negativa"})
    assert firm.intensity > weak.intensity


def test_intensity_rises_with_activation_and_fades_without_use(
    book: BeliefBook, clock: Clock
) -> None:
    belief = make(book, attributes={"valence": "positiva"})
    start = book.intensity_of(belief)
    for _ in range(3):
        belief = book.activate(belief.id)  # type: ignore[assignment]
    hot = book.intensity_of(belief)
    assert hot > start and belief.activated_at == clock.now
    assert belief.intensity == pytest.approx(hot)  # the stored snapshot follows

    clock.advance(21)  # one half-life
    half = book.intensity_of(belief)
    clock.advance(21 * 6)
    cold = book.intensity_of(belief)
    assert start <= cold < half < hot
    assert cold == pytest.approx(start, abs=0.01)  # back to what its valence alone gives


def test_activation_never_passes_one_and_disuse_halves_it() -> None:
    belief = Belief("x", activation=0.8, activated_at=DAY0)
    assert faded(belief.activation, belief.activated_at, DAY0 + timedelta(days=21), 21) == (
        pytest.approx(0.4)
    )
    assert faded(0.8, None, DAY0, 21) == 0.8
    assert intensity_at(Belief("x", activation=1.0, activated_at=DAY0), DAY0, CFG) <= 1.0


def test_charge_and_centrality_add_weight_and_must_be_in_range(book: BeliefBook) -> None:
    belief = make(book)
    before = book.intensity_of(belief)
    updated = book.set_signals(belief.id, charge=0.8, centrality=0.6)
    assert updated is not None and book.intensity_of(updated) > before
    with pytest.raises(V2DataError):
        book.set_signals(belief.id, charge=1.5)


def test_the_weights_are_configurable() -> None:
    belief = Belief("x", valence=1.0)
    only_extremity = V2IntensitySettings(w_extremity=1, w_activation=0, w_charge=0, w_centrality=0)
    assert intensity_at(belief, DAY0, only_extremity) == 1.0
    assert intensity_at(belief, DAY0, CFG) == pytest.approx(0.35 / 1.0)
    with pytest.raises(ValueError, match="peso"):
        V2IntensitySettings(w_extremity=0, w_activation=0, w_charge=0, w_centrality=0)


def test_supersede_keeps_the_old_belief_pointing_at_the_new_one(book: BeliefBook) -> None:
    old = make(book, "O Petrus mora em Recife")
    new = make(book, "O Petrus mora em Olinda, outra cidade")
    done = book.supersede(old.id, new.id)
    assert done is not None and done.superseded_by == new.id and done.status == "retired"
    assert book.supersede(old.id, old.id) is None and book.supersede("nada", new.id) is None
    assert book.get(new.id).status != "retired"  # type: ignore[union-attr]
