"""The book of beliefs: hypotheses with confidence computed from evidence, about the user, one of
his decisions, herself or the world (ADR-030).

``BeliefBook`` is the one place that creates, reinforces, confirms, denies, reviews and retires
beliefs, over a ``V2Data``. The LLM may *propose* (the nightly reflection, T-105); every number
and every status change comes from ``confidence.py``. Nothing here calls an LLM.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from brain.config import V2BeliefSettings, settings
from brain.memory.embeddings import EmbeddingProvider
from brain.memory.v2 import confidence as conf
from brain.memory.v2 import intensity as weight
from brain.memory.v2.attributes import proposed
from brain.memory.v2.models import (
    Belief,
    BeliefPoint,
    Calibration,
    Evidence,
    V2DataError,
    layer_of,
    utcnow,
)
from brain.memory.v2.semantic import Hit, semantic_search
from brain.memory.v2.store import V2Data

# A new hypothesis this close to a live belief of the same subject is evidence for that belief.
DUPLICATE_SIMILARITY = 0.9
LIVE = ("candidate", "active", "revised")
HELD = ("active", "revised")
# A curve point is only added when the confidence moved at least this much.
POINT_EPSILON = 1e-4


@dataclass
class ReviewReport:
    """What a review (the nightly decay) did."""

    reviewed: int = 0
    formed: list[str] = field(default_factory=list)  # candidates that became beliefs
    retired: list[str] = field(default_factory=list)  # wrong or faded


class BeliefBook:
    def __init__(
        self,
        data: V2Data,
        embedder: EmbeddingProvider | None = None,
        config: V2BeliefSettings | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.data = data
        self.embedder = embedder
        self.config = config if config is not None else settings.memory.v2.beliefs
        self.clock = clock

    # --- creating and reinforcing -------------------------------------------------------------

    def create(
        self,
        statement: str,
        topic: str,
        evidence: Evidence,
        *,
        about: str = "user",
        origin: str = "night",
        merge: bool = True,
        attributes: dict[str, Any] | None = None,
    ) -> tuple[Belief, bool]:
        """A new hypothesis backed by ``evidence`` (``(belief, created)``).

        If a live belief about the same subject already says nearly the same, the evidence goes to
        that one instead and ``created`` is False. A new belief starts from a prior that is more
        skeptical on topics she has been wrong about. ``attributes`` is what the model proposed
        (valence, category, depth, volatility): it is checked, and anything else in it is ignored.
        """
        extra = proposed(attributes or {}, about)
        vector: list[float] = []
        model = ""
        if self.embedder is not None:
            vector = self.embedder.embed(statement, "passage")
            model = self.embedder.model_id
            twin = self._twin(vector, model, about) if merge else None
            if twin is not None:
                self.add_evidence(twin.id, evidence)
                return self.data.beliefs.get(twin.id) or twin, False
        calibration = self.calibration(topic)
        prior_alpha, prior_beta = conf.prior_for(calibration.hits, calibration.misses)
        now = self.clock()
        belief = Belief(
            statement=statement,
            about=about,
            topic=topic,
            alpha=prior_alpha,
            beta=prior_beta,
            prior_alpha=prior_alpha,
            prior_beta=prior_beta,
            origin=origin,
            embedding=vector,
            embedding_model=model,
            created_at=now,
            last_reviewed_at=now,
            updated_at=now,
        )
        for name, value in extra.items():
            setattr(belief, name, value)
        conf.apply_evidence(belief, evidence, self.config.surprise)
        belief.status = conf.next_status(belief, self.config)
        belief.intensity = weight.intensity_at(belief, now, self.config.intensity)
        self.data.beliefs.save(belief)
        self._point(belief, "created")
        return belief, True

    def add_evidence(self, belief_id: str, evidence: Evidence) -> Belief | None:
        """Count ``evidence`` for or against a belief (a repeated reference counts once)."""
        belief = self.data.beliefs.get(belief_id)
        if belief is None:
            return None
        before = belief.status
        if conf.apply_evidence(belief, evidence, self.config.surprise):
            self._settle(belief, before)
        return belief

    def add_source(self, belief_id: str, domain: str, *, supports: bool = True) -> Belief | None:
        """A web source (one per domain) says it, or says the opposite (ADR-030, section 8)."""
        kind = "source" if supports else "source_contradiction"
        return self.add_evidence(belief_id, Evidence(kind, domain=domain, at=self.clock()))

    def add_self_observation(self, belief_id: str, ref: str) -> Belief | None:
        """A series of her own history (``affect:<id>``, ``persona:v<n>``...) says it."""
        return self.add_evidence(belief_id, Evidence("self_observation", ref=ref, at=self.clock()))

    def confirm(
        self, belief_id: str, session_id: str | None = None, turn: int | None = None
    ) -> Belief | None:
        """The user confirmed the hypothesis when she asked."""
        belief = self.add_evidence(
            belief_id, Evidence("confirmation", session_id, turn, at=self.clock())
        )
        if belief is not None:
            self._outcome(belief.topic, hit=True)
        return belief

    # --- the V4 attributes (ADR-039, section 3) ------------------------------------------------

    def set_attributes(self, belief_id: str, proposal: dict[str, Any]) -> Belief | None:
        """Apply what the model proposed (valence, category, depth, volatility). The values are
        checked first and the whole proposal is refused if one is wrong (``V2DataError``)."""
        belief = self.data.beliefs.get(belief_id)
        if belief is None:
            return None
        for name, value in proposed(proposal, belief.about).items():
            setattr(belief, name, value)
        self._persist(belief)
        return belief

    def activate(self, belief_id: str) -> Belief | None:
        """The conversation touched the belief: its activation rises and so does its intensity."""
        belief = self.data.beliefs.get(belief_id)
        if belief is None:
            return None
        now = self.clock()
        belief.activation = weight.activated(belief, now, self.config.intensity)
        belief.activated_at = now
        self._persist(belief)
        return belief

    def set_signals(
        self, belief_id: str, *, charge: float | None = None, centrality: float | None = None
    ) -> Belief | None:
        """The emotional charge linked to the belief and its centrality, both computed by code
        elsewhere (0 to 1)."""
        belief = self.data.beliefs.get(belief_id)
        if belief is None:
            return None
        for name, value in (("charge", charge), ("centrality", centrality)):
            if value is None:
                continue
            if not 0.0 <= value <= 1.0:
                raise V2DataError(f"{name} fora de 0 a 1: {value!r}")
            setattr(belief, name, float(value))
        self._persist(belief)
        return belief

    def supersede(self, old_id: str, new_id: str, reason: str = "") -> Belief | None:
        """``new_id`` replaced ``old_id``: the old one is kept, retired and pointing at it, with
        when and why (the history shows when the picture changed)."""
        old = self.data.beliefs.get(old_id)
        if old is None or self.data.beliefs.get(new_id) is None or old_id == new_id:
            return None
        old.superseded_by = new_id
        old.superseded_at = self.clock()
        old.superseded_reason = " ".join(reason.split())[:300]
        old.status = "retired"
        self._persist(old)
        self._point(old, f"superseded:{new_id}")
        return old

    def challenge(self, old_id: str, new_id: str, evidence: list[Evidence]) -> bool:
        """A new belief contradicts a well held one: the old loses certainty (the evidence goes
        against it) and the new one is put on trial to replace it (``replaces``). The old is only
        retired by ``settle_supersessions`` once the new one is firm."""
        old = self.data.beliefs.get(old_id)
        new = self.data.beliefs.get(new_id)
        if old is None or new is None or old.status not in HELD or old_id == new_id:
            return False
        if layer_of(old.about) != layer_of(new.about):
            return False
        for item in evidence:
            self.add_evidence(old_id, item)
        new.replaces = old_id
        self._persist(new)
        return True

    def settle_supersessions(self) -> list[tuple[str, str]]:
        """The nightly step: a trial ends when the new belief is held (the old one is superseded)
        or when it is retired or the old one is gone (the trial is dropped)."""
        done: list[tuple[str, str]] = []
        for new in self.data.beliefs.list():
            if new.replaces is None:
                continue
            old_id, new.replaces = new.replaces, None
            old = self.data.beliefs.get(old_id)
            if new.status in HELD and old is not None and old.status != "retired":
                self._persist(new)
                why = (
                    f"a nova crença se firmou ({len(new.evidence_for)} evidência(s)) enquanto "
                    f"a antiga perdia certeza ({len(old.evidence_against)} contra)"
                )
                if self.supersede(old_id, new.id, why) is not None:
                    done.append((old_id, new.id))
            elif new.status == "candidate":
                new.replaces = old_id  # still on trial
                continue
            else:
                self._persist(new)
        return done

    def expire(self, belief_id: str) -> Belief | None:
        """What went stale (a piece of news nobody renewed) leaves, with a point in its curve."""
        belief = self.data.beliefs.get(belief_id)
        if belief is None:
            return None
        belief.status = "retired"
        self._persist(belief)
        self._point(belief, "expired")
        return belief

    def intensity_of(self, belief: Belief) -> float:
        """How much the belief weighs today (the stored value is only the last snapshot)."""
        return weight.intensity_at(belief, self.clock(), self.config.intensity)

    def note_hit(self, topic: str) -> None:
        """Count a hit for ``topic``: she proposed something and the user agreed."""
        self._outcome(topic, hit=True)

    def deny(
        self, belief_id: str, session_id: str | None = None, turn: int | None = None
    ) -> Belief | None:
        """The user denied it: retired, and a miss on this topic."""
        return self.add_evidence(belief_id, Evidence("denial", session_id, turn, at=self.clock()))

    # --- the nightly review -------------------------------------------------------------------

    def review_all(self) -> ReviewReport:
        """Decay every live belief toward uncertainty, form the ones that earned it, retire the
        wrong and the faded."""
        report = ReviewReport()
        now = self.clock()
        for belief in self.data.beliefs.list({"status": {"$in": list(LIVE)}}):
            before = belief.status
            conf.review(belief, now, self.config)
            report.reviewed += 1
            if before == "candidate" and belief.status == "active":
                report.formed.append(belief.id)
            if belief.status == "retired":
                report.retired.append(belief.id)
            self._persist(belief)
            self._point(belief, "decay")
        return report

    # --- reading ------------------------------------------------------------------------------

    def get(self, belief_id: str) -> Belief | None:
        return self.data.beliefs.get(belief_id)

    def held(self) -> list[Belief]:
        """The beliefs she holds (active or revised), newest first."""
        return self.data.beliefs.list({"status": {"$in": list(HELD)}}, [("created_at", -1)])

    def coverage(self) -> dict[str, Any]:
        """How many held beliefs the vector search can see: those embedded by the current model.

        A belief with no vector, or with one from another embedding model, is skipped by the search
        without a word; this is the count that tells the difference between "nothing was close"
        and "nothing could be compared"."""
        held = self.held()
        model = self.embedder.model_id if self.embedder is not None else None
        usable = [b for b in held if b.embedding and (model is None or b.embedding_model == model)]
        return {
            "model": model,
            "held": len(held),
            "with_vector": len(usable),
            "without_vector": sum(1 for b in held if not b.embedding),
            "other_model": 0
            if model is None
            else sum(1 for b in held if b.embedding and b.embedding_model != model),
        }

    def firmest(self, limit: int, about: str | None = None) -> list[Belief]:
        """The held beliefs she is surest about ("tenho bastante certeza"), firmest first,
        optionally of one layer (``user``, ``self``, ``world``...)."""
        sure = [
            b
            for b in self.held()
            if self.words(b) == conf.WORD_CERTEZA and (about is None or b.about == about)
        ]
        sure.sort(key=lambda b: (-self.confidence_of(b), -b.n, b.id))
        return sure[:limit]

    def candidates(self) -> list[Belief]:
        return self.data.beliefs.list({"status": "candidate"}, [("created_at", -1)])

    def search(
        self, vector: list[float], top_k: int = 3, threshold: float = 0.5
    ) -> list[Hit[Belief]]:
        """Held beliefs closest in meaning to ``vector`` (needs an embedder for the model id)."""
        if self.embedder is None:
            return []
        return semantic_search(
            self.held(), vector, model=self.embedder.model_id, top_k=top_k, threshold=threshold
        )

    def words(self, belief: Belief) -> str:
        """ "talvez", "acho que" or "tenho bastante certeza" for this belief."""
        sources = conf.distinct_sources(belief.evidence_for)
        return conf.band(
            conf.confidence(belief.alpha, belief.beta), belief.n, sources, belief.about
        )

    def history(self, belief_id: str) -> list[BeliefPoint]:
        """The curve of one belief's confidence, oldest first."""
        return self.data.belief_history.list({"belief_id": belief_id}, [("at", 1)])

    def confidence_of(self, belief: Belief) -> float:
        return conf.confidence(belief.alpha, belief.beta)

    def forget(self, belief_id: str) -> bool:
        """Delete a belief and its confidence curve. What mentions it (a tension, a trial to
        replace it) is already read as "gone" wherever it is used, so nothing else is rewritten."""
        removed = self.data.beliefs.delete(belief_id)
        if removed:
            self.data.belief_history.delete_where({"belief_id": belief_id})
        return removed

    # --- metacognition ------------------------------------------------------------------------

    def calibration(self, topic: str) -> Calibration:
        return self.data.calibration.get(topic) or Calibration(topic)

    def _outcome(self, topic: str, hit: bool) -> None:
        record = self.calibration(topic)
        if hit:
            record.hits += 1.0
        else:
            record.misses += 1.0
        record.updated_at = self.clock()
        self.data.calibration.save(record)

    # --- internals ----------------------------------------------------------------------------

    def _twin(self, vector: list[float], model: str, about: str) -> Belief | None:
        live = [
            b for b in self.data.beliefs.list({"status": {"$in": list(LIVE)}}) if b.about == about
        ]
        hits = semantic_search(live, vector, model=model, top_k=1, threshold=DUPLICATE_SIMILARITY)
        return hits[0].item if hits else None

    def _settle(self, belief: Belief, before: str) -> None:
        """New status after new evidence; a belief she HELD that turns out wrong is a miss."""
        belief.status = conf.next_status(belief, self.config)
        self._point(belief, "evidence")
        if belief.status == "retired" and before in HELD:
            wrong = belief.user_confirmed == "denied" or (
                conf.confidence(belief.alpha, belief.beta) < conf.RETIRE_BELOW
            )
            if wrong:
                self._outcome(belief.topic, hit=False)
        self._persist(belief)

    def _point(self, belief: Belief, cause: str) -> None:
        """Add a point to the confidence curve when it moved (the first one always counts)."""
        value = conf.confidence(belief.alpha, belief.beta)
        last = self.data.belief_history.list({"belief_id": belief.id}, [("at", -1)], limit=1)
        if (
            last
            and abs(last[0].confidence - value) < POINT_EPSILON
            and last[0].status == belief.status
        ):
            return
        self.data.belief_history.save(
            BeliefPoint(belief.id, value, belief.n, belief.status, cause, at=self.clock())
        )

    def _persist(self, belief: Belief) -> None:
        belief.updated_at = self.clock()
        belief.intensity = weight.intensity_at(belief, belief.updated_at, self.config.intensity)
        self.data.beliefs.save(belief)
