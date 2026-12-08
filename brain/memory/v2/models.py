"""Data of the Memória V2 layers (ADR-017): beliefs, interests, affects, concerns, persona.

Plain dataclasses with ``to_doc`` / ``from_doc``. A damaged document raises ``V2DataError`` from
``from_doc`` so listings can skip it without hiding the good ones. No database import here.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

# Collections (ADR-017, section 12). ``memories`` is the v1 collection (layer 1, the facts).
BELIEFS = "beliefs"
INTERESTS = "interests"
STUDY_NOTES = "study_notes"
AFFECTS = "affects"
CONCERNS = "concerns"
PERSONA_STATE = "persona_state"
PERSONA_HISTORY = "persona_history"
JOURNAL = "journal"
DREAM_RUNS = "dream_runs"
DREAM_WATERMARKS = "dream_watermarks"
TRANSCRIPT_TURNS = "transcript_turns"
CALIBRATION = "calibration"
BELIEF_HISTORY = "belief_history"
CATEGORIES = "categories"
PORTRAITS = "portraits"
CONSULTATIONS = "consultations"
PERSONA_ID = "current"

# What a belief is about (ADR-030, section 8): the user, one of his decisions, herself, the world.
BELIEF_ABOUT = ("user", "decision", "self", "world")
# ``candidate`` is a hypothesis still short of the minimum evidence (not a belief yet).
BELIEF_STATUSES = ("candidate", "active", "revised", "retired")
BELIEF_ORIGINS = ("night", "conversation")
USER_CONFIRMATIONS = ("confirmed", "denied")
# The five steps of a belief's valence (ADR-039, section 3): against ... in favour. The model
# proposes one of them; nothing in between is ever stored.
VALENCES = (-1.0, -0.5, 0.0, 0.5, 1.0)
# The rungs of the self-knowledge ladder (only for ``about == "self"``, ADR-039 section 7).
DEPTHS = (1, 2, 3)
MAX_CATEGORY_CHARS = 40
EVIDENCE_KINDS = (
    "observation",
    "explicit",
    "confirmation",
    "denial",
    "contradiction",
    "self_observation",  # a series of her own history (mood, states, interests)
    "source",  # a web source that says it (one per domain)
    "source_contradiction",  # a web source that says the opposite
)
UNCERTAINTIES = ("baixa", "média", "alta")  # how unsure the note is (alta = least reliable)
NOTE_KINDS = ("afirmacao", "pergunta")
NOTE_SOURCES = ("modelo", "documento", "web")
# How fast what a web note says goes stale (ADR-031): news in hours, current facts in days.
VOLATILITIES = ("noticia", "atual", "estavel")
STANCES = ("undecided", "like", "dislike", "mixed")
AFFECT_ABOUT = ("user", "self", "situation")
AFFECT_PERSISTENCE = ("emotion", "grievance")
AFFECT_ORIGINS = ("sonho", "conversa", "manual")  # the dream, the chat, or `juniper mood set`
JOURNAL_KINDS = ("dream", "study", "persona", "note")
RUN_STATUSES = ("running", "done", "partial", "failed")


class V2DataError(ValueError):
    """A V2 document or value is not valid (a damaged document, or a programming error)."""


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """``<prefix>_`` + UTC time + random suffix: sortable by creation time, unique enough."""
    return f"{prefix}_{utcnow():%Y%m%d%H%M%S}{secrets.token_hex(3)}"


def as_dt(value: Any) -> datetime:
    """A timezone-aware datetime from a stored value (naive means UTC)."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise V2DataError(f"data inválida: {value!r}") from exc
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    raise V2DataError(f"data inválida: {value!r}")


def _opt_dt(value: Any) -> datetime | None:
    return None if value is None else as_dt(value)


