# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recorded chat shows: the library, and the page's list, rename, delete and download."""

from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.voice_assistant_manager import avatar, recordings
from custom_components.voice_assistant_manager.recordings import Recording

from .router_helpers import add_router

PREFIX = "voice_assistant_manager/recordings"
FIRST = "a" * 32
SECOND = "b" * 32
STARTED = datetime(2026, 12, 9, 21, 15, tzinfo=UTC)


@pytest.fixture
async def library(hass, tmp_path):
    hass.config.media_dirs = {"local": str(tmp_path)}
    await add_router(hass)
    return await recordings.async_get_library(hass)


async def add(library, recording_id=FIRST, state="ready", started=STARTED, **more) -> Recording:
    name = f"{recording_id[:6]}.mp4" if state == "ready" else ""
    recording = Recording(
        id=recording_id, title="Jeeves and Ada", started=started.isoformat(),
        names=["Jeeves", "Ada"], state=state, file=name, seconds=42.0, size=5, **more,
    )
    if name:
        library.folder.mkdir(parents=True, exist_ok=True)
        (library.folder / name).write_bytes(b"video")
    await library.async_add(recording)
    return recording


# The library


async def test_the_videos_are_kept_in_the_media_folder(library, tmp_path):
    assert library.folder == tmp_path / "chat_shows"


async def test_without_a_media_folder_they_are_kept_in_the_configuration_folder(hass, library):
    hass.config.media_dirs = {}

    assert library.folder == Path(hass.config.path("voice_assistant_manager_chat_shows"))


async def test_the_newest_recording_is_listed_first(library):
    await add(library, FIRST)
    await add(library, SECOND, started=datetime(2026, 12, 10, tzinfo=UTC))

    assert [item.id for item in library.listing()] == [SECOND, FIRST]


async def test_recordings_are_there_again_after_a_restart(hass, library):
    await add(library, description="The one about the cat.")

    again = recordings.Library(hass)
    await again.async_load()

    assert again.listing() == library.listing()


async def test_a_recording_being_made_when_home_assistant_stopped_is_failed(hass, library):
    await add(library, state="working")

    again = recordings.Library(hass)
    await again.async_load()

    assert again.get(FIRST).state == "failed"


@pytest.mark.parametrize(
    "stored",
    [
        "nonsense",
        {"id": "short", "title": "T", "started": "2026", "state": "ready"},
        {"id": FIRST, "title": "T", "started": "2026", "state": "odd"},
        {"id": FIRST, "title": 5, "started": "2026", "state": "ready"},
        {"id": FIRST, "title": "T", "started": "2026", "state": "ready", "file": "../x.mp4"},
        {"id": FIRST, "title": "T", "started": "2026", "state": "ready", "file": "/etc/passwd"},
    ],
)
async def test_what_is_stored_wrongly_is_not_loaded(hass, library, stored):
    await library._store.async_save({"recordings": [stored]})

    again = recordings.Library(hass)
    await again.async_load()

    assert again.listing() == []


async def test_only_a_ready_recording_has_a_file_to_download(library):
    await add(library, FIRST)
    await add(library, SECOND, state="failed")

    assert library.path(FIRST) == library.folder / "aaaaaa.mp4"
    assert library.path(SECOND) is None
    assert library.path("c" * 32) is None


async def test_editing_trims_and_limits_the_title_and_description(library):
    await add(library)

    assert await library.async_edit(FIRST, "  The   cat\n one ", " " + "d" * 600)

    assert library.get(FIRST).title == "The cat one"
    assert len(library.get(FIRST).description) == recordings.MAX_DESCRIPTION


@pytest.mark.parametrize(("recording", "title"), [(FIRST, "   "), (SECOND, "A title")])
async def test_an_edit_without_a_title_or_a_recording_is_refused(library, recording, title):
    await add(library)

    assert not await library.async_edit(recording, title, "")
    assert library.get(FIRST).title == "Jeeves and Ada"


async def test_deleting_removes_the_video_and_what_it_was_made_from(library):
    await add(library, state="failed")
    work = library.work_folder(FIRST)
    work.mkdir(parents=True)
    (work / "0.mp4").write_bytes(b"raw")

    assert await library.async_delete(FIRST)

    assert library.listing() == []
    assert not work.exists()


async def test_deleting_removes_the_file(library):
    await add(library)

    assert await library.async_delete(FIRST)

    assert not (library.folder / "aaaaaa.mp4").exists()


