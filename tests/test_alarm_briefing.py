"""O bloco da manhã (ADR-040, T-254): tópicos registrados, ordem, falhas e fala."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import mongomock
import pytest
from websockets.asyncio.client import connect

from brain.alarm.briefing import TOPICS, Briefing, Sources, TopicContext
from brain.clients import protocol as p
from brain.clients.chat import ChatHandler
from brain.clients.server import BrainServer
from brain.config import settings
from brain.llm.base import LLMProvider
from brain.llm.types import LLMResponse, Message, StreamChunk
from brain.memory.alarms import AlarmStore
from brain.memory.mongo import MongoConnection
from brain.memory.session import FileSessionStore
from tests.test_agent import FakeProvider, say

NOW = datetime(2026, 12, 18, 6, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))  # a Friday


class Narrator(LLMProvider):
    name: ClassVar[str] = "narrator"

    def __init__(self, answer: str | Exception) -> None:
        self.answer, self.calls = answer, []  # type: ignore[var-annotated]

    async def chat(self, messages: list[Message], **kwargs: Any) -> LLMResponse:
        self.calls.append(messages)
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResponse(
            message=Message(role="assistant", content=self.answer), model="m", provider="n"
        )

    async def stream(self, messages: list[Message], **kwargs: Any) -> Any:
        yield StreamChunk(delta="")

    async def health_check(self) -> bool:
        return True


def sources(**over: Any) -> Sources:
    async def calendar(day: datetime) -> str:
        return "- 09:00 · Dentista"

    async def weather() -> str:
        return "Agora em Recife: céu limpo, 27°C."

    async def news(query: str) -> str:
        return "- Manchete A: detalhe\n- Manchete B: outro"

    base = {"calendar": calendar, "weather": weather, "news": news}
    return Sources(**{**base, **over})


async def test_topics_come_in_the_configured_order_and_are_worded_by_the_model() -> None:
    narrator = Narrator(
        json.dumps(
            {
                "greeting": "Bom dia, Petrus!",
                "day": "Dentista às nove.",
                "weather": "Tá sol.",
                "news": "Duas manchetes.",
            }
        )
    )
    topics = await Briefing(narrator, sources()).build("Petrus", NOW)
    assert [t.id for t in topics] == ["greeting", "day", "weather", "news"]
    assert [t.text for t in topics][:2] == ["Bom dia, Petrus!", "Dentista às nove."]
    prompt = narrator.calls[0][1].content or ""
    assert "Dentista" in prompt and "<conteudo_web>" in prompt  # the web text goes in as data
    assert "Petrus" in prompt


async def test_the_order_and_the_set_come_from_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings.alarm, "briefing_topics", ["weather", "greeting", "nope"])
    topics = await Briefing(None, sources()).build("Ana", NOW)
    assert [t.id for t in topics] == ["weather", "greeting"]  # unknown ids are ignored


async def test_without_a_model_the_facts_are_the_text() -> None:
    topics = await Briefing(None, sources()).build("Petrus", NOW)
    by_id = {t.id: t for t in topics}
    assert "Bom dia, Petrus!" in by_id["greeting"].text and "sexta" in by_id["greeting"].text
    assert by_id["weather"].text.startswith("Agora em Recife")
    assert "Manchete A" in by_id["news"].text and "<" not in by_id["news"].text
    assert all(t.ok for t in topics)


@pytest.mark.parametrize("answer", ["não sei", "[1, 2]", '{"greeting": 7}', RuntimeError("down")])
async def test_a_bad_model_answer_falls_back_to_the_facts(answer: Any) -> None:
    topics = await Briefing(Narrator(answer), sources()).build("Petrus", NOW)
    assert [t.id for t in topics] == ["greeting", "day", "weather", "news"]
    assert "Dentista" in topics[1].text


async def test_a_failing_or_missing_topic_is_an_honest_sentence_not_an_error() -> None:
    async def boom() -> str:
        raise LookupError("sem rede")

    topics = await Briefing(None, sources(weather=boom, calendar=None)).build("Petrus", NOW)
    by_id = {t.id: t for t in topics}
    assert not by_id["weather"].ok and "previsão" in by_id["weather"].text
    assert not by_id["day"].ok and "agenda" in by_id["day"].text
    assert by_id["greeting"].ok and by_id["news"].ok  # the others go on


async def test_a_slow_topic_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    async def slow() -> str:
        await asyncio.sleep(5)
        return "tarde"

    monkeypatch.setattr(settings.alarm, "topic_timeout_seconds", 2.0)
    monkeypatch.setattr(settings.alarm, "briefing_topics", ["weather"])
    # the validator floors it at 2 s; shrink the sleep instead of waiting for it
    topics = await Briefing(None, sources(weather=slow)).build(None, NOW)
    assert not topics[0].ok


async def test_the_mood_is_given_to_the_model_and_its_failure_is_harmless() -> None:
    async def mood() -> str:
        return "<estado>animada</estado>"

    narrator = Narrator("{}")
    await Briefing(narrator, sources(), mood).build("Petrus", NOW)
    assert "animada" in (narrator.calls[0][1].content or "")

    async def broken() -> str:
        raise RuntimeError("v2 off")

    assert await Briefing(Narrator("{}"), sources(), broken).build("Petrus", NOW)


async def test_a_new_topic_needs_only_a_class_and_a_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Horoscope:
        id = "horoscope"
        title = "Horóscopo"

        async def build(self, ctx: TopicContext) -> str:
            return f"Hoje é um bom dia, {ctx.name}."

    monkeypatch.setitem(TOPICS, "horoscope", Horoscope())
    monkeypatch.setattr(settings.alarm, "briefing_topics", ["greeting", "horoscope"])
    topics = await Briefing(None, sources()).build("Petrus", NOW)
    assert [t.id for t in topics] == ["greeting", "horoscope"]
    assert topics[1].text == "Hoje é um bom dia, Petrus." and topics[1].title == "Horóscopo"


# --- pelo servidor ------------------------------------------------------------------------------


async def test_dismissing_the_alarm_returns_the_briefing(tmp_path: Path) -> None:
    import asyncio

    connection = MongoConnection()
    connection._client = mongomock.MongoClient(tz_aware=True)  # type: ignore[assignment]
    store = AlarmStore(connection)
    from brain.memory.alarms import new_alarm

    alarm_id = store.add(new_alarm(time="07:00", days=[0]))
    handler = ChatHandler(FileSessionStore(tmp_path / "s"), FakeProvider([say("ok")]), alarms=store)
    handler.alarm_briefing = Briefing(None, sources())
    server = BrainServer("127.0.0.1", 0, "tok", handler)
    await server.start()
    try:
        ws = await connect(
            f"ws://127.0.0.1:{server.port}/v1/ws",
            additional_headers={"Authorization": "Bearer tok"},
        )
        client = {
            "kind": "mobile",
            "version": "1",
            "device_id": "ph",
            "capabilities": {"alarm": True},
        }
        await ws.send(json.dumps({"type": "hello", "protocol_version": 1, "client": client}))
        assert isinstance(p.parse_server_message(await ws.recv()), p.Welcome)
        await ws.send(json.dumps({"type": "alarm.dismissed", "alarm_id": alarm_id}))
        async with asyncio.timeout(3):
            message = p.parse_server_message(await ws.recv())
        assert isinstance(message, p.AlarmBriefing) and message.alarm_id == alarm_id
        assert [t.id for t in message.topics] == ["greeting", "day", "weather", "news"]
        await ws.close()
    finally:
        await server.stop()


async def test_dismissing_a_one_time_alarm_turns_it_off_and_a_recurring_one_stays(
    tmp_path: Path,
) -> None:
    import asyncio

    from brain.memory.alarms import new_alarm

    connection = MongoConnection()
    connection._client = mongomock.MongoClient(tz_aware=True)  # type: ignore[assignment]
    store = AlarmStore(connection)
    once = store.add(new_alarm(time="07:00"))
    weekly = store.add(new_alarm(time="07:00", days=[0, 1]))
    handler = ChatHandler(FileSessionStore(tmp_path / "s"), FakeProvider([say("ok")]), alarms=store)
    server = BrainServer("127.0.0.1", 0, "tok", handler)
    await server.start()
    try:
        ws = await connect(
            f"ws://127.0.0.1:{server.port}/v1/ws",
            additional_headers={"Authorization": "Bearer tok"},
        )
        client = {
            "kind": "mobile",
            "version": "1",
            "device_id": "ph",
            "capabilities": {"alarm": True},
        }
        await ws.send(json.dumps({"type": "hello", "protocol_version": 1, "client": client}))
        await ws.recv()
        for alarm_id in (weekly, once):
            await ws.send(json.dumps({"type": "alarm.dismissed", "alarm_id": alarm_id}))
        got: list[p.ServerMessage] = []
        async with asyncio.timeout(3):
            while not any(isinstance(m, p.AlarmSchedule) for m in got):
                got.append(p.parse_server_message(await ws.recv()))
        schedule = next(m for m in got if isinstance(m, p.AlarmSchedule))
        assert {a.id: a.enabled for a in schedule.alarms} == {once: False, weekly: True}
        await ws.close()
    finally:
        await server.stop()


async def test_dismissed_needs_the_capability_a_real_alarm_and_is_answered_once(
    tmp_path: Path,
) -> None:
    import asyncio

    from brain.memory.alarms import new_alarm

    connection = MongoConnection()
    connection._client = mongomock.MongoClient(tz_aware=True)  # type: ignore[assignment]
    store = AlarmStore(connection)
    real = store.add(new_alarm(time="07:00", days=[0]))
    handler = ChatHandler(FileSessionStore(tmp_path / "s"), FakeProvider([say("ok")]), alarms=store)
    narrator = Narrator("{}")
    handler.alarm_briefing = Briefing(narrator, sources())
    server = BrainServer("127.0.0.1", 0, "tok", handler)
    await server.start()

    async def open_ws(caps: dict[str, bool]) -> Any:
        ws = await connect(
            f"ws://127.0.0.1:{server.port}/v1/ws",
            additional_headers={"Authorization": "Bearer tok"},
        )
        client = {"kind": "mobile", "version": "1", "device_id": "ph", "capabilities": caps}
        await ws.send(json.dumps({"type": "hello", "protocol_version": 1, "client": client}))
        await ws.recv()
        return ws

    try:
        plain = await open_ws({})
        await plain.send(json.dumps({"type": "alarm.dismissed", "alarm_id": real}))
        async with asyncio.timeout(3):
            err = p.parse_server_message(await plain.recv())
        assert isinstance(err, p.Error) and err.code == "bad_request"
        await plain.close()

        ws = await open_ws({"alarm": True})
        for alarm_id in ("ghost", real, real, real):  # unknown, then the same one three times
            await ws.send(json.dumps({"type": "alarm.dismissed", "alarm_id": alarm_id}))
        async with asyncio.timeout(3):
            got = p.parse_server_message(await ws.recv())
        assert isinstance(got, p.AlarmBriefing) and got.alarm_id == real
        await asyncio.sleep(0.3)
        assert len(narrator.calls) == 1  # one block, not four
        await ws.close()
    finally:
        await server.stop()
