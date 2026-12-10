# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Records a chat show that is shown with its avatars, as one video file.

Nothing is taken from the stream on its way to the screen: LiveTalking records each of the
chat's two sessions itself, next to what it sends, and notes when each line started and
ended in that recording (its cues). Home Assistant only starts and stops those recordings
with the chat. After the chat it fetches the two files and puts them together with ffmpeg
as the screen showed them: the speaking avatar across the picture, the other in an inset,
the chat's photo first across the picture and then in an inset of its own, and the lines as
a subtitle track. The result goes to the library (recordings.py).

So the video is the avatars and voices exactly as LiveTalking made them, laid out again; it
is not a capture of the screen. Whatever fails here, the chat itself goes on untouched.
"""

from __future__ import annotations

import asyncio
import io
import logging
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final, TypeGuard

import aiohttp
from homeassistant.core import HomeAssistant

from . import chat_compose, recordings, stage
from . import photo as photos
from .avatar import LiveTalkingClient, LiveTalkingError

_LOGGER = logging.getLogger(__name__)

# How long LiveTalking has to finish a recording's file after it was stopped.
READY_WAIT: Final = 300.0
READY_POLL: Final = 2.0
MAX_FILE_BYTES: Final = 2 * 1024**3
# Putting a recording together may take this long, or this many times its length.
COMPOSE_TIMEOUT: Final = 900.0
COMPOSE_FACTOR: Final = 6.0
# Home Assistant has other work: the encoder gets two threads.
THREADS: Final = "2"
MAX_TOPIC_IN_TITLE: Final = 60
_ERROR_TAIL: Final = 600
# Files in a recording's work folder.
SUBTITLES: Final = "lines.srt"
MOVES: Final = "moves.txt"

_FAILURES = (aiohttp.ClientError, TimeoutError, LiveTalkingError)
_PHOTO_EXTENSIONS: Final = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


class RecordFailed(Exception):
    """A recording could not be put together; the message says why, for the log."""


@dataclass(frozen=True)
class Track:
    """One avatar's recording on LiveTalking."""

    key: str
    name: str
    url: str
    session: str
    recording: str


@dataclass(frozen=True)
class Line:
    key: str
    text: str
    reply_id: str


@dataclass
class Take:
    """A chat that is being recorded."""

    id: str
    started: datetime
    names: list[str]
    topic: str
    tracks: list[Track]
    photo: photos.Photo | None = None
    lines: list[Line] = field(default_factory=list)

    def note(self, key: str, text: str) -> str:
        """Note a line about to be spoken: the id LiveTalking is to name it by in its cues."""
        reply_id = f"{self.id[:8]}-{len(self.lines) + 1}"
        self.lines.append(Line(key, text, reply_id))
        return reply_id


def _client(hass: HomeAssistant, show: stage.Show, url: str) -> LiveTalkingClient:
    return show.client(hass, stage.Actor("", "", url, ""))


async def async_begin(
    hass: HomeAssistant, show: stage.Show, topic: str, started: datetime
) -> Take | None:
    """Start recording both avatars of a chat on the stage, when recording is switched on.

    None when it is not recorded; the reason is logged. Never raises, except when cancelled.
    """
    if not stage.settings(hass).record:
        return None
    actors = [actor for actor in show.actors.values() if actor.session]
    if len(actors) != 2:
        return None
    tracks: list[Track] = []
    try:
        for url in {actor.url for actor in actors}:
            if not await _client(hass, show, url).async_records():
                _LOGGER.warning(
                    "Chat recording: the LiveTalking at %s keeps no recordings that can be "
                    "fetched, so this chat is not recorded; it needs a newer LiveTalking",
                    url,
                )
                return None
        for actor in actors:
            recording = await show.client(hass, actor).async_record_start(actor.session)
            tracks.append(Track(actor.key, actor.name, actor.url, actor.session, recording))
    except _FAILURES as err:
        _LOGGER.warning(
            "Chat recording: could not start (%s: %s), so this chat is not recorded",
            type(err).__name__, err,
        )
        await _async_stop(hass, show, tracks)
        await _async_discard(hass, show, tracks)
        return None
    _LOGGER.info("Chat recording: recording %s", " and ".join(a.name for a in actors))
    take = Take(
        id=recordings.new_id(),
        started=started,
        names=[actor.name for actor in actors],
        topic=topic,
        tracks=tracks,
        photo=show.photo,
    )
    # Listed from now on, as being made, so the page knows to wait for it.
    library = await recordings.async_get_library(hass)
    await library.async_add(
        recordings.Recording(
            id=take.id, title=_title(take), started=started.isoformat(), names=take.names[:]
        )
    )
    return take


