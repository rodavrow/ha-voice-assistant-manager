# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video call with an assistant: an ElevenLabs agent with the assistant's avatar.

Beside the normal flow, not in it: no pipeline, no router and no home control. The page's
microphone goes to the agent all the time (elevenlabs_agent.py), and the agent's voice goes
to the avatar the page opened as for a talk (call_voice.py, talk.py).

A call costs minutes, so it always ends: when someone hangs up or the page goes away, after
MAX_SECONDS, after SILENCE_SECONDS without anyone speaking, and when either side fails.
Whatever ends it, both sides are closed.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from array import array
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass
from typing import Any, Final

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .avatar import CONF_CALL_AGENT, CONF_ELEVENLABS_KEY
from .call_faces import CallFaces, Placed
from .call_voice import AvatarLost, AvatarVoice
from .elevenlabs_agent import (
    AgentError,
    Answered,
    Conversation,
    Heard,
    Interrupted,
    Speech,
    async_connect,
)
from .emotion import strip_audio_tags
from .talk import Talk

_LOGGER = logging.getLogger(__name__)

MAX_SECONDS: Final = 600
SILENCE_SECONDS: Final = 60
# The microphone waits here while the network is slow; the oldest goes first when full.
_MAX_WAITING: Final = 100
# A sample this loud is somebody speaking (about -30 dB). Only to measure the delay.
_LOUD: Final = 1000


@dataclass(frozen=True)
class Agent:
    """The ElevenLabs agent an avatar's calls go to."""

    key: str
    agent_id: str


@dataclass(frozen=True)
class Ending:
    """Why a call ended, as a text of en.json's errors; "" when somebody hung up."""

    key: str = ""
    reason: str = ""


def agent_of(settings: Mapping[str, Any]) -> Agent | None:
    """The agent in an avatar's settings, or None when it cannot be called."""
    agent_id = str(settings.get(CONF_CALL_AGENT) or "")
    key = str(settings.get(CONF_ELEVENLABS_KEY) or "")
    return Agent(key, agent_id) if agent_id and key else None


