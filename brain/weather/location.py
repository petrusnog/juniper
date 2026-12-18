"""Where the owner's device last said it was (ADR-040, item 7).

A coarse position (two decimals, about a kilometre) kept **in memory only**: it is never written
to the long-term memory, to the log or to the database. After a restart it is empty until the
device syncs again.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass(frozen=True)
class Spot:
    city: str | None
    latitude: float
    longitude: float


def coarse(value: float) -> float:
    return round(float(value), 2)


class LocationStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._spots: dict[str | None, Spot] = {}

    def set(
        self,
        owner_id: str | None,
        *,
        city: str | None,
        latitude: float | None,
        longitude: float | None,
    ) -> None:
        """Keeps the position. Without coordinates there is nothing to keep (a city alone is
        not enough to ask the forecast, which needs a point)."""
        if latitude is None or longitude is None:
            return
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return
        name = " ".join((city or "").split())[:80] or None
        with self._lock:
            self._spots[owner_id] = Spot(name, coarse(latitude), coarse(longitude))

    def get(self, owner_id: str | None) -> Spot | None:
        with self._lock:
            return self._spots.get(owner_id)

    def clear(self) -> None:
        with self._lock:
            self._spots.clear()


locations = LocationStore()
