"""The exact journal of a dream: what each phase of the night wrote (T-246).

The dashboard used to *reconstruct* a dream by time (T-245). This records it instead. Every phase
of the V2 writes through one ``DocStore``; wrapping that store in ``RecordingDocStore`` notes, per
phase, which document of which collection was created, updated or deleted. Nothing in a phase
changed to get this, and the dry run is covered the same way (the wrapper sits over the overlay).

What is kept is only **ids and a code**: the collection's kind, the id, the operation and, for a few
collections, one short non-sensitive hint (a feeling's name, a personality version). Never the text
of a memory or of a belief. The text is read back from the id when the dream is shown, and for what
was deleted only the hint is left.

Rules of the log, per phase:

* one entry per document: created + updated stays *created*; created + deleted leaves nothing;
  deleted + written again is *updated*;
* a belief that was only *updated* is not listed (the daily decay touches every belief); its change
  is in the points of its curve (``belief_point``), which exist only when the certainty moved;
* bookkeeping collections (runs, watermarks, transcripts, the diary, replaced personality versions)
  are not part of what the dream "changed";
* the list is capped; the total stays true.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from brain.memory.v2.models import (
    AFFECTS,
    BELIEF_HISTORY,
    BELIEFS,
    CATEGORIES,
    CONCERNS,
    PERSONA_STATE,
    PORTRAITS,
)
from brain.memory.v2.store import DocStore, Query, Sort

MAX_CHANGES: Final = 400  # per phase
MAX_REFUSED: Final = 50  # per phase

# The collections a dream "changes", and what each is called in the record.
KINDS: Final = {
    BELIEFS: "belief",
    BELIEF_HISTORY: "belief_point",
    AFFECTS: "affect",
    CONCERNS: "concern",
    PERSONA_STATE: "persona",
    PORTRAITS: "portrait",
    CATEGORIES: "category",
}
# One short, non-sensitive field worth keeping next to the id (it is all that is left of a deleted
# document).
HINTS: Final = {AFFECTS: "kind", PERSONA_STATE: "version"}

CREATED: Final = "created"
UPDATED: Final = "updated"
DELETED: Final = "deleted"
Key = tuple[str, str]


class RecordingDocStore:
    """A ``DocStore`` that logs, per phase, what is written through it."""

    def __init__(self, inner: DocStore) -> None:
        self._inner = inner
        self.phase = ""
        self._log: dict[str, dict[Key, dict[str, Any]]] = {}

    # --- reads pass through -------------------------------------------------------------------

    def get(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        return self._inner.get(collection, doc_id)

    def find(
        self, collection: str, query: Query | None = None, sort: Sort | None = None, limit: int = 0
    ) -> list[dict[str, Any]]:
        return self._inner.find(collection, query, sort, limit)

    def count(self, collection: str, query: Query | None = None) -> int:
        return self._inner.count(collection, query)

    def __getattr__(self, name: str) -> Any:  # close(), connection...: whatever the inner store has
        return getattr(self._inner, name)

    # --- writes are logged --------------------------------------------------------------------

    def put(self, collection: str, doc: Mapping[str, Any]) -> None:
        existed = self._existed(collection, str(doc["_id"]))
        self._inner.put(collection, doc)
        self._note(collection, doc, UPDATED if existed else CREATED)

    def put_if_version(
        self, collection: str, doc: Mapping[str, Any], expected_version: int | None
    ) -> bool:
        existed = self._existed(collection, str(doc["_id"]))
        ok = self._inner.put_if_version(collection, doc, expected_version)
        if ok:
            self._note(collection, doc, UPDATED if existed else CREATED)
        return ok

    def update(self, collection: str, doc_id: str, changes: Mapping[str, Any]) -> bool:
        ok = self._inner.update(collection, doc_id, changes)
        if ok:
            self._note(collection, self._inner.get(collection, doc_id) or {"_id": doc_id}, UPDATED)
        return ok

    def delete(self, collection: str, doc_id: str) -> bool:
        before = self._inner.get(collection, doc_id) if collection in KINDS else None
        ok = self._inner.delete(collection, doc_id)
        if ok:
            self._note(collection, before or {"_id": doc_id}, DELETED)
        return ok

    def delete_many(self, collection: str, query: Query) -> int:
        doomed = self._inner.find(collection, query) if collection in KINDS else []
        count = self._inner.delete_many(collection, query)
        for doc in doomed:
            self._note(collection, doc, DELETED)
        return count

    # --- the log ------------------------------------------------------------------------------

    def _existed(self, collection: str, doc_id: str) -> bool:
        return collection in KINDS and self._inner.get(collection, doc_id) is not None

    def _note(self, collection: str, doc: Mapping[str, Any], op: str) -> None:
        kind = KINDS.get(collection)
        if kind is None or (collection == BELIEFS and op == UPDATED):
            return
        key = (kind, str(doc["_id"]))
        entries = self._log.setdefault(self.phase, {})
        previous = entries.get(key)
        if previous is not None:
            if previous["op"] == CREATED:
                if op == DELETED:
                    del entries[key]  # born and gone in the same phase: nothing to say
                return  # created stays created
            if previous["op"] == DELETED:
                op = UPDATED  # deleted and written again
        entry: dict[str, Any] = {"kind": kind, "id": key[1], "op": op}
        field = HINTS.get(collection)
        if field and doc.get(field) is not None:
            entry["hint"] = str(doc[field])[:40]
        entries[key] = entry

    def take(self, phase: str) -> list[dict[str, Any]]:
        """What ``phase`` wrote, in the order it was first written (and forgets it)."""
        return list(self._log.pop(phase, {}).values())
