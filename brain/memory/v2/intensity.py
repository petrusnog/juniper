"""How much a belief weighs for her: ``intensity``, computed by code (ADR-039, section 3).

Four inputs, all in 0..1: the *extremity* of its valence (a firm "against" or "in favour" weighs
more than "neutral"), its *activation* (the conversation touched it lately), the *emotional charge*
linked to it and its *centrality* (how much of the rest leans on it). Activation is the only input
that fades with disuse: its half-life is configurable, so a belief nobody talks about slowly loses
the part of its weight that came from being on her mind.

Nothing here reads a model's answer: the model proposes a valence (``attributes.py``), never an
intensity (the V3 principle that no number comes from the LLM still holds). Pure functions: the
book (``BeliefBook``) is the only one that writes them to a belief.
"""

from __future__ import annotations

from datetime import datetime

from brain.config import V2IntensitySettings
from brain.memory.v2.models import Belief


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def extremity(valence: float) -> float:
    """0 for a neutral belief, 1 for a very negative or very positive one."""
    return _clamp(abs(valence))


def faded(value: float, since: datetime | None, now: datetime, half_life_days: float) -> float:
    """``value`` after ``since`` .. ``now`` without use (halves every ``half_life_days``)."""
    if since is None or now <= since:
        return _clamp(value)
    days = (now - since).total_seconds() / 86400
    return _clamp(value * 0.5 ** (days / half_life_days))


def activation_now(belief: Belief, now: datetime, config: V2IntensitySettings) -> float:
    """The activation she has left today, after the disuse since the last touch."""
    return faded(belief.activation, belief.activated_at, now, config.half_life_days)


def intensity_at(belief: Belief, now: datetime, config: V2IntensitySettings) -> float:
    """The intensity of ``belief`` at ``now`` (0 to 1): the weighted mean of its four inputs."""
    weights = (config.w_extremity, config.w_activation, config.w_charge, config.w_centrality)
    inputs = (
        extremity(belief.valence),
        activation_now(belief, now, config),
        _clamp(belief.charge),
        _clamp(belief.centrality),
    )
    return _clamp(sum(w * x for w, x in zip(weights, inputs, strict=True)) / sum(weights))


def activated(belief: Belief, now: datetime, config: V2IntensitySettings) -> float:
    """The activation after the conversation touches the belief once more (capped at 1)."""
    return _clamp(activation_now(belief, now, config) + config.activation_step)
