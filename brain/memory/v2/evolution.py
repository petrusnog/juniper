"""What the Memória V4 looks like from outside: categories, portraits, the ladder and the week
(ADR-039, section 12). Pure reads over ``V2Data``, shared by the dashboard and the CLI."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from brain.memory.v2 import confidence as conf
from brain.memory.v2.beliefs import LIVE, BeliefBook
from brain.memory.v2.categories import CategoryBook
from brain.memory.v2.models import LAYERS, Belief, layer_of
from brain.memory.v2.portrait import PortraitBook
from brain.memory.v2.store import V2Data

WEEK_DAYS = 7
MAX_PER_KIND = 20


def categories_overview(data: V2Data, book: BeliefBook | None = None) -> dict[str, Any]:
    """Per layer: each category with how many live beliefs it has and their mean valence and
    intensity (today's value, not the snapshot)."""
    book = book or BeliefBook(data)
    cats = CategoryBook(data, None, book.config.categories, book.clock)
    live = data.beliefs.list({"status": {"$in": list(LIVE)}})
    layers: dict[str, Any] = {}
    for layer in LAYERS:
        rows = []
        for category in cats.of_layer(layer):
            members = [
                b for b in live if layer_of(b.about) == layer and b.category == category.name
            ]
            rows.append(
                {
                    "name": category.name,
                    "definition": category.definition,
                    "provisional": category.provisional,
                    "beliefs": len(members),
                    "valence": _mean([b.valence for b in members]),
                    "intensity": _mean([book.intensity_of(b) for b in members]),
                    "large": len(members) > book.config.categories.large,
                }
            )
        rows.sort(key=lambda r: (-r["beliefs"], r["name"]))
        uncategorised = sum(1 for b in live if layer_of(b.about) == layer and not b.category)
        layers[layer] = {
            "cap": book.config.categories.cap(layer),
            "count": len(rows),
            "uncategorised": uncategorised,
            "categories": rows,
        }
    return layers


def portraits(data: V2Data, layer: str, *, limit: int = 0) -> list[dict[str, Any]]:
    """The versions of a portrait, newest first, each with what changed."""
    items = PortraitBook(data).history(layer)[::-1]
    if limit:
        items = items[:limit]
    return [
        {
            "version": p.version,
            "at": p.at,
            "text": p.text,
            "changed": p.changed,
            "beliefs": len(p.basis),
        }
        for p in items
    ]


def ladder(data: V2Data, book: BeliefBook | None = None) -> dict[str, Any]:
    """Her beliefs by depth, each with its evidence tree: turns, corroboration and the beliefs
    below it (level 3 cites level 2; a pattern inherits turns), and the tensions between them."""
    book = book or BeliefBook(data)
    mine = [b for b in data.beliefs.list({"status": {"$in": list(LIVE)}}) if b.about == "self"]
    by_id = {b.id: b for b in mine}
    levels: dict[int, list[dict[str, Any]]] = {1: [], 2: [], 3: []}
    for belief in sorted(mine, key=lambda b: (-conf.confidence(b.alpha, b.beta), b.id)):
        levels.setdefault(belief.depth or 1, []).append(_ladder_row(belief, by_id, book))
    return {"levels": {str(k): v for k, v in sorted(levels.items())}, "total": len(mine)}


def _ladder_row(belief: Belief, by_id: dict[str, Belief], book: BeliefBook) -> dict[str, Any]:
    turns = [
        {"session_id": e.session_id, "turn": e.turn, "at": e.at}
        for e in belief.evidence_for
        if e.session_id is not None and e.turn is not None
    ]
    refs = [e.ref for e in belief.evidence_for if e.ref]
    supports = [r.removeprefix("belief:") for r in refs if r.startswith("belief:")]
    return {
        "id": belief.id,
        "statement": belief.statement,
        "depth": belief.depth or 1,
        "status": belief.status,
        "words": book.words(belief),
        "confidence": round(book.confidence_of(belief), 3),
        "days": len({t["at"].date() for t in turns}),
        "turns": turns,
        "corroboration": [r for r in refs if not r.startswith("belief:")],
        "supports": [{"id": i, "statement": by_id[i].statement} for i in supports if i in by_id],
        "tensions": [
            {"id": i, "statement": by_id[i].statement} for i in belief.tensions if i in by_id
        ],
    }


def week(data: V2Data, now: datetime, days: int = WEEK_DAYS) -> dict[str, Any]:
    """What changed in the last ``days``: new, reinforced, weakened, superseded and merged."""
    since = now - timedelta(days=days)
    new, reinforced, weakened, superseded = [], [], [], []
    for b in data.beliefs.list():
        row = {"id": b.id, "statement": b.statement, "about": b.about}
        if b.superseded_at is not None and b.superseded_at >= since:
            superseded.append({**row, "by": b.superseded_by, "reason": b.superseded_reason})
        elif b.created_at >= since:
            new.append(row)
        else:
            if any(e.at >= since for e in b.evidence_for):
                reinforced.append(row)
            if any(e.at >= since for e in b.evidence_against):
                weakened.append(row)
    merged: list[str] = []
    for entry in data.journal.list({"kind": "note"}):
        if entry.at >= since:
            merged.extend(str(x) for x in entry.data.get("categories_merged") or [])
    return {
        "days": days,
        "new": new[:MAX_PER_KIND],
        "reinforced": reinforced[:MAX_PER_KIND],
        "weakened": weakened[:MAX_PER_KIND],
        "superseded": superseded[:MAX_PER_KIND],
        "merged": merged[:MAX_PER_KIND],
        "counts": {
            "new": len(new),
            "reinforced": len(reinforced),
            "weakened": len(weakened),
            "superseded": len(superseded),
            "merged": len(merged),
        },
    }


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0
