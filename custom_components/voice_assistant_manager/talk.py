# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Talking to an assistant's avatar from the Voice Manager page.

The page opens one LiveTalking session for the assistant's avatar, through here, as the
chat stage does, and sends the microphone into Home Assistant's own voice pipeline for
that assistant. The turn that follows is an ordinary one, asked by the logged-in user
without a satellite. Its reply is streamed into the page's session (avatar_stream.py) the
way a display is fed, so the page plays the voice from the same stream as the lips.

One talk per assistant. A talk is the user's who opened it: only their turns without a
satellite are fed to it, and only they can close it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import data_keys
from . import photo as photos
from .avatar import (
    CONF_AVATAR_ID,
    CONF_URL,
    LiveTalkingClient,
    LiveTalkingError,
    async_live_room,
    enabled_avatar,
    max_sessions,
    normalize_url,
    present_device_sessions,
    stage_sessions,
)

_LOGGER = logging.getLogger(__name__)

CALL_TIMEOUT = 10.0
# What a turn asked on the page is noted under where a satellite's entity id would be.
_ASKER = "talk:"


class TalkRefused(Exception):
    """A talk cannot be opened. `key` names the reason, as a text of en.json's errors."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


@dataclass(eq=False)
class Talk:
    """One user talking to one assistant's avatar on a page."""

    user_id: str
    base_url: str
    session: str
    # The photo the person took to ask about, until the turn that uses it (photo.py).
    photo: photos.Photo | None = None
    # A video call (call.py) and not a talk: ordinary turns of this user are not fed to it.
    call: bool = False
    # Told when the talk is over. Set while a call runs on it.
    ended: Callable[[], None] | None = None


def _talks(hass: HomeAssistant) -> dict[str, Talk]:
    """The open talks, by the assistant's entry id."""
    talks: dict[str, Talk] = data_keys.domain_data(hass).setdefault(data_keys.TALKS, {})
    return talks


def sessions(hass: HomeAssistant) -> frozenset[str]:
    """The LiveTalking sessions of the open talks."""
    return frozenset(talk.session for talk in _talks(hass).values())


def current(hass: HomeAssistant, entry_id: str) -> Talk | None:
    """The open talk or call with this assistant."""
    return _talks(hass).get(entry_id)


def _over(talk: Talk) -> None:
    if talk.ended is not None:
        talk.ended()


async def async_open(
    hass: HomeAssistant, entry: ConfigEntry, user_id: str, sdp: str, *, call: bool = False
) -> str:
    """Open the assistant's avatar for the page's offer: the answer SDP.

    Opening again as the same user replaces their session. Raises TalkRefused.
    """
    talks = _talks(hass)
    avatar = enabled_avatar(entry)
    url = normalize_url(str(avatar.get(CONF_URL) or "")) if avatar else None
    if avatar is None or url is None:
        raise TalkRefused("talk_no_avatar")
    replaced = talks.get(entry.entry_id)
    if replaced is not None and replaced.user_id != user_id:
        raise TalkRefused("talk_busy")
    others = sessions(hass) - ({replaced.session} if replaced else set())
    taken = len(present_device_sessions(hass)) + len(stage_sessions(hass)) + len(others)
    if taken >= max_sessions(hass):
        raise TalkRefused("talk_no_room")
    live = await async_live_room(hass, [url])
    # The session this talk replaces is still counted there.
    if live is not None and live + (1 if replaced else 0) < 1:
        raise TalkRefused("talk_no_room")
    client = LiveTalkingClient(async_get_clientsession(hass), url)
    try:
        async with asyncio.timeout(CALL_TIMEOUT):
            answer, session = await client.async_offer(sdp, str(avatar.get(CONF_AVATAR_ID) or ""))
    except (aiohttp.ClientError, TimeoutError, LiveTalkingError) as err:
        _LOGGER.warning("Talk: LiveTalking refused a session (%s)", type(err).__name__)
        raise TalkRefused("talk_livetalking") from err
    # Opening again keeps a photo that waits to be asked about.
    photo = replaced.photo if replaced else None
    talks[entry.entry_id] = Talk(user_id, url, session, photo, call)
    if replaced is not None:
        _over(replaced)
    _LOGGER.debug("Talk: %s opened session %s", entry.title, session)
    return answer


@callback
def close(
    hass: HomeAssistant, entry_id: str, user_id: str | None = None, only: Talk | None = None
) -> None:
    """End the talk with this assistant: the user's own, or whoever's when none is named.
    With `only`, that very talk and not one that took its place.
    The page closes its stream itself, which ends the session on LiveTalking."""
    talks = _talks(hass)
    talk = talks.get(entry_id)
    if talk is not None and user_id in (None, talk.user_id) and only in (None, talk):
        del talks[entry_id]
        _over(talk)


def asking(
    hass: HomeAssistant, entry_id: str, user_id: str | None, satellite: str | None
) -> str | None:
    """What to note a turn under so its reply reaches the page (avatar_stream.turn_started):
    set when the one talking to this assistant asked without a satellite, else None."""
    talk = _talks(hass).get(entry_id)
    if satellite or talk is None or talk.call or not user_id or talk.user_id != user_id:
        return None
    return f"{_ASKER}{entry_id}"


def set_photo(
    hass: HomeAssistant, entry_id: str, user_id: str, photo: photos.Photo | None
) -> None:
    """Keep the photo the one talking to this assistant took, or drop it (None).

    Raises TalkRefused when this user has no talk open with the assistant.
    """
    talk = _talks(hass).get(entry_id)
    if talk is None or talk.user_id != user_id:
        raise TalkRefused("photo_no_talk")
    talk.photo = photo


def take_photo(
    hass: HomeAssistant, entry_id: str, user_id: str | None, satellite: str | None
) -> photos.Photo | None:
    """The photo that goes with a turn of the one talking to this assistant, taken off the
    talk so that it is used once. None for a turn from a satellite or from anyone else, and
    for a photo that waited too long."""
    talk = _talks(hass).get(entry_id)
    if satellite or talk is None or not user_id or talk.user_id != user_id:
        return None
    photo, talk.photo = talk.photo, None
    return photo if photo is not None and photo.fresh else None


def target(hass: HomeAssistant, asker: str) -> Talk | None:
    """The talk a turn was noted under, if it is still open."""
    if not asker.startswith(_ASKER):
        return None
    return _talks(hass).get(asker.removeprefix(_ASKER))


def async_get_pipelines(hass: HomeAssistant) -> list[Any]:
    """Home Assistant's voice pipelines; none when they are not set up here."""
    try:
        # Only when someone talks: the component brings in what a server without voice
        # pipelines has not installed.
        from homeassistant.components import assist_pipeline  # noqa: PLC0415

        return list(assist_pipeline.async_get_pipelines(hass))
    except (ImportError, KeyError):
        return []


def pipeline_for(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """The voice pipeline the page talks through: one that hears, asks this assistant and
    speaks with one of its avatar voices, so that the reply reaches the avatar. None when
    there is no such pipeline."""
    registry = er.async_get(hass)
    own = er.async_entries_for_config_entry(registry, entry.entry_id)
    agents = {item.entity_id for item in own if item.domain == "conversation"}
    voices = {item.entity_id for item in own if item.domain == "tts"}
    for pipeline in async_get_pipelines(hass):
        if (
            pipeline.conversation_engine in agents
            and pipeline.tts_engine in voices
            and pipeline.stt_engine
        ):
            return str(pipeline.id)
    return None
