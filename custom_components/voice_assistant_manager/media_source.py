# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hands a photo that is being looked at to Home Assistant's AI Task (photo.py).

AI Task takes its attachments as media references, so the photo of a turn is on offer
here under a one-time token while the describing agent is asked. Nothing is listed and
nothing is kept: the media browser shows this source as empty.
"""

from __future__ import annotations

from typing import Final

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.components.media_source.models import MediaImage
from homeassistant.core import HomeAssistant

from . import photo
from .const import DOMAIN

NAME: Final = "Voice Assistant Manager (photos are not kept)"


async def async_get_media_source(hass: HomeAssistant) -> PhotoSource:
    return PhotoSource(hass)


class PhotoSource(MediaSource):
    """Serves the photo under a token to whoever was handed the token."""

    name = NAME

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    async def async_get_media_image(self, item: MediaSourceItem) -> MediaImage | None:
        found = photo.fetch(self.hass, item.identifier)
        if found is None:
            return None
        return MediaImage(content=found.data, mime_type=found.mime_type)

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        raise Unresolvable("A photo shown to an assistant cannot be played.")

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        if item.identifier:
            raise BrowseError("Photos shown to an assistant are not kept.")
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=None,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.IMAGE,
            title=NAME,
            can_play=False,
            can_expand=True,
            children=[],
        )
