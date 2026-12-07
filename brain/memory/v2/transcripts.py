"""Writes every finished turn to the durable transcript (ADR-017, section 9, phase 1).

The saved session is compacted (only the last turns survive), so the nightly pass reads this
instead. ``TranscriptWriter`` is the ``turn_sink`` of the ``Agent``: after each turn it stores the
text the user wrote and her final reply (never tool output) and updates the session's watermark
(``turns_total`` and ``last_turn_at``), which is how the night finds sessions with something new
without scanning every turn.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from urllib.parse import urlsplit

from brain.core.session import Turn
from brain.memory.secretfilter import mask_secrets
from brain.memory.v2.models import (
    MAX_CONSULTATION_CHARS,
    Consultation,
    TranscriptTurn,
    Watermark,
    utcnow,
)
from brain.memory.v2.store import V2Data


class TranscriptWriter:
    def __init__(self, data: V2Data, clock: Callable[[], datetime] = utcnow) -> None:
        self.data = data
        self.clock = clock

    def write(self, session_id: str, turn: Turn) -> None:
        """Store ``turn`` (a turn without an index is skipped). Writing it twice is harmless."""
        if turn.index is None:
            return
        now = self.clock()
        self.data.transcripts.save(
            TranscriptTurn(
                session_id=session_id,
                index=turn.index,
                user=turn.user,
                assistant=turn.assistant,
                used_tools=turn.used_tools,
                at=now,
                leaked=turn.leaked,
            )
        )
        self._write_consultations(session_id, turn, now)
        mark = self.data.watermarks.get(session_id) or Watermark(session_id)
        mark.turns_total = max(mark.turns_total, turn.index + 1)
        mark.last_turn_at = now
        mark.updated_at = now
        self.data.watermarks.save(mark)

    def _write_consultations(self, session_id: str, turn: Turn, now: datetime) -> None:
        """What the turn read on the web, cut short and with secrets masked (one document each)."""
        assert turn.index is not None
        for seq, read in enumerate(turn.consultations):
            text = mask_secrets(read.text.strip())[:MAX_CONSULTATION_CHARS]
            self.data.consultations.save(
                Consultation(
                    session_id,
                    turn.index,
                    seq,
                    read.tool,
                    mask_secrets(read.target)[:300],
                    domains_of(read.tool, read.target, read.text),
                    text,
                    now,
                )
            )


_URL = re.compile(r"https?://[^\s|)<>\"']+")


def domains_of(tool: str, target: str, text: str) -> list[str]:
    """The sites a web read came from: the page itself, or every link a search returned."""
    urls = [target] if tool == "web_fetch" else _URL.findall(text)
    found: list[str] = []
    for url in urls:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        if host and host not in found:
            found.append(host)
    return found[:10]
