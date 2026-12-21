# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Speech from ElevenLabs with the time of every character, for the avatar's face.

Home Assistant's text-to-speech gives audio but no timings, so for an avatar whose face
follows the reply (face_timeline.py) the speech is asked of ElevenLabs directly, with the
avatar's own key and voice. The audio is MP3 at a fixed bitrate, so its length is known
from its size. Nothing here logs the key or the text.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote

import aiohttp

from .face_timeline import Timed

API: Final = "https://api.elevenlabs.io"
DEFAULT_MODEL: Final = "eleven_v3"  # the model that performs audio tags such as [laughs]
OUTPUT_FORMAT: Final = "mp3_44100_128"
EXTENSION: Final = "mp3"
_BYTES_PER_SECOND: Final = 128_000 / 8
# Connecting gets this long; the speech itself may take as long as it takes to say.
CONNECT_TIMEOUT: Final = 5.0
# No audio for this long ends the request.
READ_TIMEOUT: Final = 20.0
# Timings that go back by more than this start again from 0 for their chunk.
_RESTART: Final = 0.01


class ElevenLabsError(Exception):
    """ElevenLabs refused, failed or answered with something that is not speech."""


@dataclass(frozen=True)
class Voice:
    """What a request needs: the key, the voice and the model."""

    api_key: str
    voice_id: str
    model_id: str = DEFAULT_MODEL


@dataclass(frozen=True)
class Piece:
    """A chunk of speech: its audio, and the timings of the characters it says.

    The times count from the start of this request's audio.
    """

    audio: bytes
    alignment: list[Timed]


def seconds_of(audio: bytes) -> float:
    """How long MP3 audio at the requested bitrate lasts."""
    return len(audio) / _BYTES_PER_SECOND


def _timings(raw: Any) -> list[Timed]:
    """The (character, start, end) list of an alignment, or [] when there is none."""
    if not isinstance(raw, Mapping):
        return []
    chars = raw.get("characters")
    starts = raw.get("character_start_times_seconds")
    ends = raw.get("character_end_times_seconds")
    if not (isinstance(chars, Sequence) and isinstance(starts, Sequence)
            and isinstance(ends, Sequence)) or not len(chars) == len(starts) == len(ends):
        return []
    timed: list[Timed] = []
    for char, start, end in zip(chars, starts, ends, strict=True):
        if not isinstance(char, str) or not all(
            isinstance(t, int | float) and not isinstance(t, bool) for t in (start, end)
        ):
            return []
        timed.append((char, float(start), float(end)))
    return timed


def _objects(buffer: str) -> tuple[list[Any], str]:
    """The complete JSON objects at the start of `buffer`, and what is left of it."""
    decoder = json.JSONDecoder()
    found: list[Any] = []
    at = 0
    while True:
        while at < len(buffer) and buffer[at].isspace():
            at += 1
        if at >= len(buffer):
            return found, ""
        try:
            value, at = decoder.raw_decode(buffer, at)
        except json.JSONDecodeError:
            return found, buffer[at:]
        found.append(value)


def _piece(value: Any) -> Piece:
    if not isinstance(value, Mapping):
        raise ElevenLabsError("an answer that is not an object")
    try:
        audio = base64.b64decode(str(value.get("audio_base64") or ""), validate=True)
    except (binascii.Error, ValueError) as err:
        raise ElevenLabsError("audio that is not base64") from err
    timed = _timings(value.get("alignment")) or _timings(value.get("normalized_alignment"))
    return Piece(audio, timed)


async def async_stream(
    session: aiohttp.ClientSession, voice: Voice, text: str
) -> AsyncIterator[Piece]:
    """Speak `text`, chunk by chunk as ElevenLabs makes it. Raises ElevenLabsError."""
    url = f"{API}/v1/text-to-speech/{quote(voice.voice_id, safe='')}/stream/with-timestamps"
    timeout = aiohttp.ClientTimeout(connect=CONNECT_TIMEOUT, sock_read=READ_TIMEOUT)
    try:
        async with session.post(
            url,
            params={"output_format": OUTPUT_FORMAT},
            json={"text": text, "model_id": voice.model_id},
            headers={"xi-api-key": voice.api_key},
            timeout=timeout,
        ) as response:
            if response.status != 200:
                raise ElevenLabsError(f"ElevenLabs answered with status {response.status}")
            heard = 0.0  # seconds of audio so far
            last_end = 0.0
            buffer = ""
            async for data in response.content.iter_any():
                buffer += data.decode("utf-8", errors="replace")
                values, buffer = _objects(buffer)
                for value in values:
                    piece = _piece(value)
                    if piece.alignment and piece.alignment[0][1] + _RESTART < last_end:
                        piece = Piece(
                            piece.audio, [(c, s + heard, e + heard) for c, s, e in piece.alignment]
                        )
                    if piece.alignment:
                        last_end = piece.alignment[-1][2]
                    heard += seconds_of(piece.audio)
                    yield piece
            if buffer.strip():
                raise ElevenLabsError("an answer that is not JSON")
    except aiohttp.ClientError as err:
        raise ElevenLabsError(f"ElevenLabs could not be reached ({type(err).__name__})") from err
    except TimeoutError as err:
        raise ElevenLabsError("ElevenLabs took too long") from err
