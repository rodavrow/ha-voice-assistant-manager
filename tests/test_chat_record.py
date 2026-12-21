# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A chat show on the stage is recorded by LiveTalking and kept as one video file."""

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest

from custom_components.voice_assistant_manager import chat_record, panel, recordings, stage
from custom_components.voice_assistant_manager import photo as photos
from custom_components.voice_assistant_manager.chat_record import (
    Cue,
    Line,
    Plan,
    Spoken,
    TrackInfo,
    Pictures,
    ffmpeg_args,
    plan,
    srt,
    track_info,
)

from .test_avatar_tts import engines, sent  # noqa: F401 - fixtures
from .test_chat_show import ADA_LINE, JEEVES_LINE, chat_audio, show  # noqa: F401 - fixtures
from .test_stage import FakeLiveTalking, cast, chat_on_tv  # noqa: F401 - fixtures


class RecordingLive(FakeLiveTalking):
    """A LiveTalking that records its sessions and keeps the files to be fetched."""

    def __init__(self) -> None:
        super().__init__()
        self.records = True
        self.calls: list[str] = []
        self.reply_ids: dict[str, list[str]] = {}
        self.fail_start_at: int | None = None
        self.state = "ready"
        self.deleted: list[str] = []

    async def async_say(
        self, session_id, extension, audio, emotion=None, reply_id=None, cues=False
    ):
        await super().async_say(session_id, extension, audio, emotion)
        self.reply_ids.setdefault(session_id, []).append(reply_id)

    async def async_records(self) -> bool:
        return self.records

    async def async_record_start(self, session_id: str) -> str:
        started = sum(call.startswith("start") for call in self.calls)
        if self.fail_start_at == started + 1:
            raise aiohttp.ClientError("LiveTalking went away")
        self.calls.append(f"start {session_id}")
        return f"rec-{session_id}"

    async def async_record_end(self, session_id: str) -> None:
        self.calls.append(f"end {session_id}")

    async def async_recording(self, recording: str) -> dict[str, Any]:
        session = recording.removeprefix("rec-")
        cues = [
            {"reply_id": reply_id, "start": 2.0 + 4 * index, "end": 5.0 + 4 * index}
            for index, reply_id in enumerate(self.reply_ids.get(session, []))
        ]
        return {
            "state": self.state, "started": 1000.0, "seconds": 30.0, "cues": cues,
            "width": 1280, "height": 720,
        }

    async def async_recording_file(self, recording: str, write, limit: int) -> None:
        await write(b"video of ")
        await write(recording.encode())

    async def async_recording_delete(self, recording: str) -> None:
        self.deleted.append(recording)