def _unit(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise V2DataError(f"{name} precisa ser um número") from exc
    if not 0.0 <= number <= 1.0:
        raise V2DataError(f"{name} fora de 0..1: {number}")
    return number


def _choice(value: Any, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise V2DataError(f"{name} inválido: {value!r} (use {allowed})")
    return str(value)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise V2DataError(f"{name} precisa ter texto")
    return value


def _vector(doc: Mapping[str, Any]) -> list[float]:
    raw = doc.get("embedding") or []
    try:
        return [float(x) for x in raw]
    except (TypeError, ValueError) as exc:
        raise V2DataError("vetor inválido") from exc


# --- evidence ---------------------------------------------------------------------------------


@dataclass
class Evidence:
    """A reference to what supports or contradicts something (never the text itself)."""

    kind: str
    session_id: str | None = None
    turn: int | None = None
    fact_id: str | None = None
    weight: float = 1.0
    at: datetime = field(default_factory=utcnow)
    domain: str | None = None  # a web source: the site that says it (one evidence per domain)
    ref: str | None = None  # her own history: "affect:<id>", "persona:v<n>", a note id...

    def to_doc(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "session_id": self.session_id,
            "turn": self.turn,
            "fact_id": self.fact_id,
            "weight": self.weight,
            "at": self.at,
            "domain": self.domain,
            "ref": self.ref,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Evidence:
        try:
            turn = doc.get("turn")
            return cls(
                kind=_choice(doc.get("kind"), EVIDENCE_KINDS, "evidência"),
                session_id=doc.get("session_id"),
                turn=None if turn is None else int(turn),
                fact_id=doc.get("fact_id"),
                weight=float(doc.get("weight", 1.0)),
                at=as_dt(doc["at"]),
                domain=doc.get("domain"),
                ref=doc.get("ref"),
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"evidência inválida: {exc}") from exc


def _evidence_list(raw: Any) -> list[Evidence]:
    return [Evidence.from_doc(e) for e in (raw or [])]


# --- Umwelt: beliefs and interests ------------------------------------------------------------


@dataclass
class BeliefPoint:
    """One point of a belief's confidence over time (ADR-030, section 8): the curve the dashboard
    draws, with what moved it."""

    belief_id: str
    confidence: float
    n: float
    status: str
    cause: str = ""  # the kind of evidence, "decay" or "created"
    id: str = field(default_factory=lambda: new_id("bpt"))
    at: datetime = field(default_factory=utcnow)

    def to_doc(self) -> dict[str, Any]:
        _text(self.belief_id, "belief_id")
        return {
            "_id": self.id,
            "belief_id": self.belief_id,
            "confidence": round(float(self.confidence), 6),
            "n": round(float(self.n), 6),
            "status": self.status,
            "cause": self.cause,
            "at": self.at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> BeliefPoint:
        try:
            return cls(
                belief_id=str(doc["belief_id"]),
                confidence=float(doc["confidence"]),
                n=float(doc.get("n", 0.0)),
                status=str(doc.get("status", "")),
                cause=str(doc.get("cause", "")),
                id=str(doc["_id"]),
                at=as_dt(doc["at"]),
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"ponto de crença corrompido: {exc}") from exc


@dataclass
class Belief:
    """A hypothesis in her own voice, with confidence computed from evidence (T-101)."""

    statement: str
    about: str = "user"
    topic: str = "geral"
    id: str = field(default_factory=lambda: new_id("bel"))
    evidence_for: list[Evidence] = field(default_factory=list)
    evidence_against: list[Evidence] = field(default_factory=list)
    alpha: float = 1.0
    beta: float = 1.0
    # The weak prior it started from (more skeptical on topics she tends to get wrong), so the
    # accumulated evidence is what came on top of it.
    prior_alpha: float = 1.0
    prior_beta: float = 1.0
    status: str = "candidate"
    origin: str = "night"
    user_confirmed: str | None = None
    embedding: list[float] = field(default_factory=list)
    embedding_model: str = ""
    created_at: datetime = field(default_factory=utcnow)
    last_reviewed_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    # Memória V4 (ADR-039, section 3). Every field has a neutral default, so a document written
    # before them loads unchanged.
    category: str = ""  # one level of grouping per layer; empty until it is categorised
    valence: float = 0.0  # one of VALENCES: against ... in favour
    depth: int | None = None  # self only: 1 observation, 2 pattern, 3 identity
    volatility: str | None = None  # world only: how fast what it says goes stale
    superseded_by: str | None = None  # the id of the belief that replaced it
    superseded_at: datetime | None = None  # when it was replaced
    superseded_reason: str = ""  # why, in a line written by the code
    # a new belief on trial to replace this one: the id of the old one (a pending link)
    replaces: str | None = None
    tensions: list[str] = field(default_factory=list)  # ids of beliefs of hers that oppose it
    # The inputs of ``intensity`` (all computed by code, never written by the model) and the
    # snapshot of the last computation. ``activated_at`` is when the conversation last touched it.
    activation: float = 0.0
    charge: float = 0.0  # the emotional charge linked to it
    centrality: float = 0.0  # how much of the rest leans on it
    intensity: float = 0.0
    activated_at: datetime | None = None

    @property
    def n(self) -> float:
        """Accumulated evidence: how much has been seen beyond the weak prior."""
        return self.alpha + self.beta - self.prior_alpha - self.prior_beta

    def validate(self) -> None:
        _text(self.statement, "statement")
        _choice(self.about, BELIEF_ABOUT, "about")
        _choice(self.status, BELIEF_STATUSES, "status")
        _choice(self.origin, BELIEF_ORIGINS, "origin")
        if self.user_confirmed is not None:
            _choice(self.user_confirmed, USER_CONFIRMATIONS, "user_confirmed")
        if min(self.alpha, self.beta, self.prior_alpha, self.prior_beta) <= 0:
            raise V2DataError("alpha, beta e os a priori precisam ser positivos")
        if len(self.category) > MAX_CATEGORY_CHARS or self.category != self.category.strip():
            raise V2DataError(f"category inválida: {self.category!r}")
        if self.valence not in VALENCES:
            raise V2DataError(f"valence inválida: {self.valence!r} (use {VALENCES})")
        for name in ("activation", "charge", "centrality", "intensity"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise V2DataError(f"{name} fora de 0 a 1: {getattr(self, name)!r}")
        if self.depth is not None:
            if self.about != "self":
                raise V2DataError("depth só vale para crenças sobre ela mesma")
            if self.depth not in DEPTHS:
                raise V2DataError(f"depth inválida: {self.depth!r} (use {DEPTHS})")
        if self.volatility is not None:
            if self.about != "world":
                raise V2DataError("volatility só vale para crenças sobre o mundo")
            _choice(self.volatility, VOLATILITIES, "volatility")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "statement": self.statement,
            "about": self.about,
            "topic": self.topic,
            "evidence_for": [e.to_doc() for e in self.evidence_for],
            "evidence_against": [e.to_doc() for e in self.evidence_against],
            "alpha": self.alpha,
            "beta": self.beta,
            "prior_alpha": self.prior_alpha,
            "prior_beta": self.prior_beta,
            "n": self.n,
            "status": self.status,
            "origin": self.origin,
            "user_confirmed": self.user_confirmed,
            "embedding": [float(x) for x in self.embedding],
            "embedding_model": self.embedding_model,
            "created_at": self.created_at,
            "last_reviewed_at": self.last_reviewed_at,
            "updated_at": self.updated_at,
            "category": self.category,
            "valence": self.valence,
            "depth": self.depth,
            "volatility": self.volatility,
            "superseded_by": self.superseded_by,
            "superseded_at": self.superseded_at,
            "superseded_reason": self.superseded_reason,
            "replaces": self.replaces,
            "tensions": list(self.tensions),
            "activation": round(self.activation, 6),
            "charge": round(self.charge, 6),
            "centrality": round(self.centrality, 6),
            "intensity": round(self.intensity, 6),
            "activated_at": self.activated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Belief:
        try:
            belief = cls(
                id=str(doc["_id"]),
                statement=doc["statement"],
                about=doc.get("about", "user"),
                topic=doc.get("topic", "geral"),
                evidence_for=_evidence_list(doc.get("evidence_for")),
                evidence_against=_evidence_list(doc.get("evidence_against")),
                alpha=float(doc.get("alpha", 1.0)),
                beta=float(doc.get("beta", 1.0)),
                prior_alpha=float(doc.get("prior_alpha", 1.0)),
                prior_beta=float(doc.get("prior_beta", 1.0)),
                status=doc.get("status", "candidate"),
                origin=doc.get("origin", "night"),
                user_confirmed=doc.get("user_confirmed"),
                embedding=_vector(doc),
                embedding_model=doc.get("embedding_model", ""),
                created_at=as_dt(doc["created_at"]),
                last_reviewed_at=as_dt(doc.get("last_reviewed_at", doc["created_at"])),
                updated_at=as_dt(doc.get("updated_at", doc["created_at"])),
                category=str(doc.get("category") or ""),
                valence=float(doc.get("valence", 0.0)),
                depth=None if doc.get("depth") is None else int(doc["depth"]),
                volatility=doc.get("volatility"),
                superseded_by=doc.get("superseded_by"),
                superseded_at=_opt_dt(doc.get("superseded_at")),
                superseded_reason=str(doc.get("superseded_reason") or ""),
                replaces=doc.get("replaces"),
                tensions=[str(x) for x in doc.get("tensions") or []],
                activation=float(doc.get("activation", 0.0)),
                charge=float(doc.get("charge", 0.0)),
                centrality=float(doc.get("centrality", 0.0)),
                intensity=float(doc.get("intensity", 0.0)),
                activated_at=None
                if doc.get("activated_at") is None
                else as_dt(doc["activated_at"]),
            )
            belief.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"crença corrompida ({doc.get('_id')}): {exc}") from exc
        return belief


@dataclass
class Interest:
    """A topic that interests her, and where she stands on it (T-113)."""

    topic: str
    id: str = field(default_factory=lambda: new_id("int"))
    intensity: float = 0.3
    stance: str = "undecided"
    alpha: float = 1.0
    beta: float = 1.0
    reasons: list[str] = field(default_factory=list)
    origin: Evidence | None = None
    experience: str = "reading"  # second-hand taste: she read about it, she did not live it
    exposures: int = 0
    level: int = 0  # study steps already taken (no ceiling); each night adds one
    last_studied_at: datetime | None = None
    faded_at: datetime | None = None  # the last time the lack of contact was accounted for
    embedding: list[float] = field(default_factory=list)
    embedding_model: str = ""
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    def validate(self) -> None:
        _text(self.topic, "topic")
        _unit(self.intensity, "intensity")
        _choice(self.stance, STANCES, "stance")
        if self.alpha <= 0 or self.beta <= 0:
            raise V2DataError("alpha e beta precisam ser positivos")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "topic": self.topic,
            "intensity": self.intensity,
            "stance": self.stance,
            "alpha": self.alpha,
            "beta": self.beta,
            "reasons": list(self.reasons),
            "origin": None if self.origin is None else self.origin.to_doc(),
            "experience": self.experience,
            "exposures": self.exposures,
            "level": self.level,
            "last_studied_at": self.last_studied_at,
            "faded_at": self.faded_at,
            "embedding": [float(x) for x in self.embedding],
            "embedding_model": self.embedding_model,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Interest:
        try:
            origin = doc.get("origin")
            interest = cls(
                id=str(doc["_id"]),
                topic=doc["topic"],
                intensity=float(doc.get("intensity", 0.3)),
                stance=doc.get("stance", "undecided"),
                alpha=float(doc.get("alpha", 1.0)),
                beta=float(doc.get("beta", 1.0)),
                reasons=[str(r) for r in doc.get("reasons") or []],
                origin=None if origin is None else Evidence.from_doc(origin),
                experience=doc.get("experience", "reading"),
                exposures=int(doc.get("exposures", 0)),
                level=int(doc.get("level", 0)),
                last_studied_at=_opt_dt(doc.get("last_studied_at")),
                faded_at=_opt_dt(doc.get("faded_at")),
                embedding=_vector(doc),
                embedding_model=doc.get("embedding_model", ""),
                created_at=as_dt(doc["created_at"]),
                updated_at=as_dt(doc.get("updated_at", doc["created_at"])),
            )
            interest.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"interesse corrompido ({doc.get('_id')}): {exc}") from exc
        return interest


# --- study notes ------------------------------------------------------------------------------


@dataclass
class StudyNote:
    """One thing she noted while studying a topic (ADR-019): a short claim with how unsure it is,
    or an open question for the next step. Second-hand knowledge, auditable and deletable."""

    interest_id: str
    text: str
    kind: str = "afirmacao"
    uncertainty: str = "média"
    source: str = "modelo"
    level: int = 1  # the study step that wrote it
    id: str = field(default_factory=lambda: new_id("nota"))
    embedding: list[float] = field(default_factory=list)
    embedding_model: str = ""
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    # Web notes (ADR-031): where it was read, every domain that says the same, when, how volatile.
    url: str = ""
    domains: list[str] = field(default_factory=list)
    fetched_at: datetime | None = None
    volatility: str = "estavel"

    def validate(self) -> None:
        _text(self.interest_id, "interest_id")
        _text(self.text, "text")
        _choice(self.kind, NOTE_KINDS, "kind")
        _choice(self.uncertainty, UNCERTAINTIES, "uncertainty")
        _choice(self.source, NOTE_SOURCES, "source")
        _choice(self.volatility, VOLATILITIES, "volatility")
        if self.level < 0:
            raise V2DataError("level não pode ser negativo")
        if self.source == "web" and self.kind == "afirmacao" and not self.url:
            raise V2DataError("nota da web sem url")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "interest_id": self.interest_id,
            "text": self.text,
            "kind": self.kind,
            "uncertainty": self.uncertainty,
            "source": self.source,
            "level": self.level,
            "embedding": [float(x) for x in self.embedding],
            "embedding_model": self.embedding_model,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "url": self.url,
            "domains": list(self.domains),
            "fetched_at": self.fetched_at,
            "volatility": self.volatility,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> StudyNote:
        try:
            note = cls(
                id=str(doc["_id"]),
                interest_id=doc["interest_id"],
                text=doc["text"],
                kind=doc.get("kind", "afirmacao"),
                uncertainty=doc.get("uncertainty", "média"),
                source=doc.get("source", "modelo"),
                level=int(doc.get("level", 1)),
                embedding=_vector(doc),
                embedding_model=doc.get("embedding_model", ""),
                created_at=as_dt(doc["created_at"]),
                updated_at=as_dt(doc.get("updated_at", doc["created_at"])),
                url=str(doc.get("url") or ""),
                domains=[str(d) for d in doc.get("domains") or []],
                fetched_at=as_dt(doc["fetched_at"]) if doc.get("fetched_at") else None,
                volatility=doc.get("volatility", "estavel"),
            )
            note.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"nota de estudo corrompida ({doc.get('_id')}): {exc}") from exc
        return note


# --- affect -----------------------------------------------------------------------------------


@dataclass
class Affect:
    """One emotion she had about something that happened (T-109)."""

    kind: str
    valence: float
    intensity: float
    cause: list[str] = field(default_factory=list)  # "fact:<id>", "belief:<id>", "concern:<id>"
    about: str = "user"
    persistence: str = "emotion"
    origin: str = "sonho"
    id: str = field(default_factory=lambda: new_id("aff"))
    occurred_at: datetime = field(default_factory=utcnow)
    resolved_at: datetime | None = None  # a grievance undone by an apology or a talk
    created_at: datetime = field(default_factory=utcnow)
    # An explicit PAD point (pleasure, arousal, dominance); empty: it comes from the label (V3).
    pad: list[float] = field(default_factory=list)

    def validate(self) -> None:
        _text(self.kind, "kind")
        if not -1.0 <= float(self.valence) <= 1.0:
            raise V2DataError(f"valence fora de -1..1: {self.valence}")
        if self.pad and (len(self.pad) != 3 or any(not -1.0 <= float(x) <= 1.0 for x in self.pad)):
            raise V2DataError(f"pad inválido: {self.pad}")
        _unit(self.intensity, "intensity")
        _choice(self.about, AFFECT_ABOUT, "about")
        _choice(self.persistence, AFFECT_PERSISTENCE, "persistence")
        _choice(self.origin, AFFECT_ORIGINS, "origin")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "kind": self.kind,
            "valence": float(self.valence),
            "intensity": float(self.intensity),
            "cause": list(self.cause),
            "about": self.about,
            "persistence": self.persistence,
            "origin": self.origin,
            "occurred_at": self.occurred_at,
            "resolved_at": self.resolved_at,
            "created_at": self.created_at,
            "pad": [float(x) for x in self.pad],
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Affect:
        try:
            affect = cls(
                id=str(doc["_id"]),
                kind=doc["kind"],
                valence=float(doc["valence"]),
                intensity=float(doc["intensity"]),
                cause=[str(c) for c in doc.get("cause") or []],
                about=doc.get("about", "user"),
                persistence=doc.get("persistence", "emotion"),
                origin=doc.get("origin", "sonho"),
                occurred_at=as_dt(doc["occurred_at"]),
                resolved_at=_opt_dt(doc.get("resolved_at")),
                created_at=as_dt(doc.get("created_at", doc["occurred_at"])),
                pad=[float(x) for x in doc.get("pad") or []],
            )
            affect.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"sentimento corrompido ({doc.get('_id')}): {exc}") from exc
        return affect


# --- concerns ---------------------------------------------------------------------------------


@dataclass
class ConcernChange:
    at: datetime
    delta: float
    reason: str
    event_ref: str | None = None
    # Who moved it: "petrus" (free) or "night" (capped per month).
    source: str = "night"

    def to_doc(self) -> dict[str, Any]:
        return {
            "at": self.at,
            "delta": self.delta,
            "reason": self.reason,
            "event_ref": self.event_ref,
            "source": self.source,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> ConcernChange:
        try:
            return cls(
                as_dt(doc["at"]),
                float(doc["delta"]),
                str(doc["reason"]),
                doc.get("event_ref"),
                str(doc.get("source", "night")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"mudança de preocupação inválida: {exc}") from exc


@dataclass
class Concern:
    """Something that matters to her (T-108). A value, not a probability."""

    id: str  # a stable slug, e.g. "bem-estar-do-petrus"
    name: str
    weight: float
    baseline_weight: float
    description: str = ""
    history: list[ConcernChange] = field(default_factory=list)
    updated_at: datetime = field(default_factory=utcnow)

    def validate(self) -> None:
        _text(self.id, "id")
        _text(self.name, "name")
        _unit(self.weight, "weight")
        _unit(self.baseline_weight, "baseline_weight")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "name": self.name,
            "description": self.description,
            "weight": self.weight,
            "baseline_weight": self.baseline_weight,
            "history": [c.to_doc() for c in self.history],
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Concern:
        try:
            concern = cls(
                id=str(doc["_id"]),
                name=doc["name"],
                weight=float(doc["weight"]),
                baseline_weight=float(doc.get("baseline_weight", doc["weight"])),
                description=doc.get("description", ""),
                history=[ConcernChange.from_doc(c) for c in doc.get("history") or []],
                updated_at=as_dt(doc.get("updated_at", utcnow())),
            )
            concern.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"preocupação corrompida ({doc.get('_id')}): {exc}") from exc
        return concern


# --- persona ----------------------------------------------------------------------------------


@dataclass
class Trait:
    value: float
    baseline: float
    min: float = 0.0
    max: float = 1.0

    def validate(self, name: str) -> None:
        if not (0.0 <= self.min <= self.max <= 1.0):
            raise V2DataError(f"faixa inválida do traço {name}")
        if not self.min <= self.value <= self.max:
            raise V2DataError(f"traço {name} fora da faixa: {self.value}")
        if not self.min <= self.baseline <= self.max:
            raise V2DataError(f"baseline do traço {name} fora da faixa: {self.baseline}")

    def to_doc(self) -> dict[str, float]:
        return {"value": self.value, "baseline": self.baseline, "min": self.min, "max": self.max}

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Trait:
        try:
            return cls(
                float(doc["value"]), float(doc["baseline"]), float(doc["min"]), float(doc["max"])
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"traço inválido: {exc}") from exc


@dataclass
class PersonaState:
    """The living personality: numeric traits and a few lines of what marked her (T-111)."""

    traits: dict[str, Trait] = field(default_factory=dict)
    recent: list[str] = field(default_factory=list)
    version: int = 1
    changed_by: list[str] = field(default_factory=list)  # ids of the events behind this version
    updated_at: datetime = field(default_factory=utcnow)

    def validate(self) -> None:
        if self.version < 1:
            raise V2DataError("version precisa ser >= 1")
        for name, trait in self.traits.items():
            trait.validate(name)
        if len(self.recent) > 3:
            raise V2DataError("recent tem no máximo 3 frases")

    def to_doc(self, doc_id: str = PERSONA_ID) -> dict[str, Any]:
        self.validate()
        return {
            "_id": doc_id,
            "traits": {name: t.to_doc() for name, t in self.traits.items()},
            "recent": list(self.recent),
            "version": self.version,
            "changed_by": list(self.changed_by),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> PersonaState:
        try:
            state = cls(
                traits={str(k): Trait.from_doc(v) for k, v in (doc.get("traits") or {}).items()},
                recent=[str(r) for r in doc.get("recent") or []],
                version=int(doc.get("version", 1)),
                changed_by=[str(c) for c in doc.get("changed_by") or []],
                updated_at=as_dt(doc.get("updated_at", utcnow())),
            )
            state.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"personalidade corrompida: {exc}") from exc
        return state


@dataclass
class PersonaVersion:
    """A past version of the personality, kept so it can be reverted (T-112)."""

    state: PersonaState
    reason: str = ""
    at: datetime = field(default_factory=utcnow)

    @property
    def id(self) -> str:
        return f"v{self.state.version:06d}"

    def to_doc(self) -> dict[str, Any]:
        doc = self.state.to_doc(self.id)
        doc.update(reason=self.reason, at=self.at)
        return doc

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> PersonaVersion:
        try:
            return cls(PersonaState.from_doc(doc), str(doc.get("reason", "")), as_dt(doc["at"]))
        except (KeyError, TypeError) as exc:
            raise V2DataError(f"versão da personalidade inválida: {exc}") from exc


# --- transcripts ------------------------------------------------------------------------------


@dataclass
class TranscriptTurn:
    """One finished exchange, kept whole (ADR-017, section 9, phase 1).

    The saved session is *compacted* (only the last turns survive), so the nightly pass could not
    see what fell out of the window. This is the full text of what the user wrote and what she
    answered, never tool output. ``_id`` is ``<session id>:<turn index>``, so writing a turn twice
    is harmless.
    """

    session_id: str
    index: int
    user: str
    assistant: str = ""
    used_tools: bool = (
        False  # her reply may carry tool output: it must not feed the subjective layers
    )
    at: datetime = field(default_factory=utcnow)
    # Her reply leaked machinery (T-165): it is kept out (``assistant`` is empty) and lives only
    # in the leak audit, so the nightly pass never learns from it.
    leaked: bool = False

    @property
    def id(self) -> str:
        return f"{self.session_id}:{self.index:06d}"

    def to_doc(self) -> dict[str, Any]:
        _text(self.session_id, "session_id")
        if self.index < 0:
            raise V2DataError("index não pode ser negativo")
        return {
            "_id": self.id,
            "session_id": self.session_id,
            "index": self.index,
            "user": self.user,
            "assistant": self.assistant,
            "used_tools": self.used_tools,
            "at": self.at,
            "leaked": self.leaked,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> TranscriptTurn:
        try:
            return cls(
                session_id=_text(doc["session_id"], "session_id"),
                index=int(doc["index"]),
                user=str(doc.get("user", "")),
                assistant=str(doc.get("assistant", "")),
                used_tools=bool(doc.get("used_tools", False)),
                at=as_dt(doc["at"]),
                leaked=bool(doc.get("leaked", False)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"turno da transcrição corrompido ({doc.get('_id')}): {exc}") from exc


# --- metacognition ----------------------------------------------------------------------------


@dataclass
class Calibration:
    """How right her opinions have turned out on one topic (``_id`` is the topic)."""

    topic: str
    hits: float = 0.0
    misses: float = 0.0
    updated_at: datetime = field(default_factory=utcnow)

    def to_doc(self) -> dict[str, Any]:
        _text(self.topic, "topic")
        if self.hits < 0 or self.misses < 0:
            raise V2DataError("hits e misses não podem ser negativos")
        return {
            "_id": self.topic,
            "hits": self.hits,
            "misses": self.misses,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Calibration:
        try:
            return cls(
                str(doc["_id"]),
                float(doc.get("hits", 0.0)),
                float(doc.get("misses", 0.0)),
                as_dt(doc.get("updated_at", utcnow())),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"calibração corrompida: {exc}") from exc


# --- categories (ADR-039, section 4) -----------------------------------------------------------

LAYERS = ("user", "self", "world")


def layer_of(about: str) -> str:
    """The layer a belief belongs to: his decisions are part of the ``user`` layer."""
    return "user" if about == "decision" else about


@dataclass
class Category:
    """One category of one layer: a name, a one-line definition and the centroid of its members."""

    layer: str
    name: str
    definition: str = ""
    centroid: list[float] = field(default_factory=list)
    centroid_n: int = 0  # how many embeddings the running mean has seen
    embedding_model: str = ""
    provisional: bool = True
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    @property
    def id(self) -> str:
        return f"{self.layer}:{self.name}"

    def to_doc(self) -> dict[str, Any]:
        _choice(self.layer, LAYERS, "layer")
        _text(self.name, "name")
        if len(self.name) > MAX_CATEGORY_CHARS:
            raise V2DataError(f"categoria longa demais (máximo {MAX_CATEGORY_CHARS})")
        return {
            "_id": self.id,
            "layer": self.layer,
            "name": self.name,
            "definition": self.definition,
            "centroid": list(self.centroid),
            "centroid_n": self.centroid_n,
            "embedding_model": self.embedding_model,
            "provisional": self.provisional,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Category:
        try:
            return cls(
                layer=_choice(doc["layer"], LAYERS, "layer"),
                name=_text(doc["name"], "name"),
                definition=str(doc.get("definition", "")),
                centroid=[float(x) for x in doc.get("centroid") or []],
                centroid_n=int(doc.get("centroid_n", 0)),
                embedding_model=str(doc.get("embedding_model", "")),
                provisional=bool(doc.get("provisional", True)),
                created_at=as_dt(doc.get("created_at", utcnow())),
                updated_at=as_dt(doc.get("updated_at", utcnow())),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"categoria corrompida: {exc}") from exc


# --- portraits (ADR-039, section 6) -------------------------------------------------------------


@dataclass
class Portrait:
    """One version of the picture she has of a layer (``user`` or ``self``), with what changed."""

    layer: str
    version: int
    text: str
    changed: str = ""  # what moved since the previous version, in a line
    basis: list[str] = field(default_factory=list)  # the ids of the beliefs it was written from
    at: datetime = field(default_factory=utcnow)

    @property
    def id(self) -> str:
        return f"{self.layer}:v{self.version:06d}"

    def to_doc(self) -> dict[str, Any]:
        _choice(self.layer, ("user", "self"), "layer")
        _text(self.text, "text")
        if self.version < 1:
            raise V2DataError("a versão do retrato começa em 1")
        return {
            "_id": self.id,
            "layer": self.layer,
            "version": self.version,
            "text": self.text,
            "changed": self.changed,
            "basis": list(self.basis),
            "at": self.at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Portrait:
        try:
            return cls(
                layer=_choice(doc["layer"], ("user", "self"), "layer"),
                version=int(doc["version"]),
                text=_text(doc["text"], "text"),
                changed=str(doc.get("changed", "")),
                basis=[str(x) for x in doc.get("basis") or []],
                at=as_dt(doc["at"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"retrato corrompido: {exc}") from exc


# --- web consultations (ADR-039, section 8) ------------------------------------------------------

MAX_CONSULTATION_CHARS = 1500


@dataclass
class Consultation:
    """What a ``web_search`` or ``web_fetch`` returned in a turn, cut short. Third-party text:
    the dream reads it only as data, to build beliefs about the world."""

    session_id: str
    turn: int
    seq: int  # the order of the read inside the turn
    tool: str
    target: str  # the query, or the URL
    domains: list[str] = field(default_factory=list)  # the sites it came from
    text: str = ""
    at: datetime = field(default_factory=utcnow)

    @property
    def id(self) -> str:
        return f"{self.session_id}:{self.turn:06d}:{self.seq}"

    def to_doc(self) -> dict[str, Any]:
        _text(self.session_id, "session_id")
        _text(self.tool, "tool")
        return {
            "_id": self.id,
            "session_id": self.session_id,
            "turn": self.turn,
            "seq": self.seq,
            "tool": self.tool,
            "target": self.target,
            "domains": list(self.domains),
            "text": self.text[:MAX_CONSULTATION_CHARS],
            "at": self.at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Consultation:
        try:
            return cls(
                session_id=_text(doc["session_id"], "session_id"),
                turn=int(doc["turn"]),
                seq=int(doc.get("seq", 0)),
                tool=_text(doc["tool"], "tool"),
                target=str(doc.get("target", "")),
                domains=[str(x) for x in doc.get("domains") or []],
                text=str(doc.get("text", "")),
                at=as_dt(doc["at"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"consulta corrompida: {exc}") from exc


# --- the night --------------------------------------------------------------------------------


@dataclass
class JournalEntry:
    """What the night changed and what she studied, in a few lines (T-103)."""

    kind: str
    text: str
    day: str = field(default_factory=lambda: date.today().isoformat())
    data: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: new_id("jrn"))
    at: datetime = field(default_factory=utcnow)

    def validate(self) -> None:
        _choice(self.kind, JOURNAL_KINDS, "kind")
        _text(self.text, "text")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "kind": self.kind,
            "text": self.text,
            "day": self.day,
            "data": self.data,
            "at": self.at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> JournalEntry:
        try:
            entry = cls(
                id=str(doc["_id"]),
                kind=doc["kind"],
                text=doc["text"],
                day=str(doc["day"]),
                data=dict(doc.get("data") or {}),
                at=as_dt(doc["at"]),
            )
            entry.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"entrada do diário corrompida ({doc.get('_id')}): {exc}") from exc
        return entry


@dataclass
class DreamRun:
    """One execution of the nightly pass."""

    id: str = field(default_factory=lambda: new_id("run"))
    started_at: datetime = field(default_factory=utcnow)
    finished_at: datetime | None = None
    dry_run: bool = False
    status: str = "running"
    phases: list[dict[str, Any]] = field(default_factory=list)
    tokens_used: int = 0
    sessions_read: int = 0
    error: str | None = None

    def validate(self) -> None:
        _choice(self.status, RUN_STATUSES, "status")

    def to_doc(self) -> dict[str, Any]:
        self.validate()
        return {
            "_id": self.id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "dry_run": self.dry_run,
            "status": self.status,
            "phases": self.phases,
            "tokens_used": self.tokens_used,
            "sessions_read": self.sessions_read,
            "error": self.error,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> DreamRun:
        try:
            run = cls(
                id=str(doc["_id"]),
                started_at=as_dt(doc["started_at"]),
                finished_at=_opt_dt(doc.get("finished_at")),
                dry_run=bool(doc.get("dry_run", False)),
                status=doc.get("status", "running"),
                phases=list(doc.get("phases") or []),
                tokens_used=int(doc.get("tokens_used", 0)),
                sessions_read=int(doc.get("sessions_read", 0)),
                error=doc.get("error"),
            )
            run.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise V2DataError(f"execução da passada corrompida ({doc.get('_id')}): {exc}") from exc
        return run


@dataclass
class Watermark:
    """Where a session stands for the night (``_id`` is the session id).

    ``turns_total`` and ``last_turn_at`` are kept up to date when a turn is written to the
    transcript; ``turns_read`` is how far the night has read. A session has something new when
    ``turns_total > turns_read``.
    """

    session_id: str
    turns_read: int = 0
    turns_total: int = 0
    last_turn_at: datetime | None = None
    updated_at: datetime = field(default_factory=utcnow)

    def to_doc(self) -> dict[str, Any]:
        if self.turns_read < 0 or self.turns_total < 0:
            raise V2DataError("contagens de turnos não podem ser negativas")
        return {
            "_id": self.session_id,
            "turns_read": self.turns_read,
            "turns_total": self.turns_total,
            "last_turn_at": self.last_turn_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> Watermark:
        try:
            return cls(
                session_id=str(doc["_id"]),
                turns_read=int(doc.get("turns_read", 0)),
                turns_total=int(doc.get("turns_total", 0)),
                last_turn_at=_opt_dt(doc.get("last_turn_at")),
                updated_at=as_dt(doc.get("updated_at", utcnow())),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V2DataError(f"marca d'água corrompida: {exc}") from exc