def _title(take: Take) -> str:
    topic = " ".join(take.topic.split())
    return " and ".join(take.names) + (f": {topic[:MAX_TOPIC_IN_TITLE]}" if topic else "")


async def _async_stop(hass: HomeAssistant, show: stage.Show, tracks: Sequence[Track]) -> None:
    for track in tracks:
        try:
            await _client(hass, show, track.url).async_record_end(track.session)
        except _FAILURES as err:
            # LiveTalking finishes a recording itself when its session closes.
            _LOGGER.debug("Chat recording: could not stop %s: %s", track.name, err)


async def _async_discard(
    hass: HomeAssistant, show: stage.Show, tracks: Sequence[Track]
) -> None:
    for track in tracks:
        try:
            await _client(hass, show, track.url).async_recording_delete(track.recording)
        except _FAILURES as err:
            _LOGGER.debug("Chat recording: could not delete %s's file: %s", track.name, err)


async def async_end(hass: HomeAssistant, show: stage.Show, take: Take) -> None:
    """Stop the recordings, while the chat's sessions are still open. Never raises."""
    await _async_stop(hass, show, take.tracks)


async def async_keep(hass: HomeAssistant, show: stage.Show, take: Take) -> None:
    """Fetch the stopped recordings, put them together and add the video to the library.

    Takes minutes, so it runs after the chat in a task of its own. Never raises, except
    when cancelled.
    """
    library = await recordings.async_get_library(hass)
    entry = library.get(take.id)
    if entry is None or not take.lines:
        # Stopped before anything was said.
        take.photo = None
        await _async_discard(hass, show, take.tracks)
        await library.async_drop(take.id)
        return
    title = entry.title
    work = library.work_folder(take.id)
    try:
        name = recordings.file_name(take.started, take.names, take.id)
        entry.seconds, entry.size = await _async_make(
            hass, show, take, work, library.folder / name
        )
        entry.file, entry.state = name, "ready"
        _LOGGER.info("Chat recording: kept \"%s\" (%.0f s)", title, entry.seconds)
    except (RecordFailed, OSError, *_FAILURES) as err:
        entry.state = "failed"
        _LOGGER.warning(
            "Chat recording: \"%s\" could not be made (%s: %s); what was fetched is in %s",
            title, type(err).__name__, err, work,
        )
    except BaseException:
        entry.state = "failed"
        raise
    finally:
        take.photo = None
        await library.async_changed()


async def _async_make(
    hass: HomeAssistant, show: stage.Show, take: Take, work: Path, target: Path
) -> tuple[float, int]:
    """Make the video at `target`: how long it is and its size. Raises on any failure."""
    infos = [await _async_ready(_client(hass, show, t.url), t) for t in take.tracks]
    await hass.async_add_executor_job(lambda: work.mkdir(parents=True, exist_ok=True))
    files = [work / f"{index}.mp4" for index in range(len(take.tracks))]
    for track, file in zip(take.tracks, files, strict=True):
        await _async_fetch(hass, _client(hass, show, track.url), track, file)
    # Both are here now: LiveTalking need not keep its copies.
    await _async_discard(hass, show, take.tracks)

    made = plan(infos, take.lines, [track.key for track in take.tracks])
    if made is None:
        raise RecordFailed("the two recordings share no time")
    names = {track.key: track.name for track in take.tracks}
    text, photo = srt(made, names), take.photo

    def write() -> Pictures:
        (work / SUBTITLES).write_text(text, encoding="utf-8")
        pictures = draw(work, [track.name for track in take.tracks], photo)
        (work / MOVES).write_text(moves(made, pictures), encoding="utf-8")
        return pictures

    pictures = await hass.async_add_executor_job(write)
    await _async_ffmpeg(hass, ffmpeg_args(made, pictures, target), made, work)

    def finish() -> int:
        size = target.stat().st_size
        shutil.rmtree(work, ignore_errors=True)
        return size

    return made.seconds, await hass.async_add_executor_job(finish)


async def _async_ready(client: LiveTalkingClient, track: Track) -> TrackInfo:
    """Wait until LiveTalking has finished the recording's file: what it says of it."""
    waited = 0.0
    while True:
        payload = await client.async_recording(track.recording)
        state = payload.get("state")
        if state == "ready":
            info = track_info(payload)
            if info is None:
                raise RecordFailed(f"LiveTalking's account of {track.name}'s recording is unusable")
            return info
        if state == "failed":
            raise RecordFailed(f"LiveTalking could not finish {track.name}'s recording")
        if waited >= READY_WAIT:
            raise RecordFailed(f"{track.name}'s recording was not ready after {READY_WAIT:.0f} s")
        await asyncio.sleep(READY_POLL)
        waited += READY_POLL


