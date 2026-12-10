"""What each dream changed, in plain words (T-245).

The nightly pass only records counts and one sentence per phase (``DreamRun.phases``); it does not
keep *which* memories and beliefs it touched. So this module **reconstructs** them by time: whatever
was created, refined or versioned between a dream's ``started_at`` and ``finished_at`` was the
dream's doing (it runs alone, at night), using the timestamps the entities already carry.

Limits, said on the screen: what the dream *deleted* and what it *refused* leave no trace here
(the exact journal of the phases is the T-246), and the daily decay of every belief is not a
"change" (it would drown the real ones).

Pure functions over already-loaded data, so the list (summary) and the detail share one
calculation and cannot disagree.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from brain.memory.v2.models import (
    Affect,
    Belief,
    BeliefPoint,
    Concern,
    DreamRun,
    JournalEntry,
    PersonaState,
    Portrait,
    Watermark,
    layer_of,
)
from brain.memory.v2.persona import PersonaBook
from brain.memory.v2.store import V2Data
from brain.memory.vector import Memory

# The run's own bookkeeping finishes a moment after the last phase writes: allow for it.
MARGIN: Final = timedelta(seconds=10)
# A confidence that moved less than this is noise, not "reinforced" or "weakened".
MOVED: Final = 0.005
TRAIT_MOVED: Final = 0.005
MAX_ITEMS: Final = 200  # per section: the count stays true, the list is cut

# Why a belief's certainty moved, in words (the ``cause`` of a point of its curve).
CAUSES: Final = {
    "observation": "observação",
    "confirmation": "você confirmou",
    "denial": "você negou",
    "source": "uma fonte",
    "source_contradiction": "uma fonte contra",
    "prediction": "previsão",
    "expired": "ficou velha",
}
SKIPPED_CAUSES: Final = ("created", "decay")


def plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    def has(self, moment: datetime | None) -> bool:
        at = _aware(moment)
        return at is not None and self.start <= at <= self.end


def window_of(run: DreamRun, now: datetime | None = None) -> Window:
    """From the start of the dream to its end (or to now, while it runs)."""
    end = _aware(run.finished_at) or _aware(now) or datetime.now(UTC)
    return Window(_aware(run.started_at) or end, end + MARGIN)


@dataclass
class Ledger:
    """Everything a dream could have touched, loaded once for a range of time."""

    window: Window
    memories: list[Memory] = field(default_factory=list)  # created or refined in the window
    beliefs: dict[str, Belief] = field(default_factory=dict)  # only the ones the window touched
    points: list[BeliefPoint] = field(default_factory=list)
    by_belief: dict[str, list[BeliefPoint]] = field(default_factory=dict)  # oldest first
    before: dict[str, BeliefPoint] = field(default_factory=dict)  # last point before the window
    affects: list[Affect] = field(default_factory=list)
    portraits: list[Portrait] = field(default_factory=list)
    personas: list[PersonaState] = field(default_factory=list)
    concerns: list[Concern] = field(default_factory=list)
    journal: list[JournalEntry] = field(default_factory=list)
    watermarks: list[Watermark] = field(default_factory=list)
    has_memory: bool = True  # False when the long-term memory (v1) is off


def _matters(point: BeliefPoint) -> bool:
    """A point that can make a belief "moved": evidence, or the move into retirement."""
    return point.cause not in SKIPPED_CAUSES or point.status == "retired"


def _memories_between(memory_store: Any | None, window: Window) -> list[Memory]:
    """The memories created or refined in the window (and the raw ones they came from), without
    reading every memory with its vector: that was what made the page slow."""
    if memory_store is None:
        return []
    narrow = getattr(memory_store, "list_changed_between", None)
    if narrow is not None:
        return list(narrow(window.start, window.end))
    everything = memory_store.list_memories(None, True)  # a store with no narrow query
    by_id = {m.id: m for m in everything}
    keep = {m.id: m for m in everything if window.has(m.created_at) or window.has(m.refinada_em)}
    for m in list(keep.values()):
        if m.refinada_de in by_id:
            keep.setdefault(m.refinada_de, by_id[m.refinada_de])
    return list(keep.values())


def load(data: V2Data, memory_store: Any | None, window: Window) -> Ledger:
    """Read, with the narrowest query each store allows, what falls in ``window``.

    Beliefs are read only when the window touched them (born in it, or moved by evidence): there
    are hundreds, each with a vector, and the daily decay writes a point for every one of them."""
    between = {"$gte": window.start, "$lte": window.end}
    affects = {a.id: a for a in data.affects.list({"created_at": between})}
    for resolved in data.affects.list({"resolved_at": between}):
        affects.setdefault(resolved.id, resolved)
    book = PersonaBook(data)
    states = [v.state for v in book.history()]
    current = book.current()
    if current is not None and all(s.version != current.version for s in states):
        states.append(current)

    points = data.belief_history.list({"at": between}, [("at", 1)])
    by_belief: dict[str, list[BeliefPoint]] = {}
    for point in points:
        by_belief.setdefault(point.belief_id, []).append(point)
    relevant = sorted({p.belief_id for p in points if _matters(p)})
    beliefs = {b.id: b for b in data.beliefs.list({"created_at": between})}
    before: dict[str, BeliefPoint] = {}
    if relevant:
        for b in data.beliefs.list({"_id": {"$in": relevant}}):
            beliefs.setdefault(b.id, b)
        for point in data.belief_history.list(
            {"belief_id": {"$in": relevant}, "at": {"$lt": window.start}}, [("at", -1)]
        ):
            before.setdefault(point.belief_id, point)  # newest first: the first one is the last
    return Ledger(
        window=window,
        memories=_memories_between(memory_store, window),
        beliefs=beliefs,
        points=points,
        by_belief=by_belief,
        before=before,
        affects=list(affects.values()),
        portraits=data.portraits.list(),
        personas=sorted(states, key=lambda s: s.version),
        concerns=data.concerns.list(),
        journal=data.journal.list({"at": between}, [("at", 1)]),
        watermarks=data.watermarks.list({"updated_at": between}),
        has_memory=memory_store is not None,
    )


def widest(runs: Sequence[DreamRun], now: datetime | None = None) -> Window:
    """One window that covers every run of a page, so the ledger is loaded once."""
    windows = [window_of(r, now) for r in runs]
    return Window(min(w.start for w in windows), max(w.end for w in windows))


# --- the sections -------------------------------------------------------------------------------


def _clip(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"total": len(rows), "items": rows[:MAX_ITEMS]}


def _facts(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    return [
        {"id": m.id, "text": m.text, "type": m.type, "at": m.created_at}
        for m in ledger.memories
        if m.refinada_de is None and window.has(m.created_at) and m.status_reflexao != "refinada"
    ]


def _refined(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    by_id = {m.id: m for m in ledger.memories}
    rows = []
    for m in ledger.memories:
        if not window.has(m.refinada_em):
            continue
        raw = by_id.get(m.refinada_de) if m.refinada_de else None
        rows.append(
            {
                "id": m.id,
                "text": m.text,
                "type": m.type,
                "at": m.refinada_em,
                "from": {"id": raw.id, "text": raw.text} if raw is not None else None,
                "contexto": m.contexto,
                "sentimento": m.sentimento,
                "como_eu_era": m.como_eu_era,
                "relevancia": m.relevancia,
                "links": {k: len(v) for k, v in (m.ligacoes or {}).items() if v},
            }
        )
    rows.sort(key=lambda r: r["at"] or window.start)
    return rows


def _belief_row(b: Belief) -> dict[str, Any]:
    return {
        "id": b.id,
        "statement": b.statement,
        "layer": layer_of(b.about),
        "category": b.category,
        "valence": b.valence,
        "depth": b.depth,
        "volatility": b.volatility,
        "status": b.status,
        "origin": b.origin,
    }


def _beliefs_new(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    rows = [
        {**_belief_row(b), "at": b.created_at, "evidence": len(b.evidence_for)}
        for b in ledger.beliefs.values()
        if window.has(b.created_at)
    ]
    rows.sort(key=lambda r: (r["layer"], r["at"]))
    return rows


def _last_before(ledger: Ledger, belief_id: str, start: datetime) -> BeliefPoint | None:
    """The point of the curve just before ``start``: from the loaded ones, else from before them."""
    earlier = [p for p in ledger.by_belief.get(belief_id, []) if _aware(p.at) < start]  # type: ignore[operator]
    return earlier[-1] if earlier else ledger.before.get(belief_id)


def _beliefs_moved(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    """Beliefs whose certainty or state moved because of evidence (not because of the daily decay).

    ``from`` is the last point of the curve before the window; a belief created tonight is in the
    "new" list instead."""
    rows: list[dict[str, Any]] = []
    for belief_id, all_points in ledger.by_belief.items():
        points = [p for p in all_points if window.has(p.at)]
        belief = ledger.beliefs.get(belief_id)
        if not points or belief is None or window.has(belief.created_at):
            continue  # nothing in the window, gone since, or new tonight
        causes = Counter(p.cause for p in points if p.cause not in SKIPPED_CAUSES)
        last = max(points, key=lambda p: p.at)
        if not causes and last.status != "retired":
            continue  # only the decay passed by: no need to look any further
        start = _last_before(ledger, belief_id, window.start)
        retired = last.status == "retired" and (start is None or start.status != "retired")
        if not causes and not retired:
            continue
        delta = last.confidence - start.confidence if start is not None else 0.0
        if retired:
            direction = "substituída" if belief.superseded_by else "aposentada"
        elif delta >= MOVED:
            direction = "reforçada"
        elif delta <= -MOVED:
            direction = "enfraquecida"
        else:
            direction = "revisada"
        rows.append(
            {
                **_belief_row(belief),
                "direction": direction,
                "from": round(start.confidence, 3) if start is not None else None,
                "to": round(last.confidence, 3),
                "delta": round(delta, 3),
                "status_from": start.status if start is not None else None,
                "status_to": last.status,
                "causes": [
                    {"cause": CAUSES.get(c, c), "count": n} for c, n in causes.most_common()
                ],
            }
        )
    rows.sort(key=lambda r: (-abs(r["delta"]), r["statement"]))
    return rows


def _affect_row(a: Affect) -> dict[str, Any]:
    return {
        "id": a.id,
        "kind": a.kind,
        "valence": a.valence,
        "intensity": a.intensity,
        "about": a.about,
        "grievance": a.persistence == "grievance",
        "at": a.created_at,
    }


def _affects(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    return [
        _affect_row(a) for a in ledger.affects if a.origin == "sonho" and window.has(a.created_at)
    ]


def _resolved(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    return [
        {**_affect_row(a), "at": a.resolved_at} for a in ledger.affects if window.has(a.resolved_at)
    ]


def _portraits(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    rows = [
        {
            "layer": p.layer,
            "version": p.version,
            "changed": p.changed,
            "text": p.text,
            "basis": len(p.basis),
            "at": p.at,
        }
        for p in ledger.portraits
        if window.has(p.at)
    ]
    rows.sort(key=lambda r: (r["layer"], r["version"]))
    return rows


def _persona(ledger: Ledger, window: Window) -> dict[str, Any] | None:
    """The personality of the night against the version before it: traits and starting points."""
    made = [s for s in ledger.personas if window.has(s.updated_at)]
    if not made:
        return None
    new = max(made, key=lambda s: s.version)
    old = next((s for s in reversed(ledger.personas) if s.version < made[0].version), None)
    traits = []
    baselines = 0
    for name, trait in sorted(new.traits.items()):
        before = old.traits.get(name) if old is not None else None
        if before is None:
            continue
        delta = trait.value - before.value
        if trait.baseline != before.baseline:
            baselines += 1
        if abs(delta) >= TRAIT_MOVED:
            traits.append(
                {"name": name, "from": before.value, "to": trait.value, "delta": round(delta, 3)}
            )
    traits.sort(key=lambda t: -abs(t["delta"]))
    marked = [line for line in new.recent if old is None or line not in old.recent]
    return {
        "from_version": old.version if old is not None else None,
        "to_version": new.version,
        "traits": traits,
        "baselines_moved": baselines,
        "marked": marked,
        "events": len(new.changed_by),
    }


def _concerns(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    rows = []
    for c in ledger.concerns:
        for change in c.history:
            if window.has(change.at) and change.source == "night":
                rows.append(
                    {
                        "id": c.id,
                        "name": c.name,
                        "delta": round(change.delta, 3),
                        "to": round(c.weight, 3),
                        "reason": change.reason,
                        "at": change.at,
                    }
                )
    rows.sort(key=lambda r: r["at"])
    return rows


def _journal(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    return [
        {"id": j.id, "kind": j.kind, "text": j.text, "at": j.at}
        for j in ledger.journal
        if window.has(j.at)
    ]


def _conversations(ledger: Ledger, window: Window) -> list[dict[str, Any]]:
    rows = [
        {"session_id": w.session_id, "turns": w.turns_read, "at": w.updated_at}
        for w in ledger.watermarks
        if window.has(w.updated_at)
    ]
    rows.sort(key=lambda r: r["at"])
    return rows


def changes_of(run: DreamRun, ledger: Ledger, now: datetime | None = None) -> dict[str, Any]:
    """The whole account of one dream. A rehearsal (``dry_run``) wrote nothing: no account."""
    if run.dry_run:
        return {
            "available": False,
            "reason": "Ensaio: nada foi gravado, então não há o que listar.",
        }
    window = window_of(run, now)
    return {
        "available": True,
        "source": "window",  # reconstructed by time (T-245); the exact journal is T-246
        "in_progress": run.finished_at is None,
        "memory_layer": ledger.has_memory,
        "facts": _clip(_facts(ledger, window)),
        "refined": _clip(_refined(ledger, window)),
        "beliefs_new": _clip(_beliefs_new(ledger, window)),
        "beliefs_moved": _clip(_beliefs_moved(ledger, window)),
        "affects": _clip(_affects(ledger, window)),
        "resolved": _clip(_resolved(ledger, window)),
        "portraits": _clip(_portraits(ledger, window)),
        "persona": _persona(ledger, window),
        "concerns": _clip(_concerns(ledger, window)),
        "journal": _clip(_journal(ledger, window)),
        "conversations": _clip(_conversations(ledger, window)),
    }


# --- the summary (the list) ---------------------------------------------------------------------


def summary(changes: dict[str, Any]) -> list[dict[str, Any]]:
    """The short, plain lines of a dream card. What is zero does not appear.

    ``tone`` is ``good`` (something grew), ``warn`` (something weakened or left) or ``info``."""
    if not changes.get("available"):
        return []
    out: list[dict[str, Any]] = []

    def add(key: str, count: int, text: str, tone: str = "good") -> None:
        if count:
            out.append({"key": key, "count": count, "text": text, "tone": tone})

    n = changes["facts"]["total"]
    add("facts", n, f"+{n} {plural(n, 'fato novo', 'fatos novos')}")
    n = changes["refined"]["total"]
    add("refined", n, f"+{n} {plural(n, 'memória refinada', 'memórias refinadas')}")
    n = changes["beliefs_new"]["total"]
    add("beliefs_new", n, f"+{n} {plural(n, 'crença nova', 'crenças novas')}")
    moved = Counter(r["direction"] for r in changes["beliefs_moved"]["items"])
    for direction, one, many, tone in (
        ("reforçada", "crença reforçada", "crenças reforçadas", "good"),
        ("enfraquecida", "crença enfraquecida", "crenças enfraquecidas", "warn"),
        ("aposentada", "crença aposentada", "crenças aposentadas", "warn"),
        ("substituída", "crença substituída", "crenças substituídas", "info"),
    ):
        count = moved[direction]
        add(f"beliefs_{direction}", count, f"{count} {plural(count, one, many)}", tone)
    n = changes["affects"]["total"]
    add("affects", n, f"+{n} {plural(n, 'sentimento elaborado', 'sentimentos elaborados')}")
    n = changes["resolved"]["total"]
    add("resolved", n, f"{n} {plural(n, 'mágoa desfeita', 'mágoas desfeitas')}")
    for portrait in changes["portraits"]["items"]:
        whose = "seu" if portrait["layer"] == "user" else "dela"
        add(
            f"portrait_{portrait['layer']}",
            1,
            f"retrato {whose} atualizado (v{portrait['version']})",
            "info",
        )
    persona = changes["persona"]
    if persona is not None:
        moved_traits = len(persona["traits"])
        text = f"personalidade na v{persona['to_version']}"
        if moved_traits:
            text += f" ({moved_traits} {plural(moved_traits, 'traço mexeu', 'traços mexeram')})"
        add("persona", 1, text, "info")
    n = changes["concerns"]["total"]
    add("concerns", n, f"{n} {plural(n, 'preocupação ajustada', 'preocupações ajustadas')}", "info")
    return out
