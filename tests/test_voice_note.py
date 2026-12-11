"""Voice notes (the Telegram channel): STT in, a normal turn with tools, TTS out.

The codec runs the real ffmpeg (the tests are skipped where it is not installed); the STT and the
TTS are the fakes of the voice tests, the model is scripted.
"""

from __future__ import annotations

import base64
import subprocess
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from brain.clients import protocol as p
from brain.clients import telegram as tg
from brain.clients.remote import RemoteClient
from brain.voice import codec
from brain.voice import note as voice_note
from brain.voice.budget import VoiceBudget
from brain.voice.errors import VoiceError
from brain.voice.services import VoiceServices
from brain.voice.speech import SpeechService
from brain.voice.stt import SpeechToText
from tests.test_agent import FakeProvider, batch_registry, say, several
from tests.test_chat_server import TOKEN, Scenario, connect_client, server_side
from tests.test_telegram import CHAT, FakeMessenger, make_bridge, msg
from tests.test_voice_session import FakeStt, FakeSynth

pytestmark = pytest.mark.skipif(not codec.available(), reason="precisa do ffmpeg")


def make_ogg(seconds: float = 1.0) -> bytes:
    """A real Ogg/Opus file: a tone, as a phone would record it (the bytes are never the point)."""
    return subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=300:duration={seconds}",
            "-ac",
            "1",
            "-c:a",
            "libopus",
            "-f",
            "ogg",
            "pipe:1",
        ],  # fmt: skip
        capture_output=True,
        check=True,
    ).stdout


def services(
    tmp_path: Path, stt: FakeStt, synth: FakeSynth, *, cloud_stt: bool = True
) -> VoiceServices:
    budget = VoiceBudget(
        tmp_path / "usage.json", 10_000, clock=lambda: datetime(2026, 3, 10, tzinfo=UTC)
    )
    return VoiceServices(
        speech=SpeechService(synth, budget),
        stt=SpeechToText(stt if cloud_stt else None, cooldown_seconds=3600),
        max_spoken_chars=800,
        idle_timeout=60.0,
    )


@pytest.fixture
async def bridges() -> AsyncIterator[list[tg.TelegramBridge]]:
    created: list[tg.TelegramBridge] = []
    yield created
    for bridge in created:
        await bridge.close()


class FailingSynth(FakeSynth):
    async def synthesize(self, text: str) -> bytes:
        raise VoiceError("network_error", "sem rede")


# --- the codec ----------------------------------------------------------------------------


async def test_an_ogg_note_is_decoded_to_16k_mono_pcm() -> None:
    pcm = await codec.decode_to_pcm(make_ogg(1.0))
    assert 0.9 * 32_000 <= len(pcm) <= 1.2 * 32_000  # one second of 16-bit samples at 16 kHz


async def test_pcm_survives_the_trip_to_opus_and_back() -> None:
    pcm = b"\x10\x00\xf0\xff" * 12_000  # 1 s at 24 kHz
    ogg = await codec.encode_ogg_opus(pcm, 24_000)
    assert ogg.startswith(b"OggS")
    back = await codec.decode_to_pcm(ogg, 24_000)
    assert 0.9 * len(pcm) <= len(back) <= 1.2 * len(pcm)


@pytest.mark.parametrize("junk", [b"", b"isto nao e audio", b"OggS" + b"\x00" * 64])
async def test_bytes_that_are_not_audio_are_a_typed_error(junk: bytes) -> None:
    with pytest.raises(VoiceError) as caught:
        await codec.decode_to_pcm(junk)
    assert caught.value.code == "invalid_audio"


async def test_without_ffmpeg_the_error_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codec.shutil, "which", lambda _: None)
    with pytest.raises(VoiceError) as caught:
        await codec.decode_to_pcm(b"x")
    assert caught.value.code == "not_configured"


# --- the brain: audio.send -> a turn -> audio.reply -----------------------------------------


async def note(client: Any, data: bytes, id: str = "a-1") -> list[p.ServerMessage]:
    await client.send(type="audio.send", id=id, data=base64.b64encode(data).decode())
    return await client.until(p.AudioReply)


