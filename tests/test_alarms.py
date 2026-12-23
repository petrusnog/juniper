"""Despertador (ADR-040, T-251): o store, as tools e o envio do agendamento ao aparelho."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import mongomock
import pytest
from websockets.asyncio.client import connect

from brain.auth.context import current_user
from brain.clients import protocol as p
from brain.clients.chat import ChatHandler
from brain.clients.server import BrainServer
from brain.memory.alarms import AlarmError, AlarmStore, new_alarm, public
from brain.memory.mongo import MongoConnection
from brain.memory.session import FileSessionStore
from brain.tools import alarms as alarm_tools
from brain.tools.alarms import AlarmCancel, AlarmList, AlarmSet
from brain.tools.base import Tier
from brain.weather import locations
from tests.test_agent import FakeProvider, say

TOKEN = "token-de-teste"


@pytest.fixture
def store() -> AlarmStore:
    locations.clear()
    connection = MongoConnection()
    connection._client = mongomock.MongoClient(tz_aware=True)  # type: ignore[assignment]
    return AlarmStore(connection)


@pytest.fixture
def pushed(store: AlarmStore) -> list[str | None]:
    """Binds the tools to the store and records who the pushes were for."""
    calls: list[str | None] = []

    async def notify(owner_id: str | None) -> None:
        calls.append(owner_id)

    alarm_tools.bind(store, notify)
    yield calls  # type: ignore[misc]
    alarm_tools.bind(None)


# --- o store ------------------------------------------------------------------------------------


def test_a_new_alarm_is_validated() -> None:
    alarm = new_alarm(time="7:05", days=[4, 0, 0], label="  Academia  ")
    assert alarm["time"] == "07:05" and alarm["days"] == [0, 4] and alarm["label"] == "Academia"
    assert public(alarm)["enabled"] is True and "owner_id" not in public(alarm)


@pytest.mark.parametrize("time", ["", "24:00", "7h", "12:60", "abc"])
def test_a_bad_time_is_refused(time: str) -> None:
    with pytest.raises(AlarmError):
        new_alarm(time=time)


@pytest.mark.parametrize("days", [[7], [-1], ["seg"], [True], "seg"])
def test_a_bad_day_is_refused(days: Any) -> None:
    with pytest.raises(AlarmError):
        new_alarm(time="07:00", days=days)


def test_an_owner_sees_only_their_alarms(store: AlarmStore) -> None:
    mine = store.add(new_alarm(time="07:00", owner_id="a"))
    store.add(new_alarm(time="08:00", owner_id="b"))
    assert [str(x["_id"]) for x in store.list("a")] == [mine]
    assert store.get("b", mine) is None and store.get("a", mine[:6]) is not None
    assert store.delete("b", mine) is False and store.delete("a", mine) is True


def test_the_number_of_alarms_is_capped(store: AlarmStore) -> None:
    for _ in range(20):
        store.add(new_alarm(time="07:00"))
    with pytest.raises(AlarmError):
        store.add(new_alarm(time="07:00"))


# --- as tools -----------------------------------------------------------------------------------


def test_the_tiers() -> None:
    assert AlarmSet.tier is Tier.WRITE and AlarmCancel.tier is Tier.WRITE
    assert AlarmList.tier is Tier.READ


async def test_set_list_change_and_cancel(pushed: list[str | None]) -> None:
    current_user.set("petrus")
    made = await AlarmSet().run(time="7:00", days=[0, 1, 2, 3, 4], label="Trabalho")
    assert made.success and "07:00" in made.output and "seg, ter" in made.output
    alarm_id = made.metadata["alarm"]["id"]

    listed = await AlarmList().run()
    assert listed.success and alarm_id[:8] in listed.output

    changed = await AlarmSet().run(id=alarm_id[:8], time="06:30", enabled=False)
    assert changed.success and "06:30" in changed.output and "[desligado]" in changed.output

    gone = await AlarmCancel().run(id=alarm_id)
    assert gone.success
    assert (await AlarmList().run()).output == "Nenhum alarme marcado."
    assert pushed == ["petrus", "petrus", "petrus"]  # one push per change, none for the list


async def test_failures_are_results_not_exceptions(pushed: list[str | None]) -> None:
    current_user.set("petrus")
    assert not (await AlarmSet().run()).success  # no time
    assert not (await AlarmSet().run(time="25:00")).success
    assert not (await AlarmSet().run(id="abcd1234", label="x")).success  # unknown id
    assert not (await AlarmCancel().run(id="abcd1234")).success
    assert (await AlarmSet().precheck(days=[1])) is not None
    assert pushed == []  # nothing changed, nothing pushed


async def test_a_failed_push_does_not_fail_the_tool(store: AlarmStore) -> None:
    async def broken(owner_id: str | None) -> None:
        raise RuntimeError("socket gone")

    alarm_tools.bind(store, broken)
    try:
        current_user.set("petrus")
        assert (await AlarmSet().run(time="07:00")).success
    finally:
        alarm_tools.bind(None)


async def test_without_the_store_the_tools_say_so() -> None:
    alarm_tools.bind(None)
    assert not AlarmSet.available()
    assert (await AlarmSet().run(time="07:00")).error == alarm_tools.OFF


# --- o protocolo --------------------------------------------------------------------------------


def test_the_messages_go_in_the_right_direction() -> None:
    p.parse_client_message({"type": "alarm.sync", "location": {"city": "Recife"}})
    p.parse_client_message({"type": "alarm.dismissed", "alarm_id": "a1"})
    p.parse_server_message({"type": "alarm.schedule", "timezone": "America/Sao_Paulo"})
    p.parse_server_message({"type": "alarm.pack", "alarm_id": "a1", "expires_at": "2026-12-18"})
    p.parse_server_message({"type": "alarm.briefing", "alarm_id": "a1"})
    with pytest.raises(p.InvalidMessageError):
        p.parse_server_message({"type": "alarm.sync"})
    with pytest.raises(p.InvalidMessageError):
        p.parse_client_message({"type": "alarm.schedule", "timezone": "x"})


# --- o servidor ---------------------------------------------------------------------------------


def _hello(capabilities: dict[str, bool] | None) -> str:
    client: dict[str, Any] = {"kind": "mobile", "version": "1", "device_id": "phone"}
    if capabilities is not None:
        client["capabilities"] = capabilities
    return json.dumps({"type": "hello", "protocol_version": p.PROTOCOL_VERSION, "client": client})


async def _connect(server: BrainServer, capabilities: dict[str, bool] | None) -> Any:
    ws = await connect(
        f"ws://127.0.0.1:{server.port}/v1/ws",
        additional_headers={"Authorization": f"Bearer {TOKEN}"},
    )
    await ws.send(_hello(capabilities))
    assert isinstance(p.parse_server_message(await ws.recv()), p.Welcome)
    return ws


async def _next(ws: Any) -> p.ServerMessage:
    import asyncio

    async with asyncio.timeout(3):
        return p.parse_server_message(await ws.recv())


async def test_the_device_gets_the_schedule_on_sync_and_on_every_change(
    tmp_path: Path, store: AlarmStore
) -> None:
    handler = ChatHandler(FileSessionStore(tmp_path / "s"), FakeProvider([say("ok")]), alarms=store)
    alarm_tools.bind(store, handler.notify_alarms)
    server = BrainServer("127.0.0.1", 0, TOKEN, handler)
    await server.start()
    try:
        ws = await _connect(server, {"alarm": True})
        await ws.send(
            json.dumps(
                {
                    "type": "alarm.sync",
                    "location": {"city": "Recife", "latitude": -8.0543, "longitude": -34.8813},
                }
            )
        )
        first = await _next(ws)
        assert isinstance(first, p.AlarmSchedule) and first.alarms == []
        assert first.timezone == "America/Sao_Paulo"
        spot = locations.get(None)
        assert spot is not None and (spot.city, spot.latitude) == ("Recife", -8.05)

        current_user.set(None)
        assert (await AlarmSet().run(time="06:45", days=[0, 1])).success
        pushed = await _next(ws)
        assert isinstance(pushed, p.AlarmSchedule)
        assert [(a.time, a.days) for a in pushed.alarms] == [("06:45", [0, 1])]

        await ws.send(json.dumps({"type": "alarm.dismissed", "alarm_id": "abcd1234"}))
        await ws.send(json.dumps({"type": "alarm.sync"}))  # the connection is still alive
        assert isinstance(await _next(ws), p.AlarmSchedule)
        await ws.close()
    finally:
        alarm_tools.bind(None)
        await server.stop()


async def test_a_device_without_the_capability_is_told_and_gets_no_push(
    tmp_path: Path, store: AlarmStore
) -> None:
    handler = ChatHandler(FileSessionStore(tmp_path / "s"), FakeProvider([say("ok")]), alarms=store)
    server = BrainServer("127.0.0.1", 0, TOKEN, handler)
    await server.start()
    try:
        ws = await _connect(server, None)
        await ws.send(json.dumps({"type": "alarm.sync"}))
        reply = await _next(ws)
        assert isinstance(reply, p.Error) and reply.code == "bad_request"
        await handler.notify_alarms(None)  # nobody to tell: no exception, no message
        await ws.close()
    finally:
        await server.stop()


async def test_sync_delivers_the_ready_packs_and_new_ones_are_pushed(
    tmp_path: Path, store: AlarmStore
) -> None:
    from brain.alarm.pack import Pack, PackBuilder
    from brain.alarm.service import AlarmService

    handler = ChatHandler(FileSessionStore(tmp_path / "s"), FakeProvider([say("ok")]), alarms=store)
    builder = PackBuilder(FakeProvider([]), None, phrases=8)  # type: ignore[arg-type]
    handler.alarm_service = AlarmService(store, builder, handler.send_alarm_pack)
    server = BrainServer("127.0.0.1", 0, TOKEN, handler)
    await server.start()
    try:
        ws = await _connect(server, {"alarm": True})
        await ws.send(json.dumps({"type": "alarm.sync"}))
        assert isinstance(await _next(ws), p.AlarmSchedule)  # nothing ready: only the schedule
        pack = Pack("a1", "2026-12-19T07:00:00-03:00", None, ["Bom dia!"])
        until = datetime.fromisoformat("2026-12-19T10:00:00-03:00")
        await handler.send_alarm_pack(None, pack, until)
        got = await _next(ws)
        assert isinstance(got, p.AlarmPack) and got.phrases == ["Bom dia!"]
        await handler.send_alarm_pack("someone-else", pack, until)  # not this owner's device
        await ws.close()
    finally:
        await server.stop()


def test_web_text_cannot_move_or_cancel_an_alarm() -> None:
    assert AlarmSet.blocked_when_web_read and AlarmCancel.blocked_when_web_read
    assert "despertador" in AlarmSet.web_blocked_note and not AlarmList.__dict__.get("x")
