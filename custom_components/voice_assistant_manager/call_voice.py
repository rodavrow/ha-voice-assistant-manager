# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The voice of a video call, on its way to the avatar.

One streamed reply stays open on the page's LiveTalking session for the whole call and is
held in the silences, so an answer never has to wait for the one before to have played. An
interruption cancels that reply and opens the next.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Final

import aiohttp
from homeassistant.util import ulid

from .avatar import LiveTalkingClient, LiveTalkingError
from .face_timeline import change as face_change

_LOGGER = logging.getLogger(__name__)

PCM_RATE: Final = 16000
_BYTES_PER_SECOND: Final = PCM_RATE * 2
# LiveTalking gets this long to open a reply, an earlier one that still ends included.
OPEN_TIMEOUT: Final = 3.0
_OPEN_AGAIN_AFTER: Final = 0.1
_BUSY: Final = 409
# Without audio for HOLD_AFTER the reply is held, and again every HOLD_EVERY.
HOLD_AFTER: Final = 0.5
HOLD_EVERY: Final = 2.0
# LiveTalking keeps back what comes after a hold until it has more than 0.3 s of it. This
# much silence before each hold lets the end of an answer, or a very short one, go.
_TAIL: Final = b"\x00" * int(_BYTES_PER_SECOND * 0.32)
# How far the avatar runs behind the audio it is sent, roughly. Only for `speaking`.
BEHIND: Final = 0.5
# The agent's voice comes faster than it is said. LiveTalking gets it this far ahead, in
# pieces: a face change that comes later than its audio can only show after all of it. More
# than LiveTalking's own 0.3 s buffer, so a hiccup on the network does not make a gap.
AHEAD: Final = 1.0
_PIECE: Final = int(_BYTES_PER_SECOND * 0.2)
# The words of an answer, with the face it starts with, come just after its first audio,
# which waits this long for them.
WORDS_TIMEOUT: Final = 0.25
# A reply that LiveTalking ends sooner than this after opening is no use opening again.
_TOO_SOON: Final = 2.0
HEARTBEAT: Final = 15.0


class AvatarLost(Exception):
    """LiveTalking does not take the voice any more."""


