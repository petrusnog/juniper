"""O pacote do alarme (ADR-040, T-253): quando toca, o que traz e como degrada."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import mongomock
import pytest

from brain.alarm.pack import Pack, PackBuilder, default_phrases, parse_answer
from brain.alarm.schedule import next_fire
from brain.alarm.service import AlarmService
from brain.config import settings
from brain.llm.base import LLMProvider
from brain.llm.errors import LLMUnavailableError
from brain.llm.types import LLMResponse, Message, StreamChunk
from brain.memory.alarms import AlarmStore, new_alarm
from brain.memory.mongo import MongoConnection
from brain.music.base import MusicError, Track

TZ = ZoneInfo("America/Sao_Paulo")
ANSWER = json.dumps(
    {
        "songs": ["Musica Inexistente - Ninguem", "Oceano - Djavan"],
        "phrases": [
            "Bom dia, Petrus! Hora de acordar.",
            "Petrus, acorda! Vamos!",
            "Levanta, vai!",
            "<b>Já!</b>",
        ],
    }
)


class ScriptedLLM(LLMProvider):
    name: ClassVar[str] = "scripted"

    def __init__(self, answer: str | Exception) -> None:
        self.answer = answer
        self.calls: list[list[Message]] = []

    async def chat(self, messages: list[Message], **kwargs: Any) -> LLMResponse:
        self.calls.append(messages)
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResponse(
            message=Message(role="assistant", content=self.answer), model="m", provider="scripted"
        )

    async def stream(self, messages: list[Message], **kwargs: Any) -> Any:
        yield StreamChunk(delta="")

    async def health_check(self) -> bool:
        return True


class FakeMusic:
    def __init__(self, known: dict[str, Track] | Exception) -> None:
        self.known = known
        self.queries: list[str] = []

    async def search(self, query: str, limit: int = 5, mode: str = "track") -> list[Track]:
        self.queries.append(query)
        if isinstance(self.known, Exception):
            raise self.known
        return [self.known[query]] if query in self.known else []


OCEANO = Track("vid12345678", "Oceano", "Djavan", "https://music.youtube.com/watch?v=vid12345678")


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=TZ)


# --- quando toca --------------------------------------------------------------------------------


def test_next_fire_recurring_and_once() -> None:
    mon_to_fri = {"time": "07:00", "days": [0, 1, 2, 3, 4], "enabled": True}
    friday_evening = at("2026-12-18T20:00:00")  # a Friday
    assert next_fire(mon_to_fri, friday_evening) == at("2026-12-21T07:00:00")  # Monday
    assert next_fire(mon_to_fri, at("2026-12-18T06:00:00")) == at("2026-12-18T07:00:00")
    assert next_fire({"time": "07:00", "days": [], "enabled": True}, at("2026-12-18T07:00:00")) == (
        at("2026-12-19T07:00:00")
    )
    assert next_fire({"time": "07:00", "days": [], "enabled": False}, friday_evening) is None


# --- o texto do modelo --------------------------------------------------------------------------


def test_the_answer_is_cleaned_and_a_garbled_one_is_empty() -> None:
    songs, phrases = parse_answer(f"claro!\n{ANSWER}\nfim", 3)
    assert songs[0].startswith("Musica") and len(phrases) == 3 and "<" not in " ".join(phrases)
    assert parse_answer("não sei", 8) == ([], [])
    assert parse_answer('{"songs": "x", "phrases": 7}', 8) == ([], [])


def test_the_fixed_phrases_use_the_name_when_there_is_one() -> None:
    assert "Petrus" in " ".join(default_phrases("Petrus")) and len(default_phrases(None, 5)) == 5


# --- o construtor -------------------------------------------------------------------------------


async def test_the_first_song_that_is_found_becomes_the_track() -> None:
    music = FakeMusic({"Oceano - Djavan": OCEANO})
    llm = ScriptedLLM(ANSWER)

    async def context() -> str:
        return "<estado>animada</estado>"

    builder = PackBuilder(llm, lambda: music, context, lambda: "Artistas: Djavan", 8)  # type: ignore[arg-type]
    pack = await builder.build("a1", at("2026-12-19T07:00:00"), "Petrus", "Trabalho")
    assert pack.track == OCEANO and music.queries == [
        "Musica Inexistente - Ninguem",
        "Oceano - Djavan",
    ]
    assert pack.source == "model" and len(pack.phrases) == 4
    prompt = llm.calls[0][1].content or ""
    assert "Petrus" in prompt and "<estado>animada" in prompt and "Djavan" in prompt
    assert "sábado" in prompt


async def test_no_music_provider_or_a_music_failure_leaves_no_track() -> None:
    llm = ScriptedLLM(ANSWER)
    none = PackBuilder(llm, None, phrases=8)
    assert (await none.build("a1", at("2026-12-19T07:00:00"), None)).track is None
    broken = PackBuilder(llm, lambda: FakeMusic(MusicError("quota", "cota")), phrases=8)  # type: ignore[arg-type]
    pack = await broken.build("a1", at("2026-12-19T07:00:00"), None)
    assert pack.track is None and pack.phrases  # the phrases survive


async def test_a_thin_answer_falls_back_to_fixed_phrases_and_a_dead_model_raises() -> None:
    thin = PackBuilder(ScriptedLLM("{}"), None, phrases=8)
    pack = await thin.build("a1", at("2026-12-19T07:00:00"), "Petrus")
    assert pack.source == "fallback" and "Petrus" in " ".join(pack.phrases)
    with pytest.raises(LLMUnavailableError):
        await PackBuilder(ScriptedLLM(LLMUnavailableError("off")), None, phrases=8).build(
            "a1", at("2026-12-19T07:00:00"), None
        )


async def test_a_failing_context_does_not_stop_the_pack() -> None:
    async def boom() -> str:
        raise RuntimeError("memória fora")

    pack = await PackBuilder(ScriptedLLM(ANSWER), None, boom, phrases=8).build(
        "a1", at("2026-12-19T07:00:00"), None
    )
    assert pack.phrases


# --- o serviço ----------------------------------------------------------------------------------


@pytest.fixture
def store() -> AlarmStore:
    connection = MongoConnection()
    connection._client = mongomock.MongoClient(tz_aware=True)  # type: ignore[assignment]
    return AlarmStore(connection)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def service(store: AlarmStore, llm: ScriptedLLM, clock: Clock, sent: list[Any]) -> AlarmService:
    async def send(owner: str | None, pack: Pack, until: datetime) -> None:
        sent.append((owner, pack, until))

    builder = PackBuilder(llm, lambda: FakeMusic({"Oceano - Djavan": OCEANO}), phrases=8)  # type: ignore[arg-type]
    return AlarmService(store, builder, send, clock=clock)


async def test_the_pack_is_made_once_inside_the_window_and_sent(store: AlarmStore) -> None:
    store.add(new_alarm(time="07:00", days=[], owner_id="ana"))
    store.add(new_alarm(time="07:00", enabled=False, owner_id="ana"))
    llm, sent = ScriptedLLM(ANSWER), []
    clock = Clock(at("2026-12-18T10:00:00"))  # 21 h before: outside the 14 h window
    svc = service(store, llm, clock, sent)
    assert await svc.tick() == 0 and not llm.calls

    clock.now = at("2026-12-18T20:00:00")  # 11 h before
    assert await svc.tick() == 1 and len(sent) == 1
    owner, message, until = sent[0]
    assert owner == "ana" and message.track and message.track.title == "Oceano"
    assert message.fire_at == "2026-12-19T07:00:00-03:00"
    assert until == at("2026-12-19T10:00:00")  # fire + 180 min
    assert await svc.tick() == 0 and len(llm.calls) == 1  # not made twice
    assert [m.alarm_id for m, _ in svc.pending_for("ana")] == [message.alarm_id]
    assert svc.pending_for("bruno") == []


async def test_after_it_fires_the_pack_expires_and_the_next_one_is_made(store: AlarmStore) -> None:
    store.add(new_alarm(time="07:00", days=[], owner_id="ana"))
    llm, sent = ScriptedLLM(ANSWER), []
    clock = Clock(at("2026-12-18T20:00:00"))
    svc = service(store, llm, clock, sent)
    await svc.tick()
    clock.now = at("2026-12-19T10:01:00")
    assert svc.pending_for("ana") == []  # expired


async def test_a_dead_model_retries_and_only_at_the_last_hour_sends_the_fixed_phrases(
    store: AlarmStore,
) -> None:
    store.add(new_alarm(time="07:00", days=[], owner_id="ana"))
    llm, sent = ScriptedLLM(LLMUnavailableError("off")), []
    clock = Clock(at("2026-12-18T20:00:00"))
    svc = service(store, llm, clock, sent)
    assert await svc.tick() == 0 and sent == []
    clock.now = at("2026-12-19T05:30:00")  # 90 min before: still retrying
    assert await svc.tick() == 0 and sent == []
    clock.now = at("2026-12-19T06:10:00")  # inside the last hour
    assert await svc.tick() == 1
    assert sent[0][1].track is None and len(sent[0][1].phrases) == settings.alarm.phrases


async def test_a_failing_send_does_not_lose_the_pack(store: AlarmStore) -> None:
    store.add(new_alarm(time="07:00", days=[], owner_id="ana"))

    async def broken(owner: str | None, pack: Pack, until: datetime) -> None:
        raise RuntimeError("socket")

    builder = PackBuilder(ScriptedLLM(ANSWER), None, phrases=8)
    svc = AlarmService(store, builder, broken, clock=Clock(at("2026-12-18T20:00:00")))
    assert await svc.tick() == 1 and len(svc.pending_for("ana")) == 1


def test_the_window_is_configurable() -> None:
    assert settings.alarm.prepare_lead_hours == 14 and settings.alarm.pack_valid_minutes == 180
    assert timedelta(hours=settings.alarm.prepare_lead_hours) > timedelta(hours=1)


async def test_a_pack_made_before_the_name_was_known_is_redone_with_it(store: AlarmStore) -> None:
    store.add(new_alarm(time="07:00", days=[], owner_id="ana"))
    llm, sent = ScriptedLLM(ANSWER), []
    svc = service(store, llm, Clock(at("2026-12-18T20:00:00")), sent)
    assert await svc.tick() == 1  # a restart: the first pass runs before any device connects
    assert "Ana" not in (llm.calls[0][1].content or "")
    assert svc.remember_name("ana", "Ana Souza") is True  # the device connects and says who
    assert svc.pending_for("ana") == []  # the nameless pack is gone
    assert await svc.tick() == 1 and "Ana" in (llm.calls[1][1].content or "")
    assert svc.remember_name("ana", "Ana") is False  # nothing new to learn


async def test_an_edited_alarm_drops_the_pack_of_the_old_time(store: AlarmStore) -> None:
    alarm_id = store.add(new_alarm(time="07:00", days=[], owner_id="ana"))
    llm, sent = ScriptedLLM(ANSWER), []
    clock = Clock(at("2026-12-18T20:00:00"))
    svc = service(store, llm, clock, sent)
    await svc.tick()
    store.update("ana", alarm_id, {"time": "06:00"})
    await svc.tick()
    fires = sorted(pack.fire_at for pack, _ in svc.pending_for("ana"))
    assert fires == ["2026-12-19T06:00:00-03:00"]