async def test_a_voice_note_becomes_a_turn_and_is_answered_in_voice(tmp_path: Path) -> None:
    synth = FakeSynth()
    voice = services(tmp_path, FakeStt("que horas são"), synth)
    async with Scenario(FakeProvider([say("São três da tarde.")]), tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, make_ogg())
        saved = s.store.load(client.welcome.session.id)
    kinds = [type(m) for m in seen]
    assert kinds[0] is p.AudioTranscript and p.ChatStarted in kinds and p.ChatEnd in kinds
    transcript, reply = seen[0], seen[-1]
    assert isinstance(transcript, p.AudioTranscript) and transcript.text == "que horas são"
    assert isinstance(reply, p.AudioReply) and reply.reply_to == "a-1"
    assert reply.text == "São três da tarde." and not reply.text_too
    assert synth.spoken == ["São três da tarde."]
    ogg = reply.audio()
    assert ogg is not None and ogg.startswith(b"OggS")
    # the conversation holds the transcript like any typed message (memory and beliefs see it)
    assert saved is not None
    assert [m.role for m in saved.history] == ["user", "assistant"]
    assert "que horas são" in str(saved.history[0].content)


async def test_tool_calling_works_in_a_voice_note(tmp_path: Path) -> None:
    registry, ran = batch_registry()
    server_side(registry)
    provider = FakeProvider([several(("peek", {})), say("Renomeei pra você.")])
    synth = FakeSynth()
    voice = services(tmp_path, FakeStt("renomeia o item um"), synth)
    async with Scenario(provider, tmp_path, voice=voice, tool_registry=registry) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, make_ogg())
    assert ran == ["peek"]
    reply = seen[-1]
    assert isinstance(reply, p.AudioReply) and reply.data and reply.text == "Renomeei pra você."


async def test_a_turn_by_voice_is_told_it_will_be_heard(tmp_path: Path) -> None:
    provider = FakeProvider([say("Certo.")])
    voice = services(tmp_path, FakeStt("oi"), FakeSynth())
    async with Scenario(provider, tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        await note(client, make_ogg())
    sent = " ".join(str(m.content) for call in provider.seen for m in call)
    assert "Resposta por voz" in sent and "telegram (voz)" in sent


async def test_a_note_that_is_only_noise_is_answered_in_text_without_a_turn(
    tmp_path: Path,
) -> None:
    voice = services(tmp_path, FakeStt("obrigado"), FakeSynth())  # a Whisper hallucination
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, make_ogg())
    assert len(seen) == 1
    reply = seen[0]
    assert isinstance(reply, p.AudioReply) and reply.data is None
    assert reply.text == voice_note.NOT_UNDERSTOOD_MESSAGE and reply.turn_id is None


async def test_an_unreadable_file_is_answered_in_text(tmp_path: Path) -> None:
    voice = services(tmp_path, FakeStt("oi"), FakeSynth())
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, b"nao e um ogg")
    reply = seen[-1]
    assert isinstance(reply, p.AudioReply) and reply.text == voice_note.BAD_AUDIO_MESSAGE


async def test_without_an_ear_the_note_is_answered_in_text(tmp_path: Path) -> None:
    voice = services(tmp_path, FakeStt(), FakeSynth(), cloud_stt=False)
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, make_ogg())
    reply = seen[-1]
    assert isinstance(reply, p.AudioReply) and reply.text == voice_note.CANT_HEAR_MESSAGE


async def test_voice_off_on_the_server_is_a_typed_error(tmp_path: Path) -> None:
    async with Scenario(FakeProvider([say("x")]), tmp_path) as s:  # no voice services
        client = await connect_client(s.server, kind="telegram")
        await client.send(type="audio.send", id="a-9", data=base64.b64encode(b"x").decode())
        error = await client.recv()
    assert isinstance(error, p.Error) and error.code == "voice_unavailable"
    assert error.reply_to == "a-9"


async def test_a_dead_voice_falls_back_to_the_text_of_the_reply(tmp_path: Path) -> None:
    voice = services(tmp_path, FakeStt("oi"), FailingSynth())
    async with Scenario(FakeProvider([say("Oi, tudo bem?")]), tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, make_ogg())
    reply = seen[-1]
    assert isinstance(reply, p.AudioReply) and reply.data is None
    assert reply.text == "Oi, tudo bem?"


