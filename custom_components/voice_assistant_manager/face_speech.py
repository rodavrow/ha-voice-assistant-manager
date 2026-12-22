# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reply spoken by ElevenLabs, with the avatar's face changes timed to the speech.

The reply's text is cut into parts (the first sentence alone, so the speech starts soon,
then up to PART_CHARS at a time), each part is asked of ElevenLabs with character timings
(elevenlabs.py), and each tag's face (face_timeline.py) gets the moment it is said,
counted from the start of the reply's audio. The next part is asked for while the
current one plays, so no gap opens between them.

When ElevenLabs fails, the assistant's normal voice says what is left: all of the reply
when nothing was said yet, the rest of it otherwise. Faces then stay as they are.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, Final

import aiohttp

from . import elevenlabs
from .elevenlabs import ElevenLabsError, Piece, Voice
from .face_timeline import (
    change,
    face_marks,
    letters_before,
    seconds_before,
    spoken_letters,
    tag_report,
)

_LOGGER = logging.getLogger(__name__)

# A later part gathers sentences up to about this many characters.
PART_CHARS: Final = 200
# Parts asked of ElevenLabs at once: the one playing and the next.
_AHEAD: Final = 2
# A sentence end (with closing quotes or brackets) and the space after it, or a blank line.
_PART_END: Final = re.compile(r"[.!?…][\"')\]]*\s+|\n\n")

NormalVoice = Callable[[AsyncIterator[str]], AsyncIterator[bytes]]
# What one part brings: its pieces of speech, then an error or None at the end.
_Pieces = asyncio.Queue[Piece | ElevenLabsError | None]


class FaceLog:
    """The face changes of one reply, passed on to a stream once there is one."""

    def __init__(self) -> None:
        # For the copy of the whole clip, and for the stream: placed differently when the
        # voice gives no timings (tts.py).
        self.changes: list[dict[str, Any]] = []
        self._streamed: list[dict[str, Any]] = []
        self._send: Callable[[Mapping[str, Any]], None] | None = None

    def add(self, item: dict[str, Any]) -> None:
        self.changes.append(item)
        self.stream(item)

    def stream(self, item: dict[str, Any]) -> None:
        """A change for the stream only."""
        self._streamed.append(item)
        if self._send is not None:
            self._send(item)

    def attach(self, send: Callable[[Mapping[str, Any]], None]) -> None:
        """Send every change so far, and each one that follows, to `send`."""
        self._send = send
        for item in self._streamed:
            send(item)


def _outside_tags(text: str, position: int) -> bool:
    return text.count("[", 0, position) <= text.count("]", 0, position)


def _cut(buffer: str, first: bool) -> int | None:
    """Where the next part ends in `buffer`, or None to wait for more text."""
    ends: list[int] = []
    for match in _PART_END.finditer(buffer):
        if not _outside_tags(buffer, match.start()):
            continue
        if first or "\n\n" in match.group():
            return match.end()
        ends.append(match.end())
    if len(buffer) < PART_CHARS or not ends:
        return None
    fitting = [end for end in ends if end <= PART_CHARS]
    return fitting[-1] if fitting else ends[0]


async def segments(texts: AsyncIterator[str]) -> AsyncIterator[str]:
    """The reply in parts: the first sentence, then sentences up to PART_CHARS together."""
    buffer = ""
    first = True
    async for piece in texts:
        buffer += piece
        while (cut := _cut(buffer, first)) is not None:
            yield buffer[:cut]
            buffer, first = buffer[cut:], False
    if buffer.strip():
        yield buffer


async def _fetch(
    session: aiohttp.ClientSession, voice: Voice, part: str, out: _Pieces
) -> None:
    try:
        async for piece in elevenlabs.async_stream(session, voice, part):
            await out.put(piece)
    except ElevenLabsError as err:
        await out.put(err)
        return
    await out.put(None)


async def async_speak(
    session: aiohttp.ClientSession,
    voice: Voice,
    texts: AsyncIterator[str],
    accepted: frozenset[str],
    table: Mapping[str, str],
    log: FaceLog,
    normal: NormalVoice | None = None,
    current: str | None = None,
) -> AsyncIterator[bytes]:
    """The reply's audio as ElevenLabs says it; its face changes go to `log`.

    `normal` says what is left when ElevenLabs fails. Without it, a failure before any
    audio raises ElevenLabsError and a later one ends the reply there. `current` is the
    face the reply opens with, so a tag that repeats it changes nothing.
    """
    parts: asyncio.Queue[tuple[str, _Pieces] | BaseException | None] = asyncio.Queue()
    ahead = asyncio.Semaphore(_AHEAD)
    fetches: list[asyncio.Task[None]] = []

    async def produce() -> None:
        try:
            async for part in segments(texts):
                await ahead.acquire()
                pieces: _Pieces = asyncio.Queue()
                fetches.append(asyncio.create_task(_fetch(session, voice, part, pieces)))
                await parts.put((part, pieces))
        except Exception as err:  # noqa: BLE001 - handed to the reader, which raises it
            await parts.put(err)
            return
        await parts.put(None)

    async def rest(first: str) -> AsyncIterator[str]:
        """The text from the part that failed to the end, for the normal voice."""
        yield first
        while (item := await parts.get()) is not None:
            if isinstance(item, BaseException):
                raise item
            ahead.release()
            yield item[0]

    producer = asyncio.create_task(produce())
    offset = 0.0
    any_audio = False
    try:
        while (item := await parts.get()) is not None:
            if isinstance(item, BaseException):
                raise item
            part, pieces = item
            marks = face_marks(part, accepted, table, current)
            if marks:
                current = marks[-1].face
            pending = [(mark, letters_before(part, mark.position)) for mark in marks]
            alignment: list[tuple[str, float, float]] = []
            heard = 0.0
            asked = time.monotonic()
            while (piece := await pieces.get()) is not None:
                if isinstance(piece, ElevenLabsError):
                    if normal is None:
                        if not any_audio:
                            raise piece
                        _LOGGER.warning("ElevenLabs stopped part way through a reply: %s", piece)
                        return
                    _LOGGER.warning(
                        "ElevenLabs failed (%s); the normal voice says %s",
                        piece, "the rest of the reply" if any_audio else "the reply",
                    )
                    ahead.release()
                    async for audio in normal(rest(part)):
                        yield audio
                    return
                if not heard:
                    _LOGGER.debug(
                        "Face: ElevenLabs part at %.2f s of the reply, first audio after a wait "
                        "of %.2f s; tags: %s",
                        offset, time.monotonic() - asked, tag_report(part, accepted, table),
                    )
                alignment.extend(piece.alignment)
                have = spoken_letters(alignment)
                for mark, letters in [(m, n) for m, n in pending if n <= have]:
                    pending.remove((mark, letters))
                    log.add(change(mark.face, at_s=offset + seconds_before(alignment, letters)))
                heard += elevenlabs.seconds_of(piece.audio)
                any_audio = True
                yield piece.audio
            for mark, letters in pending:
                log.add(change(mark.face, at_s=offset + seconds_before(alignment, letters)))
            _LOGGER.debug(
                "Face: ElevenLabs part done, %.2f s of audio, timings for %d of %d letters",
                heard, spoken_letters(alignment), letters_before(part, len(part)),
            )
            offset += heard
            ahead.release()
    finally:
        producer.cancel()
        for task in fetches:
            task.cancel()
        for task in [producer, *fetches]:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
