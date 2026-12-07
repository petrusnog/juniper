"""Categories of beliefs: one level per layer, reuse first, no explosion (ADR-039, section 4).

The model only *chooses*: an existing category, or a proposal for a new one. The code decides:

1. **Reuse first.** ``offer`` shows the names of the layer and the ones closest to the text.
2. **A new one passes gates**, all in code: different from every existing one, the layer under its
   cap, a one-line definition, and at most ``max_new_per_night`` per layer per night. If it fails,
   the closest existing category is used and ``category_forced`` is logged.
3. **A new one is provisional.** Without ``provisional_min`` live beliefs in ``provisional_days``,
   ``consolidate`` merges its beliefs into the closest category and removes it.
4. **Consolidation:** categories with nearly the same centroid are merged, and a category with too
   many beliefs is flagged.
5. The centroid is the running mean of the embeddings of the members, kept here.

Nothing here calls an LLM.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from brain.config import V2CategorySettings, settings
from brain.eventlog import event_log
from brain.memory.embeddings import EmbeddingProvider
from brain.memory.v2.models import (
    LAYERS,
    MAX_CATEGORY_CHARS,
    Belief,
    Category,
    layer_of,
    utcnow,
)
from brain.memory.v2.store import V2Data
from brain.memory.vector import cosine_scores

LIVE = ("candidate", "active", "revised")
DECISIONS = "decisões"
FALLBACK = "geral"


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def clean_name(raw: object) -> str:
    """A category name: one short line, lower case; "" if it is not usable."""
    if not isinstance(raw, str):
        return ""
    name = " ".join(raw.strip().lower().split())
    return name if 0 < len(name) <= MAX_CATEGORY_CHARS else ""


@dataclass
class Offer:
    """What the model is shown about the categories of one layer."""

    layer: str
    names: list[str] = field(default_factory=list)
    nearest: list[str] = field(default_factory=list)
    full: bool = False  # the layer is at its cap: only existing categories may be chosen

    def text(self, definitions: dict[str, str] | None = None) -> str:
        defs = definitions or {}
        listing = ", ".join(f"{n} ({defs[n]})" if defs.get(n) else n for n in self.names)
        lines = [f"[{self.layer}] categorias: {listing or '(nenhuma ainda)'}"]
        if self.nearest:
            lines.append(
                f"[{self.layer}] mais próximas do assunto de hoje: {', '.join(self.nearest)}"
            )
        if self.full:
            lines.append(f"[{self.layer}] a camada está cheia: escolha uma das existentes")
        return "\n".join(lines)


@dataclass
class Assignment:
    category: str
    created: bool = False
    forced: bool = False
    reason: str = ""


@dataclass
class ConsolidationReport:
    merged: list[tuple[str, str]] = field(default_factory=list)  # (removed, kept)
    confirmed: list[str] = field(default_factory=list)  # provisional ones that earned their place
    large: list[str] = field(default_factory=list)
    moved: int = 0


class CategoryBook:
    def __init__(
        self,
        data: V2Data,
        embedder: EmbeddingProvider | None = None,
        config: V2CategorySettings | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.data = data
        self.embedder = embedder
        self.config = config if config is not None else settings.memory.v2.beliefs.categories
        self.clock = clock
        self._new_tonight: dict[str, int] = {}

    # --- reading ------------------------------------------------------------------------------

    def of_layer(self, layer: str) -> list[Category]:
        return sorted(self.data.categories.list({"layer": layer}), key=lambda c: c.name)

    def get(self, layer: str, name: str) -> Category | None:
        return self.data.categories.get(f"{layer}:{name}")

    def count(self, layer: str) -> int:
        return self.data.categories.count({"layer": layer})

    def live_members(self, layer: str, name: str) -> list[Belief]:
        return [
            b
            for b in self.data.beliefs.list({"status": {"$in": list(LIVE)}})
            if layer_of(b.about) == layer and b.category == name
        ]

    def _embed(self, text: str) -> tuple[list[float], str]:
        if self.embedder is None or not text.strip():
            return [], ""
        return self.embedder.embed(text, "passage"), self.embedder.model_id

    def _ranked(self, layer: str, vector: list[float], model: str) -> list[tuple[Category, float]]:
        usable = [
            c
            for c in self.of_layer(layer)
            if c.centroid and c.embedding_model == model and len(c.centroid) == len(vector)
        ]
        if not usable or not vector:
            return []
        scores = cosine_scores(vector, [c.centroid for c in usable])
        order = sorted(range(len(usable)), key=lambda k: (-float(scores[k]), usable[k].name))
        return [(usable[k], float(scores[k])) for k in order]

    def nearest(self, layer: str, text: str, limit: int | None = None) -> list[Category]:
        vector, model = self._embed(text)
        ranked = self._ranked(layer, vector, model)
        return [c for c, _ in ranked[: limit or self.config.neighbors]]

    def offer(self, layer: str, material: str = "") -> Offer:
        """The names of the layer and the ones closest to ``material`` (the day's text)."""
        cats = self.of_layer(layer)
        return Offer(
            layer,
            names=[c.name for c in cats],
            nearest=[c.name for c in self.nearest(layer, material)] if material else [],
            full=len(cats) >= self.config.cap(layer),
        )

    def definitions(self, layer: str) -> dict[str, str]:
        return {c.name: c.definition for c in self.of_layer(layer)}

    # --- assigning ----------------------------------------------------------------------------

    def assign(
        self, layer: str, statement: str, proposed: object, definition: object = ""
    ) -> Assignment:
        """The category for a belief about ``layer``: ``proposed`` if it exists, or if it is new
        and passes every gate, else the closest existing one (``forced``).

        Members are not counted here: call ``place`` once the belief is saved.
        """
        if layer not in LAYERS:
            raise ValueError(f"camada desconhecida: {layer!r}")
        name = clean_name(proposed)
        existing = {_plain(c.name): c for c in self.of_layer(layer)}
        if name and _plain(name) in existing:
            return Assignment(existing[_plain(name)].name)
        vector, model = self._embed(statement)
        reason = self._gate(layer, name, definition, vector, model, existing)
        if reason is None:
            return self._create(layer, name, str(definition), vector, model)
        return self._forced(layer, name, vector, model, existing, reason)

    def _gate(
        self,
        layer: str,
        name: str,
        definition: object,
        vector: list[float],
        model: str,
        existing: dict[str, Category],
    ) -> str | None:
        cfg = self.config
        if not name:
            return "sem_nome"
        if not isinstance(definition, str) or not definition.strip():
            return "sem_definicao"
        if "\n" in definition.strip() or len(definition.strip()) > cfg.definition_chars:
            return "definicao_longa"
        if len(existing) >= cfg.cap(layer):
            return "teto"
        if self._new_tonight.get(layer, 0) >= cfg.max_new_per_night:
            return "limite_noite"
        ranked = self._ranked(layer, vector, model)
        if ranked and ranked[0][1] >= cfg.new_similarity:
            return "parecida"
        return None

    def _create(
        self, layer: str, name: str, definition: str, vector: list[float], model: str
    ) -> Assignment:
        now = self.clock()
        category = Category(
            layer=layer,
            name=name,
            definition=" ".join(definition.split()),
            centroid=list(vector),
            centroid_n=1 if vector else 0,
            embedding_model=model,
            provisional=True,
            created_at=now,
            updated_at=now,
        )
        self.data.categories.save(category)
        self._new_tonight[layer] = self._new_tonight.get(layer, 0) + 1
        return Assignment(name, created=True)

    def _forced(
        self,
        layer: str,
        proposed: str,
        vector: list[float],
        model: str,
        existing: dict[str, Category],
        reason: str,
    ) -> Assignment:
        ranked = self._ranked(layer, vector, model)
        if ranked:
            chosen = ranked[0][0].name
        elif existing:
            chosen = sorted(c.name for c in existing.values())[0]
        else:  # an empty layer needs a first home
            fallback = self._create(layer, FALLBACK, "Crenças ainda sem assunto próprio", [], "")
            self.data.categories.update(f"{layer}:{FALLBACK}", provisional=False)
            chosen = FALLBACK
            event_log.log(
                "category_forced", layer=layer, proposed=proposed, assigned=chosen, reason=reason
            )
            return Assignment(chosen, created=fallback.created, forced=True, reason=reason)
        event_log.log(
            "category_forced", layer=layer, proposed=proposed, assigned=chosen, reason=reason
        )
        return Assignment(chosen, forced=True, reason=reason)

    def ensure_fixed(self, layer: str, name: str, definition: str) -> Category:
        """A category that is part of the design (decisions): never provisional, never gated."""
        category = self.get(layer, name)
        if category is None:
            now = self.clock()
            category = Category(
                layer, name, definition, provisional=False, created_at=now, updated_at=now
            )
            self.data.categories.save(category)
        return category

    def place(self, belief: Belief) -> None:
        """Count ``belief`` in its category: the centroid moves toward its embedding."""
        layer = layer_of(belief.about)
        category = self.get(layer, belief.category)
        if category is None or not belief.embedding:
            return
        if (
            category.centroid
            and category.embedding_model == belief.embedding_model
            and len(category.centroid) == len(belief.embedding)
        ):
            n = category.centroid_n
            category.centroid = [
                (c * n + x) / (n + 1)
                for c, x in zip(category.centroid, belief.embedding, strict=True)
            ]
            category.centroid_n = n + 1
        elif not category.centroid:
            category.centroid = list(belief.embedding)
            category.centroid_n = 1
            category.embedding_model = belief.embedding_model
        else:
            return
        category.updated_at = self.clock()
        self.data.categories.save(category)

    def start_night(self) -> None:
        self._new_tonight = {}

    # --- consolidation ------------------------------------------------------------------------

    def consolidate(self) -> ConsolidationReport:
        """The nightly pass: provisional categories that did not earn their place are merged into
        the closest one, near-twins are merged, and a big category is flagged."""
        report = ConsolidationReport()
        now = self.clock()
        for layer in LAYERS:
            self._provisional(layer, now, report)
            self._merge_twins(layer, report)
            for category in self.of_layer(layer):
                if len(self.live_members(layer, category.name)) > self.config.large:
                    report.large.append(category.id)
        if report.merged or report.large:
            event_log.log(
                "category_consolidation",
                merged=[f"{a}->{b}" for a, b in report.merged],
                large=report.large,
            )
        return report

    def _provisional(self, layer: str, now: datetime, report: ConsolidationReport) -> None:
        cfg = self.config
        for category in self.of_layer(layer):
            if not category.provisional:
                continue
            alive = len(self.live_members(layer, category.name))
            if alive >= cfg.provisional_min:
                self.data.categories.update(category.id, provisional=False)
                report.confirmed.append(category.id)
            elif now - category.created_at >= timedelta(days=cfg.provisional_days):
                target = self._closest_other(layer, category)
                if target is not None:
                    self._absorb(layer, category, target, report)

    def _merge_twins(self, layer: str, report: ConsolidationReport) -> None:
        cats = [c for c in self.of_layer(layer) if c.centroid]
        done: set[str] = set()
        for index, first in enumerate(cats):
            if first.id in done:
                continue
            for second in cats[index + 1 :]:
                if second.id in done or second.embedding_model != first.embedding_model:
                    continue
                if len(second.centroid) != len(first.centroid):
                    continue
                score = float(cosine_scores(first.centroid, [second.centroid])[0])
                if score < self.config.merge_similarity:
                    continue
                keep, drop = self._bigger(layer, first, second)
                if keep.name == DECISIONS or drop.name == DECISIONS:
                    continue  # a fixed category is never merged away
                self._absorb(layer, drop, keep, report)
                done.add(drop.id)

    def _bigger(self, layer: str, a: Category, b: Category) -> tuple[Category, Category]:
        size_a = len(self.live_members(layer, a.name))
        size_b = len(self.live_members(layer, b.name))
        return (
            (a, b)
            if (size_a, not a.provisional, a.name) >= (size_b, not b.provisional, b.name)
            else (b, a)
        )

    def _closest_other(self, layer: str, category: Category) -> Category | None:
        others = [c for c in self.of_layer(layer) if c.id != category.id]
        if not others:
            return None
        if category.centroid:
            ranked = [
                (c, float(cosine_scores(category.centroid, [c.centroid])[0]))
                for c in others
                if c.centroid
                and c.embedding_model == category.embedding_model
                and len(c.centroid) == len(category.centroid)
            ]
            if ranked:
                return max(ranked, key=lambda item: (item[1], item[0].name))[0]
        return max(others, key=lambda c: (len(self.live_members(layer, c.name)), c.name))

    def _absorb(
        self, layer: str, drop: Category, keep: Category, report: ConsolidationReport
    ) -> None:
        for belief in self.data.beliefs.list():
            if layer_of(belief.about) == layer and belief.category == drop.name:
                self.data.beliefs.update(belief.id, category=keep.name)
                report.moved += 1
        total = keep.centroid_n + drop.centroid_n
        if (
            total
            and keep.centroid
            and drop.centroid
            and keep.embedding_model == drop.embedding_model
            and len(keep.centroid) == len(drop.centroid)
        ):
            keep.centroid = [
                (a * keep.centroid_n + b * drop.centroid_n) / total
                for a, b in zip(keep.centroid, drop.centroid, strict=True)
            ]
            keep.centroid_n = total
            keep.updated_at = self.clock()
            self.data.categories.save(keep)
        self.data.categories.delete(drop.id)
        report.merged.append((drop.id, keep.id))

    def summary(self, layer: str) -> list[dict[str, Any]]:
        """The categories of a layer with how many live beliefs each has (dashboard and CLI)."""
        return [
            {
                "name": c.name,
                "definition": c.definition,
                "provisional": c.provisional,
                "beliefs": len(self.live_members(layer, c.name)),
            }
            for c in self.of_layer(layer)
        ]