@pytest.fixture
async def recorded(hass, show, cast, tmp_path):
    """A chat on the TV is recorded: LiveTalking records, and ffmpeg makes the file."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    await panel.async_set_chat_stage(hass, stage.StageSettings(record=True))
    live = RecordingLive()
    made: list[list[str]] = []
    inputs: dict[str, bytes] = {}

    async def ffmpeg(hass, arguments: list[str], made_plan: Plan, work: Path) -> None:
        made.append(arguments)
        for name in ("0.mp4", "1.mp4"):
            assert name in arguments
            inputs[name] = (work / name).read_bytes()
        inputs["moves"] = (work / chat_record.MOVES).read_bytes()
        Path(arguments[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(arguments[-1]).write_bytes(b"the video")

    with (
        patch.object(stage, "LiveTalkingClient", live.client),
        patch.object(chat_record, "_async_ffmpeg", ffmpeg),
        patch.object(chat_record, "READY_POLL", 0),
    ):
        yield SimpleNamespace(
            live=live, made=made, inputs=inputs, folder=tmp_path / recordings.FOLDER, cast=cast
        )


async def kept(hass) -> list[recordings.Recording]:
    return (await recordings.async_get_library(hass)).listing()


# The chat is recorded


async def test_a_recorded_chat_is_kept_as_a_video_in_the_media_folder(hass, show, recorded):
    await chat_on_tv(hass, show)

    [recording] = await kept(hass)
    assert recording.state == "ready"
    assert recording.title == "Jeeves and Ada"
    assert recording.names == ["Jeeves", "Ada"]
    assert recording.seconds == 30.0
    assert (recorded.folder / recording.file).read_bytes() == b"the video"
    assert recording.size == len(b"the video")
    assert show.manager.state()["ended"] == "chat_done"


async def test_both_avatars_are_recorded_from_before_the_first_line_to_after_the_last(
    hass, show, recorded
):
    await chat_on_tv(hass, show)

    assert sorted(recorded.live.calls[:2]) == ["start session-ada", "start session-jeeves"]
    assert sorted(recorded.live.calls[2:]) == ["end session-ada", "end session-jeeves"]
    assert len(recorded.live.said) == 2


async def test_the_recordings_are_stopped_while_the_sessions_are_still_open(
    hass, show, recorded
):
    order: list[str] = []
    stage.get_stage(hass).listen(lambda m: order.append(m["event"]))
    end = recorded.live.async_record_end

    async def ended(session_id: str) -> None:
        order.append("record end")
        await end(session_id)

    with patch.object(recorded.live, "async_record_end", ended):
        await chat_on_tv(hass, show)

    assert order.index("record end") < order.index("end")


async def test_each_line_is_named_to_livetalking_and_found_again_by_its_cue(
    hass, show, recorded
):
    await chat_on_tv(hass, show)

    [first], [second] = (
        recorded.live.reply_ids["session-jeeves"], recorded.live.reply_ids["session-ada"]
    )
    assert first and second and first != second
    subtitles = "-c:s" in recorded.made[0]
    assert subtitles


async def test_both_files_are_fetched_and_then_deleted_on_livetalking(hass, show, recorded):
    await chat_on_tv(hass, show)

    assert sorted([recorded.inputs["0.mp4"], recorded.inputs["1.mp4"]]) == [
        b"video of rec-session-ada", b"video of rec-session-jeeves"
    ]
    assert sorted(recorded.live.deleted) == ["rec-session-ada", "rec-session-jeeves"]
    # What it was made from is not kept.
    assert not (recorded.folder / recordings.WORK / (await kept(hass))[0].id).exists()


async def test_the_title_names_the_topic(hass, show, recorded):
    from .test_chat_show import run_chat  # noqa: PLC0415
    from .test_stage import TV, TWO_LINES  # noqa: PLC0415

    await run_chat(hass, show, speaker=TV, limits=TWO_LINES, topic="  the weather\n in May ")

    assert (await kept(hass))[0].title == "Jeeves and Ada: the weather in May"


# Not recorded, and the chat goes on


async def test_a_chat_is_not_recorded_unless_recording_is_switched_on(hass, show, recorded):
    await panel.async_set_chat_stage(hass, stage.StageSettings(record=False))

    await chat_on_tv(hass, show)

    assert recorded.live.calls == []
    assert await kept(hass) == []
    assert recorded.live.reply_ids == {"session-jeeves": [None], "session-ada": [None]}


async def test_a_livetalking_that_keeps_no_recordings_is_never_asked_to_record(
    hass, show, recorded, caplog
):
    recorded.live.records = False

    with caplog.at_level(logging.WARNING):
        await chat_on_tv(hass, show)

    assert recorded.live.calls == []
    assert await kept(hass) == []
    assert any("newer LiveTalking" in r.getMessage() for r in caplog.records)
    assert show.manager.state()["ended"] == "chat_done"
    assert len(recorded.live.said) == 2


async def test_a_recording_that_starts_for_one_avatar_only_is_stopped_and_dropped(
    hass, show, recorded
):
    recorded.live.fail_start_at = 2

    await chat_on_tv(hass, show)

    [started, ended] = recorded.live.calls
    assert started.replace("start", "end") == ended
    assert recorded.live.deleted == [started.replace("start ", "rec-")]
    assert await kept(hass) == []
    assert show.manager.state()["ended"] == "chat_done"
    assert len(recorded.live.said) == 2


async def test_the_chat_goes_on_whatever_goes_wrong_when_the_recording_starts(
    hass, show, recorded
):
    with patch.object(chat_record, "async_begin", AsyncMock(side_effect=RuntimeError("bug"))):
        await chat_on_tv(hass, show)

    assert show.manager.state()["ended"] == "chat_done"
    assert len(recorded.live.said) == 2
    assert await kept(hass) == []


async def test_a_recording_livetalking_could_not_finish_is_listed_as_failed(
    hass, show, recorded, caplog
):
    recorded.live.state = "failed"

    with caplog.at_level(logging.WARNING):
        await chat_on_tv(hass, show)

    [recording] = await kept(hass)
    assert recording.state == "failed"
    assert recording.file == ""
    assert recorded.made == []
    assert show.manager.state()["ended"] == "chat_done"


async def test_a_recording_that_is_never_ready_is_given_up(hass, show, recorded):
    recorded.live.state = "finishing"

    with patch.object(chat_record, "READY_WAIT", 0):
        await chat_on_tv(hass, show)

    assert (await kept(hass))[0].state == "failed"


async def test_when_ffmpeg_fails_the_fetched_files_are_left_to_be_found(
    hass, show, recorded
):
    failing = AsyncMock(side_effect=chat_record.RecordFailed("ffmpeg ended with code 1"))

    with patch.object(chat_record, "_async_ffmpeg", failing):
        await chat_on_tv(hass, show)

    [recording] = await kept(hass)
    assert recording.state == "failed"
    work = recorded.folder / recordings.WORK / recording.id
    assert {"0.mp4", "1.mp4", "lines.srt", "moves.txt"} <= {p.name for p in work.iterdir()}


async def test_a_chat_in_which_nothing_was_said_is_not_kept(hass, recorded):
    show = stage.Show("token", "media_player.tv", {}, False)
    take = chat_record.Take(
        "ab" * 16, __import__("datetime").datetime(2026, 12, 9), ["Jeeves", "Ada"], "",
        [chat_record.Track("a", "Jeeves", "http://live.local:8010", "s1", "rec-1")],
    )

    library = await recordings.async_get_library(hass)
    await library.async_add(recordings.Recording(take.id, "Jeeves and Ada", "2026-12-09"))

    await chat_record.async_keep(hass, show, take)

    assert recorded.live.deleted == ["rec-1"]
    assert await kept(hass) == []


async def test_a_chat_is_listed_as_being_made_while_it_is_recorded(hass, show, recorded):
    seen: list[list[str]] = []
    say = recorded.live.async_say

    async def said(*args, **kwargs):
        seen.append([item.state for item in await kept(hass)])
        await say(*args, **kwargs)

    with patch.object(recorded.live, "async_say", said):
        await chat_on_tv(hass, show)

    assert seen == [["working"], ["working"]]
    assert [item.state for item in await kept(hass)] == ["ready"]


async def test_ffmpeg_ending_with_an_error_fails_the_recording_with_what_it_said(hass):
    process = SimpleNamespace(
        returncode=1, communicate=AsyncMock(return_value=(b"", b"x" * 2000 + b"bad filter"))
    )
    manager = SimpleNamespace(binary="ffmpeg")

    with (
        patch("homeassistant.components.ffmpeg.get_ffmpeg_manager", return_value=manager),
        patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as run,
        pytest.raises(chat_record.RecordFailed, match="code 1.*bad filter") as failed,
    ):
        await chat_record._async_ffmpeg(
            hass, ["-y", "out.mp4"], Plan((0, 0), 10, ()), Path("/work")
        )

    assert run.await_args.args == ("ffmpeg", "-y", "out.mp4")
    # Run in the work folder, where its inputs are named without a path.
    assert run.await_args.kwargs["cwd"] == Path("/work")
    assert len(str(failed.value)) < 700


async def test_without_home_assistants_ffmpeg_the_recording_fails_with_a_reason(hass):
    with pytest.raises(chat_record.RecordFailed, match="ffmpeg integration"):
        await chat_record._async_ffmpeg(hass, [], Plan((0, 0), 10, ()), Path("/work"))


# What LiveTalking says of a recording


def test_a_finished_recording_is_read_with_its_cues():
    info = track_info(
        {
            "state": "ready", "started": 1700000000.5, "seconds": 61,
            "width": 720, "height": 1280,
            "cues": [
                {"reply_id": "a-1", "start": 2, "end": 5.5},
                {"reply_id": "a-2", "start": 9, "end": 9},  # No length: left out.
                {"reply_id": 7, "start": 1, "end": 2},
                "nonsense",
            ],
        }
    )

    assert info == TrackInfo(1700000000.5, 61.0, (Cue("a-1", 2.0, 5.5),), 720, 1280)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {"started": 1000.0},
        {"started": "1000", "seconds": 10},
        {"started": 1000.0, "seconds": 0},
        {"started": 0, "seconds": 10},
        {"started": True, "seconds": 10},
        {"started": float("nan"), "seconds": 10},
        {"started": 1000.0, "seconds": float("inf")},
        {"started": 1000.0, "seconds": 10.0},
        {"started": 1000.0, "seconds": 10.0, "width": 1280},
        {"started": 1000.0, "seconds": 10.0, "width": 0, "height": 720},
        {"started": 1000.0, "seconds": 10.0, "width": 1280.5, "height": 720},
        {"started": 1000.0, "seconds": 10.0, "width": True, "height": 720},
        {"started": 1000.0, "seconds": 10.0, "width": 99999, "height": 720},
    ],
)
def test_an_unusable_account_of_a_recording_is_refused(payload):
    assert track_info(payload) is None


def test_a_recording_without_cues_is_still_usable():
    said = {"started": 1000.0, "seconds": 10.0, "width": 640, "height": 360}

    assert track_info(said) == TrackInfo(1000.0, 10.0, (), 640, 360)


# The plan

KEYS = ["jeeves", "ada"]
JEEVES = TrackInfo(1000.0, 21.0, (Cue("r-1", 3.0, 6.0), Cue("r-3", 11.0, 14.0)))
ADA = TrackInfo(1000.5, 20.0, (Cue("r-2", 6.5, 10.0), Cue("r-4", 14.5, 18.0)))
LINES = [
    Line("jeeves", "Good evening.", "r-1"),
    Line("ada", "And to\nyou.", "r-2"),
    Line("jeeves", "Third.", "r-3"),
    Line("ada", "Last.", "r-4"),
]


def test_the_video_starts_where_the_later_recording_starts():
    made = plan([JEEVES, ADA], LINES, KEYS)

    assert made is not None
    assert made.offsets == (0.5, 0.0)
    assert made.seconds == 20.0
    assert [(s.track, s.start, s.end) for s in made.spoken] == [
        (0, 2.5, 5.5), (1, 6.5, 10.0), (0, 10.5, 13.5), (1, 14.5, 18.0)
    ]


def test_the_plan_knows_each_recordings_picture_size_and_who_speaks_when():
    tall = TrackInfo(1000.0, 21.0, JEEVES.cues, 720, 1280)

    made = plan([tall, ADA], LINES, KEYS)

    assert made is not None
    assert made.sizes == ((720, 1280), (1280, 720))
    assert made.speakers() == [(0, 2.5), (1, 6.5), (0, 10.5), (1, 14.5)]


def test_a_line_without_a_cue_is_left_out():
    made = plan([JEEVES, ADA], [*LINES, Line("ada", "Unheard.", "r-9")], KEYS)

    assert made is not None
    assert len(made.spoken) == 4


def test_a_line_is_cut_to_the_video():
    late = TrackInfo(1004.0, 20.0, ())

    made = plan([JEEVES, late], LINES[:1], KEYS)

    # The recordings share 17 s from 4 s into the first; its line had 2 s left to run.
    assert made is not None
    assert made.seconds == 17.0
    assert [(s.start, s.end) for s in made.spoken] == [(0.0, 2.0)]


def test_a_line_that_ended_before_the_video_starts_is_left_out():
    late = TrackInfo(1008.0, 20.0, ())

    made = plan([JEEVES, late], LINES[:1], KEYS)

    assert made is not None
    assert made.spoken == ()


@pytest.mark.parametrize(
    ("infos", "keys"),
    [
        ([JEEVES, TrackInfo(1021.0, 20.0, ())], KEYS),
        ([JEEVES], KEYS),
        ([JEEVES, ADA], ["jeeves"]),
    ],
)
def test_recordings_that_share_no_time_make_no_video(infos, keys):
    assert plan(infos, LINES, keys) is None


def test_the_subtitles_say_who_speaks_each_line_on_one_row():
    made = plan([JEEVES, ADA], LINES[:2], KEYS)
    assert made is not None

    assert srt(made, {"jeeves": "Jeeves", "ada": "Ada"}) == (
        "1\n00:00:02,500 --> 00:00:05,500\nJeeves: Good evening.\n"
        "\n"
        "2\n00:00:06,500 --> 00:00:10,000\nAda: And to you.\n"
    )


def test_subtitle_times_go_past_the_hour():
    made = Plan((0.0, 0.0), 4000.0, (Spoken(0, "jeeves", "Late.", 3725.25, 3727.0),))

    assert "01:02:05,250 --> 01:02:07,000" in srt(made, {})


# The ffmpeg command

DRAWN = Pictures(
    outline="outline.png",
    names=("name0-small.png", "name0-large.png", "name1-small.png", "name1-large.png"),
)


def inputs_of(arguments: list[str]) -> list[str]:
    return [arguments[i + 1] for i, a in enumerate(arguments) if a == "-i"]


def test_ffmpeg_reads_only_the_files_it_is_given_and_writes_an_mp4():
    made = plan([JEEVES, ADA], LINES, KEYS)
    assert made is not None

    arguments = ffmpeg_args(made, DRAWN, Path("/media/out.mp4"))

    assert inputs_of(arguments) == ["0.mp4", "1.mp4", "outline.png", *DRAWN.names, "lines.srt"]
    # Every input may only be a file, of the kind it is said to be.
    assert arguments.count("-protocol_whitelist") == 8
    places = [i for i, a in enumerate(arguments) if a == "-i"]
    assert [arguments[i - 3] for i in places[:2]] == ["mov", "mov"]
    # Each recording is read from where the video starts in it.
    assert [arguments[i - 1] for i in places[:2]] == ["0.500", "0.000"]
    assert arguments[arguments.index("-map") :][:6] == [
        "-map", "[v]", "-map", "[a]", "-map", "7:s"
    ]
    assert arguments[-3:] == ["-f", "mp4", "/media/out.mp4"]
    assert arguments[arguments.index("-t", arguments.index("-filter_complex")) + 1] == "20.000"
    assert "-nostdin" in arguments


def test_a_still_picture_is_given_the_videos_length_or_the_video_would_never_end():
    made = plan([JEEVES, ADA], LINES, KEYS)
    assert made is not None

    arguments = ffmpeg_args(
        made, Pictures(photo=("photo.jpg", (800, 600))), Path("/media/out.mp4")
    )

    photo = arguments.index("photo.jpg")
    assert arguments[photo - 3 : photo] == ["-t", "20.000", "-i"]
    assert "3:s" in arguments
    assert "[2:v]" in arguments[arguments.index("-filter_complex") + 1]


def test_without_drawn_pictures_the_video_is_made_of_the_recordings_alone():
    made = plan([JEEVES, ADA], LINES, KEYS)
    assert made is not None

    arguments = ffmpeg_args(made, Pictures(), Path("/media/out.mp4"))

    assert inputs_of(arguments) == ["0.mp4", "1.mp4", "lines.srt"]
    assert "2:s" in arguments


def test_a_video_without_lines_has_no_subtitle_track():
    arguments = ffmpeg_args(Plan((0.0, 0.0), 10.0, ()), DRAWN, Path("/m/out.mp4"))

    assert "-c:s" not in arguments


def test_the_pictures_for_a_video_are_drawn_into_its_work_folder(tmp_path):
    import io  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    data = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 30, 30)).save(data, "JPEG")

    pictures = chat_record.draw(
        tmp_path, ["Jeeves", "Ada"], photos.Photo(data.getvalue(), "image/jpeg", 0.0)
    )

    assert pictures.photo == ("photo.jpg", (800, 600))
    assert pictures.outline == "outline.png"
    assert pictures.names == DRAWN.names
    for name in ("photo.jpg", "outline.png", *DRAWN.names):
        with Image.open(tmp_path / name) as image:
            assert image.width > 0
    with Image.open(tmp_path / "outline.png") as outline:
        assert outline.size == (320, 216)


@pytest.mark.parametrize(
    "photo",
    [photos.Photo(b"not a picture", "image/jpeg", 0.0), photos.Photo(b"GIF89a", "image/gif", 0.0)],
)
def test_a_photo_that_cannot_be_used_is_left_out_of_the_video(tmp_path, photo):
    pictures = chat_record.draw(tmp_path, ["Jeeves", "Ada"], photo)

    assert pictures.photo is None
    assert not list(tmp_path.glob("photo.*"))


def test_without_pillow_the_video_has_no_names_and_no_photo(tmp_path):
    import builtins  # noqa: PLC0415

    real = builtins.__import__

    def no_pillow(name, *args, **kwargs):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    with patch.object(builtins, "__import__", no_pillow):
        pictures = chat_record.draw(
            tmp_path, ["Jeeves", "Ada"], photos.Photo(b"\xff\xd8", "image/jpeg", 0.0)
        )

    assert pictures == Pictures()


async def test_the_photo_of_a_chat_is_handed_to_ffmpeg_and_not_kept_afterwards(
    hass, show, recorded
):
    from .test_chat_show import run_chat  # noqa: PLC0415
    from .test_stage import TV, TWO_LINES  # noqa: PLC0415

    import io  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    data = io.BytesIO()
    Image.new("RGB", (64, 48)).save(data, "PNG")
    png = data.getvalue()
    with patch.object(photos, "async_describe", AsyncMock(return_value="A cat.")), patch.object(
        photos, "photo_state", return_value=SimpleNamespace(ready=True)
    ), patch.object(stage, "PHOTO_INTRO", 0):
        await run_chat(
            hass, show, speaker=TV, limits=TWO_LINES, photo=photos.Photo(png, "image/png", 0.0)
        )

    [recording] = await kept(hass)
    assert recording.state == "ready"
    assert "photo.png" in recorded.made[0]
    # The photo leaves the middle of the picture by commands.
    assert b"crop@c2" in recorded.inputs["moves"]
    assert not (recorded.folder / recordings.WORK / recording.id).exists()


# The switch on the page

SAVE = "voice_assistant_manager/panel/chat/save_stage"


async def test_recording_is_off_until_someone_switches_it_on(hass, show):
    assert stage.settings(hass).record is False
    assert stage.StageSettings.from_dict({"record": "yes"}).record is False
    assert stage.StageSettings.from_dict({"record": True}).record is True


async def test_the_page_switches_recording_on_and_lists_the_recordings(
    hass, hass_ws_client, show
):
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {"type": SAVE, "enabled": True, "captions": False, "record": True}
    )
    saved = (await client.receive_json())["result"]
    await client.send_json_auto_id({"type": "voice_assistant_manager/panel/chat/state"})
    state = (await client.receive_json())["result"]

    assert saved["stage"]["record"] is True
    assert stage.settings(hass).record is True
    assert state["recordings"] == []


async def test_a_page_from_before_recording_leaves_the_switch_as_it_is(
    hass, hass_ws_client, show
):
    await panel.async_set_chat_stage(hass, stage.StageSettings(record=True))
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": SAVE, "enabled": True, "captions": True})
    await client.receive_json()

    assert stage.settings(hass) == stage.StageSettings(captions=True, record=True)
