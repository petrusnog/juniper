"""Audio files to PCM and back, for voice notes (the Telegram channel; T-voice-note).

The cloud STT takes 16 kHz mono PCM and the cloud voice gives PCM; a chat app sends and plays
Ogg/Opus. ``ffmpeg`` does the conversion in a child process (no shell, fixed arguments, input
and output through pipes, a time limit and a cap on the decoded length), so nothing from the
message ever reaches a command line. The demuxer is forced to Ogg: the bytes come from outside.
"""

from __future__ import annotations

import asyncio
import shutil
from typing import Final

from brain.voice.errors import VoiceError

STT_RATE: Final = 16_000
MAX_NOTE_SECONDS: Final = 300
OPUS_BITRATE: Final = "32k"
RUN_TIMEOUT_SECONDS: Final = 30.0
MAX_OUTPUT_BYTES: Final = STT_RATE * 2 * MAX_NOTE_SECONDS  # the decoded PCM, never more than this

NO_CODEC_MESSAGE: Final = "O servidor não tem o ffmpeg para converter áudio."
BAD_AUDIO_MESSAGE: Final = "Não consegui ler esse áudio."


def available() -> bool:
    return shutil.which("ffmpeg") is not None


async def _run(args: list[str], data: bytes) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise VoiceError("not_configured", NO_CODEC_MESSAGE)
    process = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(data), RUN_TIMEOUT_SECONDS)
    except (TimeoutError, asyncio.CancelledError):
        process.kill()
        await process.wait()
        raise
    if process.returncode != 0 or not out:
        raise VoiceError("invalid_audio", BAD_AUDIO_MESSAGE)
    return out


async def decode_to_pcm(data: bytes, rate: int = STT_RATE) -> bytes:
    """Ogg (Opus or Vorbis) bytes to 16-bit mono PCM at ``rate`` Hz. Raises `VoiceError`."""
    try:
        pcm = await _run(
            [
                "-f",
                "ogg",
                "-i",
                "pipe:0",
                "-t",
                str(MAX_NOTE_SECONDS),
                "-f",
                "s16le",
                "-ac",
                "1",
                "-ar",
                str(rate),
                "pipe:1",
            ],
            data,
        )
    except TimeoutError as exc:
        raise VoiceError("invalid_audio", BAD_AUDIO_MESSAGE) from exc
    return pcm[:MAX_OUTPUT_BYTES]


async def encode_ogg_opus(pcm: bytes, rate: int) -> bytes:
    """16-bit mono PCM to an Ogg/Opus voice note. Raises `VoiceError`."""
    try:
        return await _run(
            [
                "-f",
                "s16le",
                "-ar",
                str(rate),
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-b:a",
                OPUS_BITRATE,
                "-application",
                "voip",
                "-f",
                "ogg",
                "pipe:1",
            ],
            pcm,
        )
    except TimeoutError as exc:
        raise VoiceError("api_error", "A conversão do áudio demorou demais.") from exc
