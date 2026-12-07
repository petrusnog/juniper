"""The migration to the Memória V4 (ADR-039, section 10): ``juniper memory v4-migrate``.

No model call: everything here is code over data that already exists. By default it only **plans**
(a dry run that writes nothing); ``apply`` writes. The deploy never runs it.

- The free ``topic`` becomes a **category** by clustering the embeddings the beliefs already carry:
  the seeds are the topics with ``SEED_MIN`` or more beliefs (at most the cap of the layer), the
  rest goes to the closest seed. His decisions go to the fixed category «decisões».
- Valence and intensity start neutral and are filled in when the dream revisits the belief: there is
  no bulk fill.
- The template beliefs about her («Gosto de…», «Tenho andado mais…», and the ones from the old
  study) are **retired**, not deleted.
- World beliefs born from a study note **inherit its volatility** before the note goes.
- The study (interests and notes) is only removed with ``drop_study``, after an export that was
  written and read back, and with the owner's confirmation (asked by the command).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from brain.config import V2CategorySettings, settings
from brain.memory.v2.categories import DECISIONS, FALLBACK, clean_name
from brain.memory.v2.export import export_study
from brain.memory.v2.models import Belief, Category, layer_of
from brain.memory.v2.store import V2Data
from brain.memory.vector import cosine_scores

SEED_MIN = 3
RETIRE_REASON = "gabarito aposentado na Memória V4 (ADR-039)"
# What the old fixed templates wrote about her.
TEMPLATES = re.compile(
    r"^\s*(?:Tenho andado (?:com|mais|menos)\b|Gosto de\b|Não gosto de\b)", re.IGNORECASE
)


class MigrationError(Exception):
    """The migration refuses to go on (it says why, in Portuguese)."""


@dataclass
class CategoryPlan:
    layer: str
    name: str
    definition: str
    members: list[str] = field(default_factory=list)  # belief ids
    centroid: list[float] = field(default_factory=list)
    centroid_n: int = 0
    embedding_model: str = ""


@dataclass
class Plan:
    categories: list[CategoryPlan] = field(default_factory=list)
    retired: list[tuple[str, str]] = field(default_factory=list)  # (belief id, statement)
    volatility: dict[str, str] = field(default_factory=dict)  # belief id -> volatility
    study: dict[str, int] = field(default_factory=dict)
    already: int = 0  # beliefs that already had a category

    @property
    def assigned(self) -> int:
        return sum(len(c.members) for c in self.categories)

    def text(self) -> list[str]:
        lines = []
        for layer in ("user", "self", "world"):
            mine = [c for c in self.categories if c.layer == layer]
            if mine:
                lines.append(f"[{layer}] {len(mine)} categoria(s):")
                lines += [f"    {c.name}: {len(c.members)} crença(s)" for c in mine]
        lines.append(f"{self.assigned} crença(s) ganhariam categoria ({self.already} já tinham).")
        lines.append(f"{len(self.retired)} crença(s) de gabarito seriam aposentadas.")
        lines.append(f"{len(self.volatility)} crença(s) do mundo herdariam a volatilidade da nota.")
        lines.append(
            f"Estudo: {self.study.get('interests', 0)} tema(s) e {self.study.get('notes', 0)} "
            "nota(s) (só saem com --drop-study)."
        )
        return lines


def is_template(belief: Belief) -> bool:
    """A belief about her written by the old fixed templates (all of its evidence is her own
    history, none is a turn)."""
    return (
        belief.about == "self"
        and TEMPLATES.match(belief.statement) is not None
        and bool(belief.evidence_for)
        and all(e.kind == "self_observation" for e in belief.evidence_for)
    )


def plan(data: V2Data, config: V2CategorySettings | None = None) -> Plan:
    """What the migration would do. Reads only."""
    cfg = config if config is not None else settings.memory.v2.beliefs.categories
    result = Plan(
        study={"interests": data.interests.count(), "notes": data.notes.count()},
    )
    beliefs = data.beliefs.list()
    retired = {b.id for b in beliefs if b.status != "retired" and is_template(b)}
    result.retired = [(b.id, b.statement) for b in beliefs if b.id in retired]
    result.volatility = _volatility_from_notes(data, beliefs)
    pending: dict[str, list[Belief]] = {"user": [], "self": [], "world": []}
    for belief in beliefs:
        if belief.category:
            result.already += 1
        elif belief.id not in retired and belief.status != "retired":
            pending[layer_of(belief.about)].append(belief)
    for layer, items in pending.items():
        result.categories += _cluster(layer, items, cfg)
    return result


def _volatility_from_notes(data: V2Data, beliefs: list[Belief]) -> dict[str, str]:
    notes = {n.text: n for n in data.notes.list() if n.source == "web"}
    return {
        b.id: notes[b.statement].volatility
        for b in beliefs
        if b.about == "world" and b.volatility is None and b.statement in notes
    }


def _cluster(layer: str, items: list[Belief], cfg: V2CategorySettings) -> list[CategoryPlan]:
    """Topics with enough beliefs seed the categories; the rest follows the closest seed."""
    plans: dict[str, CategoryPlan] = {}
    rest = []
    for belief in items:
        if belief.about == "decision":
            plans.setdefault(
                DECISIONS, CategoryPlan(layer, DECISIONS, "Decisões que o Petrus tomou")
            ).members.append(belief.id)
        else:
            rest.append(belief)
    by_topic: dict[str, list[Belief]] = {}
    for belief in rest:
        by_topic.setdefault(clean_name(belief.topic) or FALLBACK, []).append(belief)
    room = max(cfg.cap(layer) - len(plans), 1)
    seeds = sorted(
        (t for t, members in by_topic.items() if len(members) >= SEED_MIN),
        key=lambda t: (-len(by_topic[t]), t),
    )[:room]
    if not seeds and by_topic:
        seeds = [FALLBACK]
        by_topic = {FALLBACK: rest}
    for topic in seeds:
        members = by_topic.pop(topic)
        plans[topic] = CategoryPlan(layer, topic, f"Migrada dos temas «{topic}»")
        _add(plans[topic], members)
    for _topic, members in sorted(by_topic.items()):
        target = _closest(plans, seeds, members) or plans[seeds[0]]
        _add(target, members)
    out = list(plans.values())
    for category in out:
        category.members = sorted(set(category.members))
    return out


def _add(category: CategoryPlan, members: list[Belief]) -> None:
    """Add members to a category and fold their embeddings into its running centroid."""
    category.members += [b.id for b in members]
    vectors = [b.embedding for b in members if b.embedding]
    models = {b.embedding_model for b in members if b.embedding}
    if not vectors or len(models) != 1:
        return
    model = models.pop()
    if category.embedding_model not in ("", model):
        return
    if category.centroid and len(category.centroid) != len(vectors[0]):
        return
    total = [0.0] * len(vectors[0])
    if category.centroid:
        total = [c * category.centroid_n for c in category.centroid]
    for vector in vectors:
        if len(vector) != len(total):
            continue
        total = [t + v for t, v in zip(total, vector, strict=True)]
        category.centroid_n += 1
    if category.centroid_n:
        category.centroid = [t / category.centroid_n for t in total]
        category.embedding_model = model


def _closest(
    plans: dict[str, CategoryPlan], seeds: list[str], members: list[Belief]
) -> CategoryPlan | None:
    vectors = [b.embedding for b in members if b.embedding]
    models = {b.embedding_model for b in members if b.embedding}
    if not vectors or len(models) != 1:
        return None
    model = models.pop()
    mean = [sum(col) / len(vectors) for col in zip(*vectors, strict=True)]
    best: tuple[float, CategoryPlan] | None = None
    for name in seeds:
        seed = plans[name]
        if seed.embedding_model != model or len(seed.centroid) != len(mean):
            continue
        score = float(cosine_scores(mean, [seed.centroid])[0])
        if best is None or score > best[0]:
            best = (score, seed)
    return best[1] if best else None


def apply(data: V2Data, migration: Plan, now: datetime) -> dict[str, int]:
    """Write the plan. Idempotent: what is already done is left alone."""
    done = {"categories": 0, "beliefs": 0, "retired": 0, "volatility": 0}
    for item in migration.categories:
        if data.categories.get(f"{item.layer}:{item.name}") is None:
            data.categories.save(
                Category(
                    item.layer,
                    item.name,
                    item.definition,
                    list(item.centroid),
                    item.centroid_n,
                    item.embedding_model,
                    provisional=False,
                    created_at=now,
                    updated_at=now,
                )
            )
            done["categories"] += 1
        for belief_id in item.members:
            belief = data.beliefs.get(belief_id)
            if belief is not None and not belief.category:
                data.beliefs.update(belief_id, category=item.name)
                done["beliefs"] += 1
    for belief_id, _ in migration.retired:
        belief = data.beliefs.get(belief_id)
        if belief is not None and belief.status != "retired":
            data.beliefs.update(
                belief_id,
                status="retired",
                superseded_at=now,
                superseded_reason=RETIRE_REASON,
            )
            done["retired"] += 1
    for belief_id, volatility in migration.volatility.items():
        belief = data.beliefs.get(belief_id)
        if belief is not None and belief.volatility is None:
            data.beliefs.update(belief_id, volatility=volatility)
            done["volatility"] += 1
    return done


def drop_study(data: V2Data, export: Path) -> dict[str, int]:
    """Remove interests and study notes, **only** after an export that was written and read back.

    ``export`` is written if it does not exist; an existing file must hold at least as many rows as
    the database. Raises ``MigrationError`` (and deletes nothing) otherwise.
    """
    interests, notes = data.interests.count(), data.notes.count()
    if not export.exists():
        export.parent.mkdir(parents=True, exist_ok=True)
        export.write_text(
            json.dumps(export_study(data), ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
    try:
        saved: Any = json.loads(export.read_text(encoding="utf-8"))
        have = (len(saved["interests"]), len(saved["study_notes"]))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise MigrationError(f"o arquivo de exportação não pôde ser lido: {exc}") from exc
    if have[0] < interests or have[1] < notes:
        raise MigrationError(
            f"a exportação tem {have[0]} tema(s) e {have[1]} nota(s), mas o banco tem "
            f"{interests} e {notes}: nada foi apagado"
        )
    return {
        "interests": data.interests.delete_where({}),
        "notes": data.notes.delete_where({}),
    }