async def _async_fetch(
    hass: HomeAssistant, client: LiveTalkingClient, track: Track, file: Path
) -> None:
    out = await hass.async_add_executor_job(file.open, "wb")
    try:

        async def write(chunk: bytes) -> None:
            await hass.async_add_executor_job(out.write, chunk)

        await client.async_recording_file(track.recording, write, MAX_FILE_BYTES)
    finally:
        await hass.async_add_executor_job(out.close)


async def _async_ffmpeg(
    hass: HomeAssistant, arguments: list[str], made: Plan, work: Path
) -> None:
    """Run ffmpeg in the work folder, where its inputs are named without a path."""
    from homeassistant.components.ffmpeg import (  # noqa: PLC0415 - only when recording
        get_ffmpeg_manager,
    )

    try:
        binary = get_ffmpeg_manager(hass).binary
    except ValueError as err:
        raise RecordFailed("Home Assistant's ffmpeg integration is not set up") from err
    process = await asyncio.create_subprocess_exec(
        binary,
        *arguments,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        cwd=work,
    )
    try:
        async with asyncio.timeout(max(COMPOSE_TIMEOUT, made.seconds * COMPOSE_FACTOR)):
            _, errors = await process.communicate()
    except BaseException:
        if process.returncode is None:
            process.kill()
        raise
    if process.returncode != 0:
        said = errors.decode("utf-8", "replace").strip()[-_ERROR_TAIL:]
        raise RecordFailed(f"ffmpeg ended with code {process.returncode}: {said}")


# What LiveTalking says of a recording


@dataclass(frozen=True)
class Cue:
    """When one line started and ended, in seconds of its recording."""

    reply_id: str
    start: float
    end: float


@dataclass(frozen=True)
class TrackInfo:
    # When the recording's first frame was written, in seconds of LiveTalking's clock.
    started: float
    seconds: float
    cues: tuple[Cue, ...]
    # The picture's size.
    width: int = chat_compose.WIDTH
    height: int = chat_compose.HEIGHT


def _number(value: Any) -> float | None:  # Any: parsed JSON from another server
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


def track_info(payload: Any) -> TrackInfo | None:  # Any: parsed JSON from another server
    """A finished recording as LiveTalking describes it, or None when that is unusable."""
    if not isinstance(payload, dict):
        return None
    started, seconds = _number(payload.get("started")), _number(payload.get("seconds"))
    if started is None or seconds is None or started <= 0 or seconds <= 0:
        return None
    cues = []
    raw = payload.get("cues")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        reply_id = item.get("reply_id")
        start, end = _number(item.get("start")), _number(item.get("end"))
        if isinstance(reply_id, str) and start is not None and end is not None and end > start:
            cues.append(Cue(reply_id, start, end))
    width, height = payload.get("width"), payload.get("height")
    if not _is_side(width) or not _is_side(height):
        return None
    return TrackInfo(started, seconds, tuple(cues), width, height)


def _is_side(value: Any) -> TypeGuard[int]:  # Any: parsed JSON from another server
    """Whether this can be a picture's width or height."""
    return isinstance(value, int) and not isinstance(value, bool) and 16 <= value <= 8192


# The video's plan


@dataclass(frozen=True)
class Spoken:
    """A line in the video: who (0 or 1), what, and from when to when."""

    track: int
    key: str
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class Plan:
    # How far into each recording the video starts.
    offsets: tuple[float, float]
    seconds: float
    spoken: tuple[Spoken, ...]
    # The two recordings' picture sizes.
    sizes: tuple[tuple[int, int], tuple[int, int]] = (
        (chat_compose.WIDTH, chat_compose.HEIGHT),
        (chat_compose.WIDTH, chat_compose.HEIGHT),
    )

    def speakers(self) -> list[tuple[int, float]]:
        """Who speaks from when, in the order of the lines."""
        return [(line.track, line.start) for line in self.spoken]


def plan(infos: Sequence[TrackInfo], lines: Sequence[Line], keys: Sequence[str]) -> Plan | None:
    """Lay the two recordings on one time line, which starts where the later one starts
    and ends where the first one ends. None when they share no time.

    A line LiveTalking gave no cue for is left out: the picture then stays as it was.
    """
    if len(infos) != 2 or len(keys) != 2:
        return None
    start = max(info.started for info in infos)
    offsets = (start - infos[0].started, start - infos[1].started)
    seconds = min(info.seconds - offset for info, offset in zip(infos, offsets, strict=True))
    if seconds <= 0:
        return None
    spoken = []
    for line in lines:
        if line.key not in keys:
            continue
        track = keys.index(line.key)
        cue = next((c for c in infos[track].cues if c.reply_id == line.reply_id), None)
        if cue is None:
            continue
        begins = max(cue.start - offsets[track], 0.0)
        ends = min(cue.end - offsets[track], seconds)
        if ends > begins:
            spoken.append(Spoken(track, line.key, line.text, begins, ends))
    spoken.sort(key=lambda item: item.start)
    sizes = ((infos[0].width, infos[0].height), (infos[1].width, infos[1].height))
    return Plan(offsets, seconds, tuple(spoken), sizes)


