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
import logging
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final

import aiohttp
from homeassistant.core import HomeAssistant

from . import photo as photos
from . import recordings, stage
from .avatar import LiveTalkingClient, LiveTalkingError

_LOGGER = logging.getLogger(__name__)

# The picture, and where the insets are on it: as the stage card lays them out (stage.js).
WIDTH: Final = 1280
HEIGHT: Final = 720
INSET_WIDTH: Final = 320  # 25 %
INSET_HEIGHT: Final = 216  # 30 %
INSET_LEFT: Final = 922  # 72 %
INSET_TOP: Final = 475  # 66 %
PHOTO_TOP: Final = 238  # 33 %
FPS: Final = 25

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
    photo_file = None
    if take.photo is not None and take.photo.mime_type in _PHOTO_EXTENSIONS:
        photo_file = work / f"photo.{_PHOTO_EXTENSIONS[take.photo.mime_type]}"
    subtitles = work / "lines.srt"
    text, photo_data = srt(made, names), take.photo.data if take.photo else b""

    def write() -> None:
        subtitles.write_text(text, encoding="utf-8")
        if photo_file is not None:
            photo_file.write_bytes(photo_data)

    await hass.async_add_executor_job(write)
    await _async_ffmpeg(hass, ffmpeg_args(made, files, photo_file, subtitles, target), made)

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


async def _async_ffmpeg(hass: HomeAssistant, arguments: list[str], made: Plan) -> None:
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
    return TrackInfo(started, seconds, tuple(cues))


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

    @property
    def first_line(self) -> float:
        return self.spoken[0].start if self.spoken else self.seconds

    def second_across(self) -> list[tuple[float, float]]:
        """When the second avatar is across the picture: from each of its lines until the
        first one's next line, and from the start when the first line is its own."""
        spans: list[tuple[float, float]] = []
        for index, line in enumerate(self.spoken):
            if line.track != 1:
                continue
            start = 0.0 if index == 0 else line.start
            later = self.spoken[index + 1 :]
            end = later[0].start if later else self.seconds
            if spans and spans[-1][1] >= start:
                spans[-1] = (spans[-1][0], end)
            elif end > start:
                spans.append((start, end))
        return spans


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
    return Plan(offsets, seconds, tuple(spoken))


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


def _when(spans: Sequence[tuple[float, float]]) -> str:
    """An ffmpeg expression that is true within the spans."""
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans) or "0"


def filter_graph(made: Plan, with_photo: bool) -> str:
    """The ffmpeg filter graph: inputs 0 and 1 are the avatars, 2 the photo if there is one."""
    across = (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )
    inset = (
        f"scale={INSET_WIDTH}:{INSET_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={INSET_WIDTH}:{INSET_HEIGHT},setsar=1,drawbox=color=white@0.4:thickness=2"
    )
    second = _when(made.second_across())
    at = f"x={INSET_LEFT}:y={INSET_TOP}"
    parts = [
        f"[0:v]fps={FPS},split=2[a0][a1]",
        f"[1:v]fps={FPS},split=2[b0][b1]",
        f"[a0]{across}[am]",
        f"[b0]{across}[bm]",
        f"[a1]{inset}[ai]",
        f"[b1]{inset}[bi]",
        f"[am][bm]overlay=enable='{second}'[m0]",
        f"[m0][ai]overlay={at}:enable='{second}'[m1]",
        f"[m1][bi]overlay={at}:enable='not({second})'[{'m2' if with_photo else 'v'}]",
        "[0:a][1:a]amix=inputs=2:duration=longest:normalize=0,aresample=48000[a]",
    ]
    if with_photo:
        first = f"{made.first_line:.3f}"
        parts += [
            f"[2:v]fps={FPS},split=2[p0][p1]",
            f"[p0]{across}[pm]",
            f"[p1]{inset}[pi]",
            f"[m2][pi]overlay=x={INSET_LEFT}:y={PHOTO_TOP}:enable='gte(t,{first})'[m3]",
            f"[m3][pm]overlay=enable='lt(t,{first})'[v]",
        ]
    return ";".join(parts)


def ffmpeg_args(
    made: Plan, files: Sequence[Path], photo_file: Path | None, subtitles: Path, target: Path
) -> list[str]:
    """ffmpeg's arguments to put the video together. Only the named files are read."""
    length = f"{made.seconds:.3f}"
    arguments = ["-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    for file, offset in zip(files, made.offsets, strict=True):
        arguments += [
            "-protocol_whitelist", "file", "-f", "mov", "-ss", f"{offset:.3f}", "-i", str(file)
        ]
    if photo_file is not None:
        arguments += [
            "-protocol_whitelist", "file", "-f", "image2", "-loop", "1",
            "-framerate", str(FPS), "-t", length, "-i", str(photo_file),
        ]
    arguments += ["-protocol_whitelist", "file", "-f", "srt", "-i", str(subtitles)]
    lines_input = 3 if photo_file is not None else 2
    arguments += [
        "-filter_complex", filter_graph(made, photo_file is not None),
        "-map", "[v]", "-map", "[a]",
    ]
    if made.spoken:
        arguments += ["-map", f"{lines_input}:s", "-c:s", "mov_text"]
    return [
        *arguments,
        "-t", length,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-threads", THREADS,
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        "-f", "mp4", str(target),
    ]