async def test_a_recording_being_made_cannot_be_deleted(library):
    await add(library, state="working")

    assert not await library.async_delete(FIRST)
    assert not await library.async_delete(SECOND)
    assert library.get(FIRST) is not None


def test_the_file_is_named_by_when_and_who(hass):
    name = recordings.file_name(STARTED, ["Jeeves", "Ada/../x"], FIRST)

    # In Home Assistant's own time zone, which the tests set to US Pacific.
    assert name == "2026-12-09 1315 Jeeves and Adax aaaaaa.mp4"


def test_a_file_without_usable_names_is_still_named(hass):
    assert recordings.file_name(STARTED, ["///"], FIRST).endswith(" Chat aaaaaa.mp4")


# The page


async def test_the_page_lists_renames_and_deletes(hass, hass_ws_client, library):
    await add(library)
    ws = await hass_ws_client(hass)

    await ws.send_json_auto_id({"type": f"{PREFIX}/list"})
    listed = (await ws.receive_json())["result"]["recordings"]
    assert listed == [
        {
            "id": FIRST, "title": "Jeeves and Ada", "started": STARTED.isoformat(),
            "names": ["Jeeves", "Ada"], "description": "", "state": "ready",
            "file": "aaaaaa.mp4", "seconds": 42.0, "size": 5,
        }
    ]

    await ws.send_json_auto_id(
        {"type": f"{PREFIX}/edit", "recording": FIRST, "title": "The cat", "description": "Fun"}
    )
    edited = (await ws.receive_json())["result"]
    assert edited["ok"] is True
    assert (edited["recordings"][0]["title"], edited["recordings"][0]["description"]) == (
        "The cat", "Fun"
    )

    await ws.send_json_auto_id({"type": f"{PREFIX}/delete", "recording": FIRST})
    assert (await ws.receive_json())["result"] == {"ok": True, "recordings": []}


@pytest.mark.parametrize(
    "command",
    [
        {"type": f"{PREFIX}/list"},
        {"type": f"{PREFIX}/edit", "recording": FIRST, "title": "T", "description": ""},
        {"type": f"{PREFIX}/delete", "recording": FIRST},
        {"type": f"{PREFIX}/link", "recording": FIRST},
    ],
)
async def test_only_an_administrator_may_use_the_recordings(
    hass, hass_ws_client, hass_read_only_access_token, library, command
):
    await add(library)
    ws = await hass_ws_client(hass, hass_read_only_access_token)

    await ws.send_json_auto_id(command)
    answer = await ws.receive_json()

    assert answer["success"] is False
    assert answer["error"]["code"] == "unauthorized"
    assert library.get(FIRST).title == "Jeeves and Ada"


@pytest.mark.parametrize("recording", ["../../secrets", "A" * 32, ""])
async def test_only_a_recordings_id_is_taken(hass, hass_ws_client, library, recording):
    ws = await hass_ws_client(hass)

    await ws.send_json_auto_id({"type": f"{PREFIX}/link", "recording": recording})

    assert (await ws.receive_json())["error"]["code"] == "invalid_format"


async def test_a_video_is_downloaded_from_a_signed_address(
    hass, hass_ws_client, hass_client_no_auth, library
):
    await add(library)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": f"{PREFIX}/link", "recording": FIRST})
    url = (await ws.receive_json())["result"]["url"]
    client = await hass_client_no_auth()

    response = await client.get(url)

    assert response.status == HTTPStatus.OK
    assert await response.read() == b"video"
    assert response.headers["Content-Disposition"] == 'attachment; filename="aaaaaa.mp4"'


async def test_a_video_is_not_served_without_a_login_or_a_signature(
    hass, hass_client_no_auth, library
):
    await add(library)
    client = await hass_client_no_auth()

    response = await client.get(f"/api/voice_assistant_manager/recordings/{FIRST}")

    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_a_video_is_not_served_to_someone_who_is_no_administrator(
    hass, hass_client, hass_read_only_access_token, library
):
    await add(library)
    client = await hass_client(hass_read_only_access_token)

    response = await client.get(f"/api/voice_assistant_manager/recordings/{FIRST}")

    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_an_administrator_is_told_when_there_is_no_such_video(
    hass, hass_client, library
):
    await add(library, state="failed")
    client = await hass_client()

    for recording in (FIRST, SECOND, "nonsense"):
        response = await client.get(f"/api/voice_assistant_manager/recordings/{recording}")
        assert response.status == HTTPStatus.NOT_FOUND