class AvatarVoice:
    """Says what it is given through one LiveTalking session."""

    def __init__(
        self, session: aiohttp.ClientSession, base_url: str, session_id: str
    ) -> None:
        self._http = session
        self._base_url = base_url
        self._session_id = session_id
        self._socket: aiohttp.ClientWebSocketResponse | None = None
        self._opened = 0.0
        # Audio to say. An event in it: wait for that first. Empty audio: only wakes the sender.
        self._audio: asyncio.Queue[bytes | asyncio.Event] = asyncio.Queue()
        # Bytes given to say and sent, over the whole call; the count at which the reply
        # that is open began; and the silence sent in that reply besides.
        self._given = 0
        self._sent = 0
        self._began = 0
        self._silence = 0
        # Face changes not sent yet: the face, and its second of the call's speech.
        self._faces: list[tuple[str, float]] = []
        self._interrupted = asyncio.Event()
        self._until = 0.0

    @property
    def until(self) -> float:
        """When the avatar has said everything, about, on the monotonic clock."""
        return self._until

    @property
    def position(self) -> float:
        """The second of the call's speech at which what is said next will start."""
        return self._given / _BYTES_PER_SECOND

    def wait_for(self, words: asyncio.Event) -> None:
        """Hold what is said next until the event, WORDS_TIMEOUT at most."""
        self._audio.put_nowait(words)

    def face(self, face: str, at: float) -> None:
        """Change the face at a second of the call's speech."""
        self._faces.append((face, at))
        self._audio.put_nowait(b"")

    def say(self, pcm: bytes) -> None:
        self._given += len(pcm)
        self._until = max(self._until, time.monotonic() + BEHIND) + len(pcm) / _BYTES_PER_SECOND
        for start in range(0, len(pcm), _PIECE):
            self._audio.put_nowait(pcm[start : start + _PIECE])

    def interrupt(self) -> None:
        """Stop the avatar and drop what it did not say yet. What is said next is kept."""
        # A new queue: the sender of the reply that stops here cannot take from it.
        self._audio = asyncio.Queue()
        self._faces.clear()
        self._sent = self._given
        self._until = 0.0
        self._interrupted.set()

    async def async_open(self) -> None:
        """Open a reply on the session. Raises AvatarLost."""
        try:
            async with asyncio.timeout(OPEN_TIMEOUT):
                # LiveTalking does not tell when it is free again, so it is asked.
                while (socket := await self._async_try_open()) is None:  # noqa: ASYNC110
                    await asyncio.sleep(_OPEN_AGAIN_AFTER)
                self._socket = socket
                message = await socket.receive()
            if message.type is not aiohttp.WSMsgType.TEXT or message.json().get("type") != "ready":
                raise AvatarLost
        except (aiohttp.ClientError, TimeoutError, ValueError, AttributeError) as err:
            _LOGGER.warning("Call: LiveTalking took no voice (%s)", type(err).__name__)
            raise AvatarLost from err
        self._opened = time.monotonic()
        self._began = self._sent
        self._silence = 0

    async def _async_try_open(self) -> aiohttp.ClientWebSocketResponse | None:
        """The socket, or None while an earlier reply is still ending."""
        try:
            return await self._http.ws_connect(
                f"{self._base_url}/stream_audio",
                params={"sessionid": self._session_id, "reply_id": ulid.ulid_now()},
                heartbeat=HEARTBEAT,
            )
        except aiohttp.WSServerHandshakeError as err:
            if err.status == _BUSY:
                return None
            raise

    async def async_run(self) -> None:
        """Send the voice until cancelled. Raises AvatarLost when that cannot go on."""
        while True:
            if self._socket is None:
                await self.async_open()
            socket = self._socket
            assert socket is not None  # noqa: S101
            tasks = [
                asyncio.create_task(self._async_send(socket, self._audio)),
                asyncio.create_task(self._async_listen(socket)),
                asyncio.create_task(self._async_interrupted()),
            ]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            if self._interrupted.is_set():
                self._interrupted.clear()
                await self._async_stop_avatar()
            elif time.monotonic() - self._opened < _TOO_SOON:
                raise AvatarLost
            await self.async_close()

    async def _async_interrupted(self) -> None:
        await self._interrupted.wait()

    async def _async_stop_avatar(self) -> None:
        try:
            await LiveTalkingClient(self._http, self._base_url).async_interrupt(self._session_id)
        except (aiohttp.ClientError, TimeoutError, LiveTalkingError) as err:
            _LOGGER.warning("Call: the avatar could not be stopped (%s)", type(err).__name__)
            raise AvatarLost from err

    async def _async_send(
        self, socket: aiohttp.ClientWebSocketResponse, audio: asyncio.Queue[bytes | asyncio.Event]
    ) -> None:
        holding = False
        played = 0.0  # when what was sent has been said, about
        while True:
            try:
                async with asyncio.timeout(HOLD_EVERY if holding else HOLD_AFTER):
                    piece = await audio.get()
            except TimeoutError:
                if not holding:
                    self._silence += len(_TAIL)
                    await socket.send_bytes(_TAIL)
                await socket.send_json({"type": "hold"})
                holding = True
                continue
            if isinstance(piece, asyncio.Event):
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(WORDS_TIMEOUT):
                        await piece.wait()
                continue
            await self._async_send_faces(socket)
            if not piece:
                continue
            holding = False
            now = time.monotonic()
            played = max(played, now) + len(piece) / _BYTES_PER_SECOND
            # Counted before it is sent: an interruption counts it as said or dropped.
            self._sent += len(piece)
            await socket.send_bytes(piece)
            if played - now > AHEAD:
                await asyncio.sleep(played - now - AHEAD)

    async def _async_send_faces(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        while self._faces:
            face, at = self._faces.pop(0)
            at_s = at + (self._silence - self._began) / _BYTES_PER_SECOND
            item = face_change(face, at_s=at_s)
            _LOGGER.debug(
                "Call: face change %s, %.2f s ahead of the audio sent", item,
                at - self._sent / _BYTES_PER_SECOND,
            )
            await socket.send_json({"type": "face", **item})

    async def _async_listen(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        """Ends when LiveTalking cancels or closes the reply."""
        async for message in socket:
            if message.type is aiohttp.WSMsgType.ERROR:
                return

    async def async_close(self) -> None:
        socket, self._socket = self._socket, None
        if socket is not None:
            await socket.close()
