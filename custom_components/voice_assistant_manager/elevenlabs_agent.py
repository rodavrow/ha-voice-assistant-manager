# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A live conversation with an ElevenLabs agent: their protocol, and nothing else.

The API key only buys a signed address; the conversation runs on that. Neither the key,
nor the address, nor what is said is logged.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any, Final

import aiohttp

from .face_timeline import Timed

_LOGGER = logging.getLogger(__name__)

API: Final = "https://api.elevenlabs.io"
# Asking for the address, connecting and the agent's first message together.
CONNECT_TIMEOUT: Final = 10.0
# How often the socket is pinged, so a connection that died without a word is noticed.
HEARTBEAT: Final = 15.0
OUTPUT_RATE: Final = 16000
_PCM = re.compile(r"^pcm_(\d{4,5})$")
_NORMAL_CLOSE: Final = 1000
_CLOSED: Final = (
    aiohttp.WSMsgType.CLOSE,
    aiohttp.WSMsgType.CLOSING,
    aiohttp.WSMsgType.CLOSED,
    aiohttp.WSMsgType.ERROR,
)
# How much of ElevenLabs' own words about a problem is passed on.
_MAX_REASON: Final = 200


class AgentError(Exception):
    """The conversation cannot go on. `key` names why, as a text of en.json's errors;
    `reason` is what ElevenLabs said about it, if anything."""

    def __init__(self, key: str, reason: str = "") -> None:
        super().__init__(key)
        self.key = key
        self.reason = reason


@dataclass(frozen=True)
class Speech:
    """A piece of the agent's voice, 16 kHz mono 16-bit. Ids go up through a call."""

    pcm: bytes
    event_id: int
    # When each character is said, in seconds; empty when the voice does not tell.
    timings: tuple[Timed, ...] = ()


@dataclass(frozen=True)
class Interrupted:
    """The person spoke over the agent: speech with a lower id is not to be said."""

    event_id: int


@dataclass(frozen=True)
class Heard:
    """What the person said."""

    text: str


@dataclass(frozen=True)
class Answered:
    """What the agent says, its audio tags included. `corrected` after an interruption: what
    it got to say."""

    text: str
    corrected: bool = False


AgentEvent = Speech | Interrupted | Heard | Answered


def _part(message: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    part = message.get(name)
    return part if isinstance(part, Mapping) else {}


def _event_id(event: Mapping[str, Any]) -> int:
    value = event.get("event_id")
    return value if isinstance(value, int) else 0


def _timings(raw: object) -> tuple[Timed, ...]:
    """The characters of an alignment with their start and end, or () without a whole one."""
    if not isinstance(raw, Mapping):
        return ()
    lists = [raw.get(k) for k in ("chars", "char_start_times_ms", "char_durations_ms")]
    if not all(isinstance(item, list) for item in lists):
        return ()
    try:
        return tuple(
            (str(char), float(start) / 1000, (float(start) + float(length)) / 1000)
            for char, start, length in zip(*lists, strict=True)
        )
    except (TypeError, ValueError):
        return ()


def parse(message: Mapping[str, Any]) -> AgentEvent | None:
    """The event in a message of the agent, or None for one a call has no use for."""
    kind = message.get("type")
    if kind == "audio":
        event = _part(message, "audio_event")
        try:
            pcm = base64.b64decode(event.get("audio_base_64") or "", validate=True)
        except (binascii.Error, TypeError, ValueError):
            return None
        return Speech(pcm, _event_id(event), _timings(event.get("alignment"))) if pcm else None
    if kind == "interruption":
        return Interrupted(_event_id(_part(message, "interruption_event")))
    if kind == "user_transcript":
        text = _part(message, "user_transcription_event").get("user_transcript")
        return Heard(text) if isinstance(text, str) else None
    if kind == "agent_response":
        text = _part(message, "agent_response_event").get("agent_response")
        return Answered(text) if isinstance(text, str) else None
    if kind == "agent_response_correction":
        event = _part(message, "agent_response_correction_event")
        text = event.get("corrected_agent_response")
        return Answered(text, corrected=True) if isinstance(text, str) else None
    return None


def _rate(audio_format: object) -> int | None:
    """The sample rate of a raw PCM format such as pcm_16000, or None for another format."""
    found = _PCM.match(audio_format) if isinstance(audio_format, str) else None
    return int(found.group(1)) if found else None


async def _message(socket: aiohttp.ClientWebSocketResponse) -> Mapping[str, Any]:
    """The next message; an empty one for something that is no JSON object.

    Raises AgentError when the conversation is over.
    """
    message = await socket.receive()
    if message.type in _CLOSED:
        code = message.data if message.type is aiohttp.WSMsgType.CLOSE else socket.close_code
        reason = message.extra if message.type is aiohttp.WSMsgType.CLOSE else ""
        _LOGGER.debug("Call: ElevenLabs closed the conversation (%s)", code)
        if code == _NORMAL_CLOSE:
            raise AgentError("call_agent_left")
        raise AgentError("call_broke_off", str(reason or code or "")[:_MAX_REASON])
    if message.type is not aiohttp.WSMsgType.TEXT:
        return {}
    try:
        payload = message.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, Mapping) else {}


