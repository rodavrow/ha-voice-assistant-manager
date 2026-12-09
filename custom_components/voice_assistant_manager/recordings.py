# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recorded chat shows: the video files and what is known of each.

A chat shown with its avatars can be recorded (chat_record.py). Each recording is one MP4 in
Home Assistant's media folder, so it can also be played from the media browser, and one item
in this list, which the Voice Manager page shows: there it is renamed, described, downloaded
and deleted. Nothing is deleted here unless a person asks.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal, get_args

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import data_keys
from .const import DOMAIN

STORAGE_VERSION: Final = 1
STORAGE_KEY: Final = f"{DOMAIN}.recordings"
# The folder in Home Assistant's media folder, and the one used when it has none.
FOLDER: Final = "chat_shows"
FALLBACK_FOLDER: Final = f"{DOMAIN}_chat_shows"
# Where a recording is put together; what is left of one that failed stays there.
WORK: Final = ".work"
MAX_TITLE: Final = 120
MAX_DESCRIPTION: Final = 500

# working: being fetched and put together. failed: it could not be.
State = Literal["working", "ready", "failed"]
_STATES: Final[tuple[State, ...]] = get_args(State)
_ID: Final = re.compile(r"[0-9a-f]{32}")
_UNSAFE: Final = re.compile(r"[^\w -]+")


@dataclass
class Recording:
    """One recorded chat."""

    id: str
    title: str
    # When the chat started, as an ISO time.
    started: str
    names: list[str] = field(default_factory=list)
    description: str = ""
    state: State = "working"
    # The file's name in the folder, once there is one.
    file: str = ""
    seconds: float = 0.0
    size: int = 0


def new_id() -> str:
    return uuid.uuid4().hex


def file_name(started: datetime, names: list[str], recording_id: str) -> str:
    """A name that says what the file is to someone who finds it in the media folder."""
    who = _UNSAFE.sub("", " and ".join(names)).strip() or "Chat"
    when = dt_util.as_local(started).strftime("%Y-%m-%d %H%M")
    return f"{when} {who[:60]} {recording_id[:6]}.mp4"


def _valid(raw: Any) -> Recording | None:
    if not isinstance(raw, dict):
        return None
    recording_id, title, started = raw.get("id"), raw.get("title"), raw.get("started")
    file = raw.get("file", "")
    state: State | None = next((s for s in _STATES if s == raw.get("state")), None)
    if (
        not isinstance(recording_id, str)
        or not _ID.fullmatch(recording_id)
        or not isinstance(title, str)
        or not isinstance(started, str)
        or state is None
        or not isinstance(file, str)
        # Only a plain name in the folder: nothing stored here may point elsewhere.
        or Path(file).name != file
    ):
        return None
    names = raw.get("names")
    seconds, size = raw.get("seconds"), raw.get("size")
    return Recording(
        id=recording_id,
        title=title,
        started=started,
        names=[n for n in names if isinstance(n, str)] if isinstance(names, list) else [],
        description=str(raw.get("description") or ""),
        state=state,
        file=file,
        seconds=float(seconds) if isinstance(seconds, (int, float)) else 0.0,
        size=size if isinstance(size, int) and not isinstance(size, bool) else 0,
    )


class Library:
    """The recordings, newest first, saved to .storage when they change."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, list[dict[str, Any]]]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY
        )
        self._items: dict[str, Recording] = {}

    @property
    def folder(self) -> Path:
        media = self._hass.config.media_dirs.get("local")
        if media:
            return Path(media) / FOLDER
        return Path(self._hass.config.path(FALLBACK_FOLDER))

    def work_folder(self, recording_id: str) -> Path:
        return self.folder / WORK / recording_id

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        raw = stored.get("recordings") if isinstance(stored, dict) else None
        for item in raw if isinstance(raw, list) else []:
            recording = _valid(item)
            if recording is None:
                continue
            if recording.state == "working":
                # Home Assistant stopped while it was being put together.
                recording.state = "failed"
            self._items[recording.id] = recording

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"recordings": [asdict(item) for item in self._items.values()]}
        )

    def listing(self) -> list[Recording]:
        return sorted(self._items.values(), key=lambda item: item.started, reverse=True)

    def get(self, recording_id: str) -> Recording | None:
        return self._items.get(recording_id)

    def path(self, recording_id: str) -> Path | None:
        """The video file of a recording that is ready."""
        recording = self._items.get(recording_id)
        if recording is None or recording.state != "ready" or not recording.file:
            return None
        return self.folder / recording.file

    async def async_add(self, recording: Recording) -> None:
        self._items[recording.id] = recording
        await self._async_save()

    async def async_changed(self) -> None:
        """Save what the caller changed on a recording."""
        await self._async_save()

    async def async_drop(self, recording_id: str) -> None:
        """Take a recording that came to nothing off the list. It has no files yet."""
        if self._items.pop(recording_id, None) is not None:
            await self._async_save()

    async def async_edit(self, recording_id: str, title: str, description: str) -> bool:
        """Rename and describe a recording. False when there is none, or no title."""
        recording = self._items.get(recording_id)
        title = " ".join(title.split())[:MAX_TITLE]
        if recording is None or not title:
            return False
        recording.title = title
        recording.description = description.strip()[:MAX_DESCRIPTION]
        await self._async_save()
        return True

    async def async_delete(self, recording_id: str) -> bool:
        """Remove a recording and its files. False when there is none, or it is being made."""
        recording = self._items.get(recording_id)
        if recording is None or recording.state == "working":
            return False
        file = self.folder / recording.file if recording.file else None
        work = self.work_folder(recording_id)

        def remove() -> None:
            if file is not None:
                file.unlink(missing_ok=True)
            shutil.rmtree(work, ignore_errors=True)

        await self._hass.async_add_executor_job(remove)
        del self._items[recording_id]
        await self._async_save()
        return True


async def async_get_library(hass: HomeAssistant) -> Library:
    """The one library, loaded on first use."""
    data = data_keys.domain_data(hass)
    async with data.setdefault(data_keys.RECORDINGS_LOCK, asyncio.Lock()):
        if data_keys.RECORDINGS not in data:
            library = Library(hass)
            await library.async_load()
            data[data_keys.RECORDINGS] = library
    loaded: Library = data[data_keys.RECORDINGS]
    return loaded
