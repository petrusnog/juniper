"""The stages of the dream that need no model: the emotional charge of memories cools and what is
weak goes (ADR-030, section 9). The beliefs about herself come from ``ladder.py`` (ADR-039).

- ``rem`` (REM): "sleep to forget, sleep to remember" (Walker): the charge of the feelings kept in
  refined memories falls a little every night, never below a floor; the fact never changes.
- ``prune``: feelings that faded to nothing go.

All of it is code over her own data: idempotent (the evidence has stable references), isolated
(a failure costs the stage, not the night) and visible in ``--dry-run`` (the data is an overlay).
"""

from __future__ import annotations

from typing import Any

from brain.eventlog import event_log
from brain.memory.v2.affect import AffectBook
from brain.memory.v2.night import PhaseContext, PhaseResult


class EmotionRestPhase:
    """REM: the emotional charge of the memories cools, the fact stays."""

    name = "rem"
    consumes_material = False

    async def run(self, ctx: PhaseContext) -> PhaseResult:
        night = ctx.config.night
        base = getattr(ctx.memory, "extractor", None)
        if base is None or night.rem_relief <= 0:
            return PhaseResult(self.name, "skipped", "sem memória refinada ou o REM está desligado")
        store: Any = base.store
        cooled: list[str] = []
        for memory in store.list_memories(None, False):
            if memory.status_reflexao != "refinada" or not memory.sentimento:
                continue
            softer = []
            for item in memory.sentimento:
                value = float(item.get("intensity", 0.0))
                floor = min(value, night.rem_floor)
                softer.append(
                    {**item, "intensity": round(max(floor, value * (1 - night.rem_relief)), 4)}
                )
            if softer != memory.sentimento:
                if not ctx.dry_run:
                    store.update(memory.id, sentimento=softer)
                cooled.append(memory.id)
        result = PhaseResult(
            self.name,
            "done",
            f"{len(cooled)} lembrança(s) com a carga emocional um pouco mais fria",
            changed=len(cooled),
        )
        for memory_id in cooled:
            result.record("memory", memory_id, "cooled")
        return result


class PrunePhase:
    """What is weak goes: feelings that faded to nothing."""

    name = "prune"
    consumes_material = False

    async def run(self, ctx: PhaseContext) -> PhaseResult:
        now = ctx.clock()
        feelings = AffectBook(ctx.data, ctx.config.affect, ctx.clock).prune(now)
        event_log.log("dream_prune", feelings=feelings)
        return PhaseResult(
            self.name,
            "done",
            f"{feelings} sentimento(s) esgotado(s) saíram",
            changed=feelings,
        )