class Conversation:
    """An open conversation with an agent."""

    def __init__(self, socket: aiohttp.ClientWebSocketResponse, input_rate: int) -> None:
        self._socket = socket
        # The sample rate the agent wants the microphone in.
        self.input_rate = input_rate

    async def async_send(self, pcm: bytes) -> None:
        await self._socket.send_json({"user_audio_chunk": base64.b64encode(pcm).decode("ascii")})

    async def async_events(self) -> AsyncIterator[AgentEvent]:
        """What happens in the conversation. Raises AgentError when it is over."""
        while True:
            message = await _message(self._socket)
            if message.get("type") == "ping":
                pong = {"type": "pong", "event_id": _event_id(_part(message, "ping_event"))}
                await self._socket.send_json(pong)
            elif (event := parse(message)) is not None:
                yield event

    async def async_close(self) -> None:
        await self._socket.close()


async def _async_signed_url(session: aiohttp.ClientSession, key: str, agent_id: str) -> str:
    async with session.get(
        f"{API}/v1/convai/conversation/get-signed-url",
        params={"agent_id": agent_id},
        headers={"xi-api-key": key},
        allow_redirects=False,
    ) as response:
        try:
            payload = await response.json(content_type=None)
        except ValueError:
            payload = None
        payload = payload if isinstance(payload, Mapping) else {}
        if response.status != 200:  # noqa: PLR2004 - HTTP OK
            # A short code such as missing_permissions; their message is left out.
            code = str(_part(payload, "detail").get("status") or "")[:64]
            _LOGGER.warning(
                "Call: ElevenLabs refused the agent (HTTP %d, %s)", response.status, code
            )
            if response.status in (401, 403):
                raise AgentError("call_key")
            raise AgentError(
                "call_agent" if response.status in (400, 404, 422) else "call_elevenlabs"
            )
    url = payload.get("signed_url")
    # wss for https: what is said never goes over the internet in the clear.
    scheme = "wss://" if API.startswith("https://") else "ws://"
    if not isinstance(url, str) or not url.startswith(scheme):
        raise AgentError("call_elevenlabs")
    return url


async def async_connect(
    session: aiohttp.ClientSession, key: str, agent_id: str, variables: Mapping[str, str]
) -> Conversation:
    """Start a conversation with the agent, which may speak at once. Raises AgentError.

    `variables` fill the {{names}} in the agent's prompt.
    """
    socket: aiohttp.ClientWebSocketResponse | None = None
    connected = False
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            url = await _async_signed_url(session, key, agent_id)
            socket = await session.ws_connect(url, heartbeat=HEARTBEAT)
            await socket.send_json(
                {
                    "type": "conversation_initiation_client_data",
                    "dynamic_variables": dict(variables),
                }
            )
            while (message := await _message(socket)).get("type") != (
                "conversation_initiation_metadata"
            ):
                pass
        about = _part(message, "conversation_initiation_metadata_event")
        output = about.get("agent_output_audio_format")
        # An agent that does not say takes 16 kHz PCM, their default.
        wanted = about.get("user_input_audio_format") or f"pcm_{OUTPUT_RATE}"
        input_rate = _rate(wanted)
        if _rate(output) != OUTPUT_RATE or input_rate is None:
            _LOGGER.warning("Call: the agent uses %s out and %s in", output, wanted)
            raise AgentError("call_format")
        connected = True
        return Conversation(socket, input_rate)
    except (aiohttp.ClientError, TimeoutError, ConnectionError) as err:
        # Only the kind of error: its text can hold the signed address.
        _LOGGER.warning("Call: ElevenLabs could not be reached (%s)", type(err).__name__)
        raise AgentError("call_elevenlabs") from None
    finally:
        if socket is not None and not connected:
            await socket.close()
