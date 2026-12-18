"""Prepares the pack of every alarm that is about to fire and hands it to the devices (ADR-040).

A loop wakes every few minutes; an enabled alarm whose next occurrence is within
``alarm.prepare_lead_hours`` and has no pack yet gets one, sent to the owner's open devices. A
device that connects later asks (``alarm.sync``) and receives what is ready. Packs live in
memory: after a restart the next tick makes them again.

When the model keeps failing, nothing is sent until one hour before the alarm; then the fixed
phrases go out, so the device never has less than the fallback the app already carries.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from brain.alarm.pack import Pack, PackBuilder, default_phrases
from brain.alarm.schedule import next_fire
from brain.config import settings
from brain.eventlog import event_log
from brain.llm.errors import LLMError
from brain.memory.alarms import AlarmStore
from brain.memory.errors import MemoryUnavailableError

LAST_RESORT: Final = timedelta(hours=1)

Sender = Callable[[str | None, Pack, datetime], Awaitable[None]]
"""Told ``(owner, pack, valid until)``; the client layer turns it into a message."""


class AlarmService:
    def __init__(
        self,
        store: AlarmStore,
        builder: PackBuilder,
        send: Sender,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._builder = builder
        self._send = send
        self._clock = clock or (lambda: datetime.now(ZoneInfo(settings.agent.timezone)))
        # (alarm id, fire time) -> (owner, pack, whether the owner's name was known)
        self._packs: dict[tuple[str, str], tuple[str | None, Pack, bool]] = {}
        self._names: dict[str | None, str] = {}
        self._failing: set[tuple[str, str]] = set()

    def remember_name(self, owner_id: str | None, name: str | None) -> bool:
        """Learns the owner's name. Packs made before it was known (a restart makes the first pass
        before any device connects) are dropped so the next pass redoes them with the name;
        returns True when that happened."""
        if not name:
            return False
        first = name.split()[0][:40]
        if self._names.get(owner_id) == first:
            return False
        self._names[owner_id] = first
        stale = [
            k for k, (owner, _, named) in self._packs.items() if owner == owner_id and not named
        ]
        for key in stale:
            del self._packs[key]
        return bool(stale)

    def _valid_until(self, pack: Pack) -> datetime:
        fire = datetime.fromisoformat(pack.fire_at)
        return fire + timedelta(minutes=settings.alarm.pack_valid_minutes)

    def pending_for(self, owner_id: str | None) -> list[tuple[Pack, datetime]]:
        """What is ready and still valid for the owner (what a device that connects receives)."""
        now = self._clock()
        out: list[tuple[Pack, datetime]] = []
        for key, (owner, pack, _) in list(self._packs.items()):
            until = self._valid_until(pack)
            if until <= now:
                del self._packs[key]
            elif owner == owner_id:
                out.append((pack, until))
        return out

    async def tick(self) -> int:
        """One pass over the alarms; returns how many packs were made."""
        if not settings.alarm.enabled:
            return 0
        now = self._clock()
        try:
            alarms = await asyncio.to_thread(self._store.list_enabled)
        except MemoryUnavailableError as exc:
            event_log.log("error", where="alarm.tick", type=type(exc).__name__)
            return 0
        made = 0
        horizon = timedelta(hours=settings.alarm.prepare_lead_hours)
        live: set[tuple[str, str]] = set()
        for alarm in alarms:
            fire = next_fire(alarm, now)
            if fire is None or fire - now > horizon:
                continue
            key = (str(alarm["_id"]), fire.isoformat())
            live.add(key)
            if key in self._packs:
                continue
            if await self._make(alarm, fire, key, now):
                made += 1
        for key in [k for k in self._packs if k not in live and self._gone(k, now)]:
            del self._packs[key]
        self._failing &= live
        return made

    def _gone(self, key: tuple[str, str], now: datetime) -> bool:
        """Expired, or for an occurrence that is no longer the next one and has not happened yet
        (the alarm was edited or turned off after the pack was made)."""
        pack = self._packs[key][1]
        return self._valid_until(pack) <= now or datetime.fromisoformat(pack.fire_at) > now

    async def _make(
        self, alarm: dict[str, Any], fire: datetime, key: tuple[str, str], now: datetime
    ) -> bool:
        owner = alarm.get("owner_id")
        name = self._names.get(owner)
        try:
            pack = await self._builder.build(str(alarm["_id"]), fire, name, alarm.get("label", ""))
        except (LLMError, TimeoutError) as exc:
            event_log.log("error", where="alarm.pack", type=type(exc).__name__)
            if fire - now > LAST_RESORT:
                self._failing.add(key)
                return False  # try again on the next tick
            pack = Pack(key[0], fire.isoformat(), None, default_phrases(name), "fallback")
        except Exception as exc:  # noqa: BLE001  (a bad pack must not stop the other alarms)
            event_log.log("error", where="alarm.pack", type=type(exc).__name__)
            return False
        self._packs[key] = (owner, pack, name is not None)
        self._failing.discard(key)
        event_log.log(
            "alarm",
            action="pack",
            source=pack.source,
            track=pack.track is not None,
            phrases=len(pack.phrases),
        )
        try:
            await self._send(owner, pack, self._valid_until(pack))
        except Exception as exc:  # noqa: BLE001  (the device gets it on its next sync)
            event_log.log("error", where="alarm.pack.send", type=type(exc).__name__)
        return True

    async def run(self) -> None:
        """The loop (a task of the server): a failed pass never stops it."""
        while True:
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001
                event_log.log("error", where="alarm.loop", type=type(exc).__name__)
            await asyncio.sleep(settings.alarm.tick_minutes * 60)
