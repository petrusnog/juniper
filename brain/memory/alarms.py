"""The alarm schedule (ADR-040): the recurrence of the wake-up alarm, one document per alarm.

The brain keeps the schedule and is the source of truth; the device fires the alarm. A document
holds when (``time`` in the agent timezone, ``days`` of the week with Monday as 0, empty = once),
whether it is on, and a label. Free text is masked before it is stored (ADR-011).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Final

from pymongo import ASCENDING

from brain.memory.mongo import MongoConnection
from brain.memory.secretfilter import mask_secrets

ALARMS_COLLECTION: Final = "alarms"
MAX_LABEL: Final = 80
MAX_ALARMS: Final = 20
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_HEX = re.compile(r"[0-9a-f]{4,32}")


class AlarmError(Exception):
    """A request the store will not take; ``str(exc)`` is fit to show the user."""


def _now() -> datetime:
    return datetime.now(UTC)


def clean_time(value: object) -> str:
    """``HH:MM`` (24 h). Accepts ``7:5``-style input only when it is unambiguous: ``H:MM``."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d:[0-5]\d", text):
        text = "0" + text
    if not _TIME.fullmatch(text):
        raise AlarmError("Horário inválido: use HH:MM, de 00:00 a 23:59.")
    return text


def clean_days(value: object) -> list[int]:
    """Days of the week, Monday = 0 … Sunday = 6, sorted and unique; empty means «once»."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise AlarmError("Os dias devem ser uma lista de 0 (segunda) a 6 (domingo).")
    days: set[int] = set()
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= 6:
            raise AlarmError("Dia inválido: use de 0 (segunda) a 6 (domingo).")
        days.add(item)
    return sorted(days)


def clean_label(value: object) -> str:
    return mask_secrets(" ".join(str(value or "").split()))[:MAX_LABEL]


def new_alarm(
    *,
    time: str,
    days: object = None,
    label: str = "",
    enabled: bool = True,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """A validated document. Raises ``AlarmError`` for a bad value."""
    now = _now()
    return {
        "_id": uuid.uuid4().hex,
        "owner_id": owner_id,
        "time": clean_time(time),
        "days": clean_days(days),
        "label": clean_label(label),
        "enabled": bool(enabled),
        "created_at": now,
        "updated_at": now,
    }


def public(alarm: dict[str, Any]) -> dict[str, Any]:
    """What the clients and the model see: no owner, no dates."""
    return {
        "id": str(alarm["_id"]),
        "time": alarm["time"],
        "days": list(alarm.get("days", [])),
        "label": alarm.get("label", ""),
        "enabled": bool(alarm.get("enabled", True)),
    }


class AlarmStore:
    """Borrows the connection (from the session store): closing it is the owner's job."""

    def __init__(self, connection: MongoConnection | None = None) -> None:
        self.connection = connection if connection is not None else MongoConnection()
        self._indexed = False

    def _collection(self) -> Any:
        collection = self.connection.collection(ALARMS_COLLECTION)
        if not self._indexed:
            collection.create_index([("owner_id", ASCENDING), ("time", ASCENDING)])
            self._indexed = True
        return collection

    def add(self, alarm: dict[str, Any]) -> str:
        with self.connection.guard():
            collection = self._collection()
            if collection.count_documents({"owner_id": alarm["owner_id"]}) >= MAX_ALARMS:
                raise AlarmError(f"Já existem {MAX_ALARMS} alarmes; cancele algum antes.")
            collection.insert_one(alarm)
        return str(alarm["_id"])

    def list(self, owner_id: str | None) -> list[dict[str, Any]]:
        with self.connection.guard():
            found = self._collection().find({"owner_id": owner_id}).sort("time", ASCENDING)
            return list(found)

    def list_enabled(self) -> list[dict[str, Any]]:
        """Every enabled alarm of every owner (what the pack loop walks)."""
        with self.connection.guard():
            return list(self._collection().find({"enabled": True}))

    def get(self, owner_id: str | None, alarm_id: str) -> dict[str, Any] | None:
        """One alarm of the owner by its id or by a unique prefix of it."""
        if not _HEX.fullmatch(alarm_id):
            return None
        with self.connection.guard():
            collection = self._collection()
            found: dict[str, Any] | None = collection.find_one(
                {"_id": alarm_id, "owner_id": owner_id}
            )
            if found is not None:
                return found
            matches = list(
                collection.find({"_id": {"$regex": f"^{alarm_id}"}, "owner_id": owner_id}).limit(2)
            )
        return matches[0] if len(matches) == 1 else None

    def update(self, owner_id: str | None, alarm_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        found = self.get(owner_id, alarm_id)
        if found is None:
            raise AlarmError("Não achei esse alarme.")
        with self.connection.guard():
            self._collection().update_one(
                {"_id": found["_id"]}, {"$set": {**fields, "updated_at": _now()}}
            )
        updated = self.get(owner_id, str(found["_id"]))
        assert updated is not None
        return updated

    def delete(self, owner_id: str | None, alarm_id: str) -> bool:
        found = self.get(owner_id, alarm_id)
        if found is None:
            return False
        with self.connection.guard():
            return bool(self._collection().delete_one({"_id": found["_id"]}).deleted_count)