async def test_what_the_voice_leaves_out_travels_as_text_too(tmp_path: Path) -> None:
    answer = "Abre aqui https://exemplo.com/mapa e boa viagem."
    voice = services(tmp_path, FakeStt("onde fica"), FakeSynth())
    async with Scenario(FakeProvider([say(answer)]), tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        seen = await note(client, make_ogg())
    reply = seen[-1]
    assert isinstance(reply, p.AudioReply) and reply.data and reply.text_too
    assert reply.text == answer  # the link is in the text, not in the voice


async def test_a_note_during_a_turn_is_refused_before_paying_for_the_transcription(
    tmp_path: Path,
) -> None:
    from tests.test_chat_server import GatedProvider

    provider = GatedProvider()
    stt = FakeStt("oi")
    voice = services(tmp_path, stt, FakeSynth())
    async with Scenario(provider, tmp_path, voice=voice) as s:
        client = await connect_client(s.server, kind="telegram")
        await client.send(type="chat.send", id="c-1", text="primeiro")
        await provider.started.wait()
        await client.send(type="audio.send", id="a-2", data=base64.b64encode(make_ogg()).decode())
        seen = await client.until(p.Error)
        provider.release.set()
    error = seen[-1]
    assert isinstance(error, p.Error) and error.code == "turn_in_progress"
    assert stt.heard == []


def test_the_note_frame_fits_the_protocol_limit() -> None:
    assert p.MAX_NOTE_B64_CHARS * 1 + 200 < p.MAX_MESSAGE_BYTES
    assert tg.MAX_VOICE_BYTES * 4 // 3 + 4 <= p.MAX_NOTE_B64_CHARS


# --- the bot: Telegram voice message in, voice message out -----------------------------------


class VoiceMessenger(FakeMessenger):
    def __init__(self, audio: bytes = b"") -> None:
        super().__init__()
        self.audio = audio
        self.voices: list[bytes] = []
        self.recording_calls = 0
        self.fail_download = False
        self.fail_voice = False

    async def recording(self, chat_id: int) -> None:
        self.recording_calls += 1

    async def download_voice(self, file_id: str) -> bytes:
        if self.fail_download:
            raise RuntimeError("telegram fora do ar")
        return self.audio

    async def send_voice(self, chat_id: int, audio: bytes) -> int | None:
        if self.fail_voice:
            raise RuntimeError("telegram recusou")
        self.voices.append(audio)
        return 100 + len(self.voices)


def voice_msg(duration: int = 3, **kwargs: Any) -> tg.Incoming:
    return msg(None, voice=tg.VoiceNote("file-1", duration, 4000), **kwargs)


async def test_the_bot_answers_a_voice_message_with_a_voice_message(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    synth = FakeSynth()
    voice = services(tmp_path, FakeStt("me lembra do dentista"), synth)
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("Lembro, sim.")]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert messenger.texts == ["🎤 me lembra do dentista"]  # what she heard, then her voice
    assert len(messenger.voices) == 1 and messenger.voices[0].startswith(b"OggS")
    assert synth.spoken == ["Lembro, sim."]


async def test_the_bot_runs_tools_for_a_voice_message(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    registry, ran = batch_registry()
    server_side(registry)
    provider = FakeProvider([several(("peek", {})), say("Feito.")])
    voice = services(tmp_path, FakeStt("renomeia"), FakeSynth())
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(provider, tmp_path, voice=voice, tool_registry=registry) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert ran == ["peek"] and len(messenger.voices) == 1


async def test_the_transcript_can_be_hidden(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    voice = services(tmp_path, FakeStt("oi"), FakeSynth())
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("Oi!")]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger, show_transcript=False)
        await bridge.handle(voice_msg())
    assert messenger.texts == [] and len(messenger.voices) == 1


async def test_links_come_as_text_after_the_voice(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    answer = "Esse é o link https://exemplo.com/x pra você."
    voice = services(tmp_path, FakeStt("manda o link"), FakeSynth())
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say(answer)]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert len(messenger.voices) == 1 and messenger.texts[-1] == answer


async def test_when_the_voice_cannot_be_made_the_bot_sends_the_text(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    voice = services(tmp_path, FakeStt("oi"), FailingSynth())
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("Oi, tudo bem?")]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert messenger.voices == [] and messenger.texts == ["🎤 oi", "Oi, tudo bem?"]


async def test_if_telegram_refuses_the_voice_the_text_goes_instead(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    voice = services(tmp_path, FakeStt("oi"), FakeSynth())
    messenger = VoiceMessenger(make_ogg())
    messenger.fail_voice = True
    async with Scenario(FakeProvider([say("Oi, tudo bem?")]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert messenger.texts[-1] == "Oi, tudo bem?"


async def test_a_note_the_brain_could_not_understand_is_answered_in_text(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    voice = services(tmp_path, FakeStt("obrigado"), FakeSynth())
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert messenger.texts == [voice_note.NOT_UNDERSTOOD_MESSAGE] and messenger.voices == []


async def test_voice_off_on_the_server_gets_a_friendly_text(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("x")]), tmp_path) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert len(messenger.texts) == 1 and "desligada" in messenger.texts[0]


async def test_a_long_or_failed_download_never_reaches_the_brain(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path) as s:
        bridge = make_bridge(bridges, s, messenger, voice_max_seconds=60)
        await bridge.handle(voice_msg(duration=61))  # too long: not even downloaded
        messenger.fail_download = True
        await bridge.handle(voice_msg(message_id=2))
        messenger.fail_download = False
        messenger.audio = b"\x00" * (tg.MAX_VOICE_BYTES + 1)  # the size was not told, the bytes are
        await bridge.handle(msg(None, message_id=3, voice=tg.VoiceNote("f", 5, None)))
    assert messenger.texts == [tg.VOICE_TOO_LONG, tg.VOICE_DOWNLOAD_FAILED, tg.VOICE_TOO_LONG]


async def test_a_voice_message_needs_the_login_when_it_is_required(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path) as s:
        bridge = make_bridge(bridges, s, messenger, require_login=True)
        await bridge.handle(voice_msg())
        assert s.server.connections == []
    assert messenger.texts == [tg.LOGIN_REQUIRED]


async def test_a_voice_message_from_a_stranger_is_ignored(
    tmp_path: Path, bridges: list[tg.TelegramBridge]
) -> None:
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("não deveria")]), tmp_path) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg(user_id=999))
        assert s.server.connections == []
    assert messenger.texts == [] and messenger.voices == []


