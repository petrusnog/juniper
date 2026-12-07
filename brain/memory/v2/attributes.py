"""What the model may propose about a belief, and what it may not (ADR-039, section 3).

The model proposes a ``valence`` (one of five steps, by word or by number), a ``category`` and,
where it applies, a ``depth`` (self) or a ``volatility`` (world). It never writes ``intensity`` or
``confidence``: ``proposed`` keeps only the allowed keys and checks each one, so a number the
model invents for them is dropped here, before it can reach a belief. A value that is not valid
raises ``V2DataError`` instead of being stored.
"""

from __future__ import annotations

from typing import Any

from brain.memory.v2.models import (
    DEPTHS,
    MAX_CATEGORY_CHARS,
    VALENCES,
    VOLATILITIES,
    V2DataError,
)

VALENCE_WORDS = {
    "muito negativa": -1.0,
    "negativa": -0.5,
    "neutra": 0.0,
    "positiva": 0.5,
    "muito positiva": 1.0,
}
# The keys of a proposal that the code accepts. ``intensity`` and ``confidence`` are not here.
ALLOWED = ("category", "valence", "depth", "volatility")


def parse_valence(value: Any) -> float:
    """A step of the valence from its word ("muito negativa") or its number (-1, -0.5, 0...)."""
    if isinstance(value, str):
        text = " ".join(value.lower().split())
        if text in VALENCE_WORDS:
            return VALENCE_WORDS[text]
        try:
            value = float(text.replace(",", "."))
        except ValueError:
            raise V2DataError(f"valência inválida: {value!r}") from None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise V2DataError(f"valência inválida: {value!r}")
    if float(value) not in VALENCES:
        raise V2DataError(f"valência fora dos degraus: {value!r} (use {VALENCES})")
    return float(value)


def proposed(raw: dict[str, Any], about: str) -> dict[str, Any]:
    """The attributes of a model's proposal that the code accepts for a belief ``about`` someone.

    Unknown keys (and ``intensity``/``confidence``) are ignored; an invalid value raises
    ``V2DataError``.
    """
    out: dict[str, Any] = {}
    if raw.get("valence") is not None:
        out["valence"] = parse_valence(raw["valence"])
    category = raw.get("category")
    if category is not None:
        text = " ".join(str(category).split())
        if not text or len(text) > MAX_CATEGORY_CHARS:
            raise V2DataError(f"categoria inválida: {category!r}")
        out["category"] = text
    if raw.get("depth") is not None:
        if about != "self":
            raise V2DataError("depth só vale para crenças sobre ela mesma")
        depth = raw["depth"]
        if isinstance(depth, bool) or not isinstance(depth, int) or depth not in DEPTHS:
            raise V2DataError(f"depth inválida: {depth!r} (use {DEPTHS})")
        out["depth"] = depth
    if raw.get("volatility") is not None:
        if about != "world":
            raise V2DataError("volatility só vale para crenças sobre o mundo")
        if raw["volatility"] not in VOLATILITIES:
            raise V2DataError(f"volatility inválida: {raw['volatility']!r} (use {VOLATILITIES})")
        out["volatility"] = raw["volatility"]
    return out