async def test_no_address_is_given_for_a_recording_without_a_video(
    hass, hass_ws_client, library
):
    await add(library, state="failed")
    ws = await hass_ws_client(hass)

    await ws.send_json_auto_id({"type": f"{PREFIX}/link", "recording": FIRST})

    assert (await ws.receive_json())["result"] == {"url": ""}


# What is asked of LiveTalking

BASE = "http://livetalking.local:8010"


def live(hass) -> avatar.LiveTalkingClient:
    return avatar.LiveTalkingClient(async_get_clientsession(hass), BASE)


@pytest.mark.parametrize(("status", "keeps"), [(200, True), (404, False), (405, False)])
async def test_a_livetalking_keeps_recordings_when_it_lists_them(
    hass, aioclient_mock, status, keeps
):
    aioclient_mock.get(f"{BASE}/recordings", status=status, json=[])

    assert await live(hass).async_records() is keeps


async def test_starting_a_recording_gives_its_id(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/record", json={"code": 0, "data": {"recording_id": "r_1-A"}})

    assert await live(hass).async_record_start("s1") == "r_1-A"
    assert aioclient_mock.mock_calls[0][2] == {"sessionid": "s1", "type": "start_record"}


@pytest.mark.parametrize(
    "reply",
    [
        {"code": 0},
        {"code": 0, "data": {}},
        {"code": -1, "data": {"recording_id": "r1"}},
        {"code": 0, "data": {"recording_id": "../../etc"}},
        {"code": 0, "data": {"recording_id": 7}},
        {"code": 0, "data": {"recording_id": "r" * 65}},
    ],
)
async def test_a_start_that_names_no_usable_recording_is_refused(hass, aioclient_mock, reply):
    aioclient_mock.post(f"{BASE}/record", json=reply)

    with pytest.raises(avatar.LiveTalkingError):
        await live(hass).async_record_start("s1")


async def test_ending_a_recording_names_the_session(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/record", json={"code": 0})

    await live(hass).async_record_end("s1")

    assert aioclient_mock.mock_calls[0][2] == {"sessionid": "s1", "type": "end_record"}


async def test_an_end_that_is_refused_raises(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/record", json={"code": -1})

    with pytest.raises(avatar.LiveTalkingError):
        await live(hass).async_record_end("s1")


async def test_a_recordings_account_file_and_removal_are_asked_by_its_id(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/recordings/r1", json={"code": 0, "data": {"state": "ready"}})
    aioclient_mock.get(f"{BASE}/recordings/r1/file", content=b"0123456789")
    aioclient_mock.delete(f"{BASE}/recordings/r1", json={"code": 0})
    pieces: list[bytes] = []

    async def write(chunk: bytes) -> None:
        pieces.append(chunk)

    assert await live(hass).async_recording("r1") == {"state": "ready"}
    await live(hass).async_recording_file("r1", write, 10)
    await live(hass).async_recording_delete("r1")

    assert b"".join(pieces) == b"0123456789"
    assert [str(call[1]) for call in aioclient_mock.mock_calls][-1] == f"{BASE}/recordings/r1"


async def test_a_file_larger_than_allowed_is_given_up(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/recordings/r1/file", content=b"0123456789")

    async def write(chunk: bytes) -> None:
        return None

    with pytest.raises(avatar.LiveTalkingError, match="larger"):
        await live(hass).async_recording_file("r1", write, 9)


@pytest.mark.parametrize(
    "reply",
    [["ready"], {"state": "ready"}, {"code": -1, "data": {"state": "ready"}}, {"code": 0, "data": []}],
)
async def test_an_account_that_is_no_success_with_its_data_is_refused(
    hass, aioclient_mock, reply
):
    aioclient_mock.get(f"{BASE}/recordings/r1", json=reply)

    with pytest.raises(avatar.LiveTalkingError):
        await live(hass).async_recording("r1")


@pytest.mark.parametrize("recording", ["../admin", "a/b", "", "r 1"])
async def test_nothing_is_asked_for_an_id_that_cannot_be_one(hass, aioclient_mock, recording):
    client = live(hass)

    for call in (client.async_recording, client.async_recording_delete):
        with pytest.raises(avatar.LiveTalkingError):
            await call(recording)

    assert aioclient_mock.mock_calls == []


async def test_a_line_is_said_with_its_reply_id(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/interrupt_talk", json={})
    aioclient_mock.post(f"{BASE}/humanaudio", json={})

    await live(hass).async_say("s1", "mp3", b"audio", reply_id="take-1")

    form = aioclient_mock.mock_calls[1][2]
    assert ("reply_id", "take-1") in [(f[0]["name"], f[2]) for f in form._fields]