def _stamp(seconds: float) -> str:
    whole = round(seconds * 1000)
    hours, rest = divmod(whole, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d},{rest % 1000:03d}"


def srt(made: Plan, names: dict[str, str]) -> str:
    """The lines as subtitles, each with who says it."""
    blocks = []
    for number, line in enumerate(made.spoken, 1):
        text = " ".join(line.text.split())
        blocks.append(
            f"{number}\n{_stamp(line.start)} --> {_stamp(line.end)}\n"
            f"{names.get(line.key, '')}: {text}\n"
        )
    return "\n".join(blocks)


@dataclass(frozen=True)
class Pictures:
    """The pictures put on the video besides the recordings, as file names in the work
    folder: the photo with its size, the inset's outline, and each avatar's name small
    and large."""

    photo: tuple[str, tuple[int, int]] | None = None
    outline: str | None = None
    names: tuple[str, ...] = ()


def ffmpeg_args(made: Plan, pictures: Pictures, target: Path) -> list[str]:
    """ffmpeg's arguments to put the video together, run in the work folder. Only the
    files named there are read."""
    length = f"{made.seconds:.3f}"
    arguments = ["-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    for index, offset in enumerate(made.offsets):
        arguments += [
            "-protocol_whitelist", "file", "-f", "mov", "-ss", f"{offset:.3f}",
            "-i", f"{index}.mp4",
        ]
    stills = [pictures.photo[0]] if pictures.photo else []
    stills += [pictures.outline] if pictures.outline else []
    stills += list(pictures.names)
    for still in stills:
        arguments += [
            "-protocol_whitelist", "file", "-f", "image2", "-loop", "1",
            "-framerate", str(chat_compose.FPS), "-t", length, "-i", still,
        ]
    arguments += ["-protocol_whitelist", "file", "-f", "srt", "-i", SUBTITLES]
    composition = chat_compose.compose(
        made.sizes,
        made.speakers(),
        made.seconds,
        pictures.photo[1] if pictures.photo else None,
        outline=pictures.outline is not None,
        names=bool(pictures.names),
    )
    arguments += ["-filter_complex", composition.graph, "-map", "[v]", "-map", "[a]"]
    if made.spoken:
        arguments += ["-map", f"{2 + len(stills)}:s", "-c:s", "mov_text"]
    return [
        *arguments,
        "-t", length,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-threads", THREADS,
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        "-f", "mp4", str(target),
    ]


def moves(made: Plan, pictures: Pictures) -> str:
    """The commands ffmpeg reads from MOVES while it makes the video."""
    return chat_compose.compose(
        made.sizes,
        made.speakers(),
        made.seconds,
        pictures.photo[1] if pictures.photo else None,
        outline=pictures.outline is not None,
        names=bool(pictures.names),
    ).script


def draw(
    work: Path, names: Sequence[str], photo: photos.Photo | None
) -> Pictures:
    """Write the pictures a video needs into the work folder. Run in the executor."""
    found_photo = None
    if photo is not None and photo.mime_type in _PHOTO_EXTENSIONS:
        size = _picture_size(photo.data)
        if size is not None:
            name = f"photo.{_PHOTO_EXTENSIONS[photo.mime_type]}"
            (work / name).write_bytes(photo.data)
            found_photo = (name, size)
    outline = chat_compose.outline_png()
    if outline is not None:
        (work / chat_compose.OUTLINE).write_bytes(outline)
    labels: list[str] = []
    for index, name in enumerate(names):
        fonts = (("small", chat_compose.SMALL_NAME[0]), ("large", chat_compose.LARGE_NAME[0]))
        for kind, font in fonts:
            drawn = chat_compose.name_png(name, font)
            if drawn is None:
                continue
            (work / f"name{index}-{kind}.png").write_bytes(drawn)
            labels.append(f"name{index}-{kind}.png")
    return Pictures(
        photo=found_photo,
        outline=chat_compose.OUTLINE if outline is not None else None,
        # All four or none: the video's layout counts on each avatar's two names.
        names=tuple(labels) if len(labels) == 2 * len(names) else (),
    )


def _picture_size(data: bytes) -> tuple[int, int] | None:
    """A photo's width and height, or None when Pillow is missing or cannot read it."""
    try:
        from PIL import Image, UnidentifiedImageError  # noqa: PLC0415
    except ImportError:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    return (width, height) if _is_side(width) and _is_side(height) else None
