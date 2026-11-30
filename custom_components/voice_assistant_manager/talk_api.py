# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a page may ask for to talk to an avatar, shared by the two pages' commands.

The Voice Manager page (panel_api.py, administrators) and My assistant (mine_api.py, the
people of an assistant) each decide who may ask; what happens then is the same and is
here. A talk always belongs to the user who opened it (talk.py).
"""

from __future__ import annotations

import base64
import binascii
import time
from collections.abc import Mapping
from typing import Any, Final

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from . import photo as photos
from . import talk
from .avatar import enabled_avatar
from .ws_helpers import error_text, refused

# An SDP offer is a few kilobytes.
MAX_SDP: Final = 64 * 1024
# A photo as text: base64 is a third longer than the picture it holds.
MAX_PHOTO_TEXT: Final = photos.MAX_PHOTO_BYTES * 4 // 3 + 8


def unavailable(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """Why this assistant's avatar cannot be talked to at all, as an error key, or None.

    What can only be told by trying (LiveTalking's room, someone else talking) is not
    looked at here.
    """
    if enabled_avatar(entry) is None:
        return "talk_no_avatar"
    if talk.pipeline_for(hass, entry) is None:
        return "talk_no_pipeline"
    return None


def photo_view(hass: HomeAssistant, entry: ConfigEntry, *, public: bool) -> dict[str, Any]:
    """Whether a photo can be shown in a talk. `public` leaves out which agent looks, for a
    page of someone who is no administrator."""
    state = photos.photo_state(hass, entry.options).as_dict()
    return {"ready": state["ready"]} if public else state


async def async_open(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: Mapping[str, Any],
    entry: ConfigEntry | None,
    *,
    public: bool = False,
    texts: Mapping[str, str] | None = None,
) -> None:
    """Open the assistant's avatar for the page, and name the pipeline to talk through.

    The talk is closed when the page says so or when its connection ends. `texts` gives
    another error key for a reason, for a page whose reader cannot fix it themselves.
    """
    user_id = connection.user.id
    try:
        if entry is None:
            raise talk.TalkRefused("talk_no_router")
        pipeline = talk.pipeline_for(hass, entry)
        if pipeline is None:
            raise talk.TalkRefused("talk_no_pipeline")
        answer = await talk.async_open(hass, entry, user_id, msg["sdp"])
    except talk.TalkRefused as failed:
        key = (texts or {}).get(failed.key, failed.key)
        connection.send_result(msg["id"], refused(await error_text(hass, key)))
        return
    entry_id = entry.entry_id

    @callback
    def gone() -> None:
        talk.close(hass, entry_id, user_id)

    connection.subscriptions[msg["id"]] = gone
    connection.send_result(
        msg["id"],
        {
            "ok": True,
            "sdp": answer,
            "pipeline": pipeline,
            "photo": photo_view(hass, entry, public=public),
        },
    )


async def async_keep_photo(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: Mapping[str, Any],
    entry: ConfigEntry | None,
) -> None:
    """Keep a photo for the next turn of the page's talk with this assistant.

    Refused, with the reason, when it is no picture, when photos cannot be looked at for
    this assistant, or when this user has no talk open with it.
    """
    try:
        if entry is None:
            raise talk.TalkRefused("talk_no_router")
        state = photos.photo_state(hass, entry.options)
        if state.reason is not None:
            raise talk.TalkRefused(state.reason)
        try:
            data = base64.b64decode(msg["data"], validate=True)
        except (binascii.Error, ValueError) as err:
            raise talk.TalkRefused("photo_not_a_picture") from err
        kind = photos.image_type(data)
        if kind is None:
            raise talk.TalkRefused("photo_not_a_picture")
        if len(data) > photos.MAX_PHOTO_BYTES:
            raise talk.TalkRefused("photo_too_large")
        talk.set_photo(
            hass, entry.entry_id, connection.user.id, photos.Photo(data, kind, time.monotonic())
        )
    except talk.TalkRefused as failed:
        connection.send_result(msg["id"], refused(await error_text(hass, failed.key)))
        return
    connection.send_result(msg["id"], {"ok": True})