class Call:
    """One call, on the talk its page opened. async_run is the call; end() hangs up."""

    def __init__(
        self,
        hass: HomeAssistant,
        opened: Talk,
        agent: Agent,
        variables: Mapping[str, str],
        tell: Callable[[dict[str, Any]], None],
        faces: CallFaces | None = None,
    ) -> None:
        """`variables` fill the agent's prompt (call_context.py). Without `faces` the
        avatar's face does not follow the tags."""
        self._http = async_get_clientsession(hass)
        self._agent = agent
        self._variables = variables
        self._faces = faces
        self._tell = tell
        self._voice = AvatarVoice(self._http, opened.base_url, opened.session)
        self._microphone: asyncio.Queue[bytes] = asyncio.Queue(_MAX_WAITING)
        self._hung_up = asyncio.Event()
        self._last_words = time.monotonic()
        # Speech with a lower id belongs to an answer that was interrupted.
        self._said_from = 0
        # When the person was last loud enough to be speaking, until an answer starts.
        self._last_loud: float | None = None
        # The words of the answer being said: set once they came. None between answers.
        self._words: asyncio.Event | None = None
        # An interrupted answer's words have not come yet. They are not those of the next one.
        self._words_dropped = False
        # Where that answer started, in seconds of the call's speech, and when.
        self._started_at = 0.0
        self._first_audio = 0.0

    @callback
    def end(self) -> None:
        self._hung_up.set()

    @callback
    def hear(self, pcm: bytes) -> None:
        """A piece of the microphone, in the rate the page was told."""
        if self._microphone.full():
            self._microphone.get_nowait()
        self._microphone.put_nowait(pcm)
        samples = array("h", pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        if max(samples) >= _LOUD:
            self._last_loud = time.monotonic()

    async def async_run(self) -> Ending:
        """The whole call. Returns why it ended, with both sides closed."""
        began = time.monotonic()
        ending = await self._async_first(self._async_hung_up(), self._async_talk())
        _LOGGER.debug(
            "Call: ended after %.0f s (%s)", time.monotonic() - began, ending.key or "hung up"
        )
        return ending

    async def _async_first(self, *steps: Coroutine[Any, Any, Ending]) -> Ending:
        """Run the steps together until one ends, then stop the others."""
        tasks = [asyncio.create_task(step) for step in steps]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        first = next(task for task in tasks if task in done)
        try:
            return first.result()
        except AgentError as err:
            return Ending(err.key, err.reason)
        except AvatarLost:
            return Ending("call_avatar_lost")
        except (aiohttp.ClientError, ConnectionError) as err:
            _LOGGER.warning("Call: the connection was lost (%s)", type(err).__name__)
            return Ending("call_elevenlabs")
        except Exception:
            _LOGGER.exception("Call: stopped by an unexpected error")
            return Ending("call_failed")

    async def _async_hung_up(self) -> Ending:
        await self._hung_up.wait()
        return Ending()

    async def _async_talk(self) -> Ending:
        try:
            # The avatar first: it costs nothing, and without it there is no call.
            await self._voice.async_open()
            return await self._async_first(self._async_speak(), self._async_with_agent())
        finally:
            await self._voice.async_close()

    async def _async_speak(self) -> Ending:
        await self._voice.async_run()
        return Ending("call_avatar_lost")

    async def _async_with_agent(self) -> Ending:
        agent = await async_connect(
            self._http, self._agent.key, self._agent.agent_id, self._variables
        )
        try:
            self._last_words = time.monotonic()
            self._tell(
                {"type": "started", "sample_rate": agent.input_rate, "seconds": MAX_SECONDS}
            )
            return await self._async_first(
                self._async_listen(agent), self._async_answer(agent), self._async_watch()
            )
        finally:
            await agent.async_close()

    async def _async_listen(self, agent: Conversation) -> Ending:
        while True:
            await agent.async_send(await self._microphone.get())

    async def _async_answer(self, agent: Conversation) -> Ending:
        async for event in agent.async_events():
            if isinstance(event, Speech):
                self._say(event)
                continue
            self._last_words = now = time.monotonic()
            left = max(0.0, self._voice.until - now)
            if isinstance(event, Interrupted):
                _LOGGER.debug("Call: interrupted with about %.1f s left to say", left)
                self._said_from = event.event_id
                self._voice.interrupt()
                self._words_dropped = self._words is not None and not self._words.is_set()
                self._words = None
            elif isinstance(event, Heard):
                _LOGGER.debug("Call: words heard with about %.1f s left to say", left)
                self._tell({"type": "you", "text": event.text})
            else:
                self._answered(event)
        return Ending("call_agent_left")

    def _answer_words(self) -> asyncio.Event:
        """The words of the answer under way. One starts when the avatar has nothing left
        to say; its first audio then waits a moment for the words."""
        if self._words is None or (
            self._voice.until <= time.monotonic() and self._voice.position > self._started_at
        ):
            self._words = asyncio.Event()
            self._started_at = self._voice.position
            if self._faces is not None:
                self._faces.begin(self._started_at)
                self._voice.wait_for(self._words)
        return self._words

    def _say(self, speech: Speech) -> None:
        if speech.event_id < self._said_from:
            return
        self._words_dropped = False
        self._answer_words()
        at = self._voice.position
        if at == self._started_at:
            self._first_audio = time.monotonic()
        if at == self._started_at and self._last_loud is not None:
            _LOGGER.debug(
                "Call: the answer came %.2f s after the person stopped speaking, %s",
                time.monotonic() - self._last_loud,
                "with timings" if speech.timings else "without timings",
            )
            self._last_loud = None
        if self._faces is not None:
            self._show(self._faces.spoken(speech.timings, at))
        self._voice.say(speech.pcm)

    def _answered(self, answer: Answered) -> None:
        self._tell({"type": "reply", "text": strip_audio_tags(answer.text)})
        if answer.corrected:
            # Only what is left of an answer that was interrupted: its faces are done.
            return
        if self._words_dropped:
            self._words_dropped = False
            return
        words = self._answer_words()
        words_late = self._voice.position > self._started_at
        if self._faces is not None:
            _LOGGER.debug(
                "Call: the words came %.2f s after the voice, with %.2f s of it here; tags: %s",
                time.monotonic() - self._first_audio if words_late else 0.0,
                self._voice.position - self._started_at, self._faces.report(answer.text),
            )
            self._show(self._faces.said(answer.text))
        words.set()

    def _show(self, placed: Placed) -> None:
        for face, at in placed:
            self._voice.face(face, at)

    async def _async_watch(self) -> Ending:
        """End a call that runs too long or in which nobody speaks any more."""
        latest = time.monotonic() + MAX_SECONDS
        while True:
            now = time.monotonic()
            silent = max(self._last_words, self._voice.until) + SILENCE_SECONDS
            if now >= latest:
                return Ending("call_time_up")
            if now >= silent:
                return Ending("call_silent")
            await asyncio.sleep(min(latest, silent) - now)
