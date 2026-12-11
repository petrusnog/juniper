"""What the Crenças page needs on top of the beliefs API (ADR-039, ADR-028, T-244).

Pure functions over the stored beliefs: the *superficial* rule, the summary per layer and category,
and the filter/sort the list takes. The routes read the store and call these, so the screen, the
count in the tabs and the batch removal all agree on what "superficial" means.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from brain.memory.v2.beliefs import LIVE, BeliefBook
from brain.memory.v2.evolution import categories_overview
from brain.memory.v2.models import LAYERS, Belief, layer_of
from brain.memory.v2.store import V2Data

# A belief is "superficial" when little weighs on it and little backs it, and the owner has not
# said it is right. Values to calibrate with real use (the page shows how many pass the rule).
SUPERFICIAL_MAX_INTENSITY: Final = 0.25
SUPERFICIAL_MAX_EVIDENCE: Final = 2
ORDERS: Final = ("updated", "intensity", "confidence")
MAX_BATCH: Final = 50


def is_superficial(belief: Belief, intensity: float) -> bool:
    """Live, light, thinly backed and not confirmed by the owner."""
    return (
        belief.status in LIVE
        and intensity <= SUPERFICIAL_MAX_INTENSITY
        and len(belief.evidence_for) <= SUPERFICIAL_MAX_EVIDENCE
        and belief.user_confirmed != "confirmed"
    )


def matches(
    belief: Belief,
    *,
    status: str | None = None,
    about: str | None = None,
    layer: str | None = None,
    topic: str | None = None,
    category: str | None = None,
) -> bool:
    """The exact filters of the list. ``status="live"`` means candidate, active or revised."""
    if status == "live":
        if belief.status not in LIVE:
            return False
    elif status and belief.status != status:
        return False
    if about and belief.about != about:
        return False
    if layer and layer_of(belief.about) != layer:
        return False
    if topic and belief.topic != topic:
        return False
    return not (category and belief.category != category)


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def summary(data: V2Data, book: BeliefBook) -> dict[str, Any]:
    """Per layer: the live beliefs, how many are superficial and the categories they really have.

    The chips come from the beliefs themselves (what the filter can match); the registry of
    categories only lends the one-line definition and the provisional flag."""
    registered = {
        (layer, c["name"]): c
        for layer, info in categories_overview(data, book).items()
        for c in info["categories"]
    }
    live = data.beliefs.list({"status": {"$in": list(LIVE)}})
    layers: dict[str, Any] = {}
    for layer in LAYERS:
        members = [b for b in live if layer_of(b.about) == layer]
        groups: dict[str, list[Belief]] = {}
        for b in members:
            if b.category:
                groups.setdefault(b.category, []).append(b)
        rows = [
            {
                "name": name,
                "definition": registered.get((layer, name), {}).get("definition", ""),
                "provisional": bool(registered.get((layer, name), {}).get("provisional")),
                "beliefs": len(items),
                "valence": _mean([b.valence for b in items]),
                "intensity": _mean([book.intensity_of(b) for b in items]),
            }
            for name, items in groups.items()
        ]
        rows.sort(key=lambda r: (-r["beliefs"], r["name"]))
        layers[layer] = {
            "total": len(members),
            "superficial": sum(1 for b in members if is_superficial(b, book.intensity_of(b))),
            "uncategorised": sum(1 for b in members if not b.category),
            "categories": rows,
        }
    return {
        "layers": layers,
        "vectors": book.coverage(),  # how many beliefs the vector search can compare
        "rule": {
            "max_intensity": SUPERFICIAL_MAX_INTENSITY,
            "max_evidence": SUPERFICIAL_MAX_EVIDENCE,
        },
    }


def sort_rows(rows: list[dict[str, Any]], order: str | None) -> list[dict[str, Any]]:
    """``intensity`` and ``confidence`` put the strongest first; anything else keeps the
    newest-first order the store already gave."""
    if order in ("intensity", "confidence"):
        return sorted(rows, key=lambda r: -float(r[order]))
    return rows


def parse_ids(raw: str | None) -> list[str]:
    """The ids of a batch: comma separated, blanks dropped, repeats removed, order kept."""
    seen: dict[str, None] = {}
    for part in (raw or "").split(","):
        item = part.strip()
        if item:
            seen[item] = None
    return list(seen)


def unknown_ids(ids: Iterable[str], known: Mapping[str, Any]) -> list[str]:
    return [i for i in ids if i not in known]
