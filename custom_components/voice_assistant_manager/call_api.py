# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a page may ask for to have a video call (call.py).

Opening shows the avatar and costs nothing. Starting brings in the ElevenLabs agent, which
costs minutes, so a page does that once the avatar shows and its microphone is open.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from . import call_context, emotion, talk
from .avatar import enabled_avatar
from .call import Call, agent_of
from .call_faces import CallFaces
from .mine import my_router
from .ws_helpers import error_text, refused

# The longest piece of microphone taken at once: a second at 48 kHz.
_MAX_PIECE: Final = 96_000


async def async_open(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: Mapping[str, Any],
    entry: ConfigEntry | None,
) -> None:
    """Open the assistant's avatar for a call by one of its two people."""
    user_id = connection.user.id
    try:
        if entry is None:
            raise talk.TalkRefused("talk_no_router")
        if my_router(hass, user_id, entry.entry_id) is None:
            raise talk.TalkRefused("call_not_yours")
        avatar = enabled_avatar(entry)
        if avatar is None:
            raise talk.TalkRefused("talk_no_avatar")
        if agent_of(avatar) is None:
            raise talk.TalkRefused("call_no_agent")
        answer = await talk.async_open(hass, entry, user_id, msg["sdp"], call=True)
    except talk.TalkRefused as failed:
        connection.send_result(msg["id"], refused(await error_text(hass, failed.key)))
        return
    entry_id = entry.entry_id
    opened = talk.current(hass, entry_id)
    if opened is None:
        # Closed in the meantime, as when the assistant was reloaded.
        text = await error_text(hass, "talk_no_router")
        connection.send_result(msg["id"], refused(text))
        return

    @callback
    def gone() -> None:
        talk.close(hass, entry_id, only=opened)

    connection.subscriptions[msg["id"]] = gone
    connection.send_result(msg["id"], {"ok": True, "sdp": answer, "call": opened.session})


async def async_start(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: Mapping[str, Any],
    entry: ConfigEntry | None,
) -> None:
    """Bring in the agent on an opened call, and tell the page what happens in it.

    The events are `started`, `you`, `reply` and at last `ended` with why, in plain words.
    """
    user_id = connection.user.id
    opened = talk.current(hass, entry.entry_id) if entry is not None else None
    mine = my_router(hass, user_id, entry.entry_id) if entry is not None else None
    avatar = enabled_avatar(entry) if entry is not None else None
    agent = agent_of(avatar) if avatar is not None else None
    if (
        entry is None
        or opened is None
        or mine is None
        or avatar is None
        or agent is None
        or not opened.call
        or opened.user_id != user_id
        or opened.session != msg["call"]
        or opened.ended is not None
    ):
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, await error_text(hass, "call_not_open")
        )
        return
    entry_id, title = entry.entry_id, entry.title

    @callback
    def tell(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    @callback
    def hear(
        _hass: HomeAssistant, _connection: websocket_api.ActiveConnection, pcm: bytes
    ) -> None:
        # Whole 16-bit samples only.
        if 0 < len(pcm) <= _MAX_PIECE and len(pcm) % 2 == 0:
            calling.hear(pcm)

    handler, forget = connection.async_register_binary_handler(hear)

    @callback
    def told(event: dict[str, Any]) -> None:
        tell({**event, "handler": handler} if event["type"] == "started" else event)

    faces = (
        CallFaces(emotion.accepted_emotions(entry), emotion.face_table(entry))
        if emotion.face_follows_on(entry)
        else None
    )
    told_first = call_context.variables(hass, entry, mine, avatar)
    calling = Call(hass, opened, agent, told_first, told, faces)
    opened.ended = calling.end

    async def run() -> None:
        try:
            ending = await calling.async_run()
        finally:
            forget()
            connection.subscriptions.pop(msg["id"], None)
            talk.close(hass, entry_id, only=opened)
        text = ""
        if ending.key:
            text = await error_text(hass, ending.key, reason=ending.reason)
        tell({"type": "ended", "text": text})

    connection.subscriptions[msg["id"]] = calling.end
    connection.send_result(msg["id"])
    hass.async_create_background_task(run(), f"video call with {title}")


@callback
def close(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: Mapping[str, Any]
) -> None:
    """Hang up the page's own call. One that is over is no error."""
    opened = talk.current(hass, msg["entry_id"])
    if (
        opened is not None
        and opened.call
        and opened.user_id == connection.user.id
        and opened.session == msg["call"]
    ):
        talk.close(hass, msg["entry_id"], only=opened)
    connection.send_result(msg["id"], {"ok": True})