async def test_the_voice_note_text_never_reaches_the_event_log(
    tmp_path: Path, bridges: list[tg.TelegramBridge], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_telegram import RecordingEventLog

    log = RecordingEventLog()
    monkeypatch.setattr(tg, "event_log", log)
    voice = services(tmp_path, FakeStt("segredo do cofre"), FakeSynth())
    messenger = VoiceMessenger(make_ogg())
    async with Scenario(FakeProvider([say("Anotado.")]), tmp_path, voice=voice) as s:
        bridge = make_bridge(bridges, s, messenger)
        await bridge.handle(voice_msg())
    assert "segredo do cofre" not in repr(log.calls) and "Anotado" not in repr(log.calls)


def test_a_telegram_voice_update_becomes_an_incoming_with_the_note() -> None:
    from tests.test_telegram import _update

    incoming = tg.incoming_from_update(
        _update(
            text=None,
            voice={"file_id": "f1", "file_unique_id": "u", "duration": 7, "file_size": 900},
        )
    )
    assert incoming is not None and incoming.text is None
    assert incoming.voice == tg.VoiceNote("f1", 7, 900)


async def test_the_messenger_downloads_and_sends_voice_messages() -> None:
    calls: list[tuple[str, Any]] = []

    class File:
        async def download_as_bytearray(self) -> bytearray:
            return bytearray(b"ogg")

    class Sent:
        message_id = 77

    class FakeBot:
        async def get_file(self, file_id: str) -> File:
            calls.append(("get_file", file_id))
            return File()

        async def send_voice(self, **kwargs: Any) -> Sent:
            calls.append(("send_voice", kwargs))
            return Sent()

        async def send_chat_action(self, **kwargs: Any) -> None:
            calls.append(("action", kwargs["action"]))

    messenger = tg.PTBMessenger(FakeBot())
    assert await messenger.download_voice("abc") == b"ogg"
    assert await messenger.send_voice(CHAT, b"audio") == 77
    await messenger.recording(CHAT)
    assert calls == [
        ("get_file", "abc"),
        ("send_voice", {"chat_id": CHAT, "voice": b"audio"}),
        ("action", "record_voice"),
    ]


async def test_the_real_remote_client_returns_the_whole_note(tmp_path: Path) -> None:
    voice = services(tmp_path, FakeStt("oi"), FakeSynth())
    async with Scenario(FakeProvider([say("Olá!")]), tmp_path, voice=voice) as s:
        client = RemoteClient(
            f"ws://127.0.0.1:{s.server.port}/v1/ws", TOKEN, device_id="t-1", kind="telegram"
        )
        await client.start()
        try:
            result = await client.audio(make_ogg())
        finally:
            await client.close()
    assert result.transcript is not None and result.transcript.text == "oi"
    assert result.chat.finish == "ok" and result.reply is not None and result.reply.data
