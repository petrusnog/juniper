"""A voice note, heard and answered as a whole (the Telegram channel).

The phone app talks in a live session (VAD, barge-in, sentences streamed while the model still
writes). A chat app sends one recording and expects one recording back, so here each side is a
single step: ``hear`` turns the file into the text of the turn (the same glossary, correction and
"ask to repeat" rules as the live voice) and ``speak`` turns the written reply into a voice note.
Neither raises for an expected failure: the outcome says what happened and the channel falls
back to text.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Final, Literal

from brain.eventlog import event_log
from brain.voice import codec
from brain.voice.correction import correct, should_ask
from brain.voice.errors import VoiceError
from brain.voice.services import VoiceServices
from brain.voice.text import SentenceChunker

CANT_HEAR_MESSAGE: Final = "Não consegui te ouvir agora. Pode mandar o áudio de novo, ou escrever?"
NOT_UNDERSTOOD_MESSAGE: Final = "Não consegui entender esse áudio. Pode repetir?"
NOT_SURE_MESSAGE: Final = "Não tenho certeza se entendi direito. Pode repetir?"
BAD_AUDIO_MESSAGE: Final = codec.BAD_AUDIO_MESSAGE + " Pode mandar de novo?"
NO_CODEC_MESSAGE: Final = codec.NO_CODEC_MESSAGE

_LINK_OR_CODE = re.compile(r"https?://|www\.|```", re.IGNORECASE)

HearOutcome = Literal["ok", "unclear", "not_sure", "cannot_hear", "bad_audio", "no_codec"]


@dataclass(frozen=True)
class Heard:
    outcome: HearOutcome
    text: str = ""
    original: str | None = None  # what the engine wrote, when a glossary term was put right

    @property
    def message(self) -> str:
        """What to answer, in text, when the note did not become a turn."""
        return {
            "cannot_hear": CANT_HEAR_MESSAGE,
            "unclear": NOT_UNDERSTOOD_MESSAGE,
            "not_sure": NOT_SURE_MESSAGE,
            "bad_audio": BAD_AUDIO_MESSAGE,
            "no_codec": NO_CODEC_MESSAGE,
            "ok": "",
        }[self.outcome]


@dataclass(frozen=True)
class Spoken:
    """The reply as a voice note. ``audio`` is None when it could not be made: send the text.

    ``text_too`` is true when the voice leaves something out (links, code, the cut-off tail), so
    the text must go along with it.
    """

    audio: bytes | None
    text_too: bool = False


async def hear(services: VoiceServices, data: bytes) -> Heard:
    """The text of an Ogg voice note, or why there is none. Never raises."""
    try:
        pcm = await codec.decode_to_pcm(data, codec.STT_RATE)
    except VoiceError as exc:
        return Heard("no_codec" if exc.code == "not_configured" else "bad_audio")
    heard = await services.stt.listen(pcm, codec.STT_RATE, await _prompt(services))
    if heard.text is None:
        # `local`: the cloud ear is out (nobody on the other side can listen for us); otherwise
        # it was silence or a known hallucination
        return Heard("cannot_hear" if heard.local else "unclear")
    text, original = heard.text, None
    if services.correct_terms:
        try:
            fixed = correct(heard.text, await services.glossary.terms(), heard.confidence)
        except Exception as exc:  # noqa: BLE001 - a bug here must not cost the user the phrase
            event_log.log("error", where="voice.note.correct", type=type(exc).__name__)
        else:
            if fixed.changed:
                text, original = fixed.text, fixed.original
                _touch(services, [f.term for f in fixed.fixes])
    if original is None and should_ask(text, heard.confidence, services.repeat_below):
        event_log.log("voice", action="asked_repeat", confidence=round(heard.confidence or 0, 2))
        return Heard("not_sure")
    return Heard("ok", text, original)


async def _prompt(services: VoiceServices) -> str:
    if not services.contextual:
        return ""
    try:
        return await services.glossary.prompt()
    except Exception as exc:  # noqa: BLE001 - the note must be transcribed anyway
        event_log.log("error", where="voice.note.glossary", type=type(exc).__name__)
        return ""


def _touch(services: VoiceServices, terms: list[str]) -> None:
    learned = services.learned
    if learned is None:
        return

    async def touch() -> None:
        for term in terms:
            try:
                await asyncio.to_thread(learned.touch, term)
            except Exception as exc:  # noqa: BLE001 - recency is a courtesy
                event_log.log("error", where="voice.note.touch", type=type(exc).__name__)
                return

    asyncio.get_running_loop().create_task(touch())


async def speak(services: VoiceServices, reply: str) -> Spoken:
    """The reply as one Ogg/Opus voice note, with the same voice, budget and fallback as the app.

    Never raises. If any sentence could not be made by the cloud voice (budget gone, quota,
    network) there is no audio at all: half a sentence of voice and half of text is worse than
    the text.
    """
    chunker = SentenceChunker(max_chars=services.max_spoken_chars)
    sentences = [*chunker.feed(reply), *chunker.flush()]
    if not sentences:
        return Spoken(None)
    text_too = chunker.truncated or bool(_LINK_OR_CODE.search(reply))
    pcm = bytearray()
    rate = 0
    for sentence in sentences:
        spoken = await services.speech.speak(sentence)
        if spoken.audio is None:
            return Spoken(None)
        pcm += spoken.audio
        rate = services.speech.sample_rate or rate
    if not rate:
        return Spoken(None)
    try:
        audio = await codec.encode_ogg_opus(bytes(pcm), rate)
    except VoiceError as exc:
        event_log.log("voice", action="note_encode_failed", code=exc.code)
        return Spoken(None)
    return Spoken(audio, text_too)
