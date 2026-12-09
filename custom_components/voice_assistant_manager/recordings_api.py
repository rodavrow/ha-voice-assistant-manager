# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recorded chat shows on the Voice Manager page: list, rename, delete and download.

Administrators only, like the rest of that page. A video is downloaded from an address
that Home Assistant signs for a short while, since a browser's download carries no login.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta
from http import HTTPStatus
from typing import Any, Final

import voluptuous as vol
from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.http import KEY_HASS_USER, HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant

from . import recordings
from .const import DOMAIN

PREFIX: Final = f"{DOMAIN}/recordings"
URL: Final = f"/api/{DOMAIN}/recordings"
# How long a download's address works.
LINK_LIFETIME: Final = timedelta(minutes=5)
_ID: Final = vol.Match(r"^[0-9a-f]{32}$")


def shown(library: recordings.Library) -> list[dict[str, Any]]:
    """The recordings as the page shows them, newest first."""
    return [asdict(item) for item in library.listing()]


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{PREFIX}/list"})
@websocket_api.async_response
async def ws_list(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    library = await recordings.async_get_library(hass)
    connection.send_result(msg["id"], {"recordings": shown(library)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{PREFIX}/edit",
        vol.Required("recording"): _ID,
        vol.Required("title"): vol.All(str, vol.Length(max=recordings.MAX_TITLE)),
        vol.Required("description"): vol.All(str, vol.Length(max=recordings.MAX_DESCRIPTION)),
    }
)
@websocket_api.async_response
async def ws_edit(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Rename and describe a recording."""
    library = await recordings.async_get_library(hass)
    ok = await library.async_edit(msg["recording"], msg["title"], msg["description"])
    connection.send_result(msg["id"], {"ok": ok, "recordings": shown(library)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): f"{PREFIX}/delete", vol.Required("recording"): _ID}
)
@websocket_api.async_response
async def ws_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    library = await recordings.async_get_library(hass)
    ok = await library.async_delete(msg["recording"])
    connection.send_result(msg["id"], {"ok": ok, "recordings": shown(library)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): f"{PREFIX}/link", vol.Required("recording"): _ID}
)
@websocket_api.async_response
async def ws_link(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """An address the video can be downloaded from for a few minutes, or "" for none."""
    library = await recordings.async_get_library(hass)
    if library.path(msg["recording"]) is None:
        connection.send_result(msg["id"], {"url": ""})
        return
    url = async_sign_path(hass, f"{URL}/{msg['recording']}", LINK_LIFETIME)
    connection.send_result(msg["id"], {"url": url})


class RecordingView(HomeAssistantView):
    """Serves one video as a download."""

    url = URL + "/{recording}"
    name = f"api:{DOMAIN}:recordings"

    async def get(self, request: web.Request, recording: str) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        user = request.get(KEY_HASS_USER)
        if user is None or not user.is_admin:
            return web.Response(status=HTTPStatus.UNAUTHORIZED)
        library = await recordings.async_get_library(hass)
        path = library.path(recording)
        if path is None or not await hass.async_add_executor_job(path.is_file):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.FileResponse(
            path,
            headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
        )


def async_register_recordings(hass: HomeAssistant) -> None:
    """Register the commands and the download. Called once per start."""
    for command in (ws_list, ws_edit, ws_delete, ws_link):
        websocket_api.async_register_command(hass, command)
    hass.http.register_view(RecordingView())
