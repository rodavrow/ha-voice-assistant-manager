# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The avatar TTS entity: speech passes through unchanged, a finished copy goes to the avatar."""

import asyncio
from collections.abc import AsyncGenerator
from types import MappingProxyType
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.components import tts
from homeassistant.components.tts.const import DATA_COMPONENT, DATA_TTS_MANAGER
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.voice_assistant_manager import avatar, avatar_stream, face_speech
from custom_components.voice_assistant_manager.const import DOMAIN
from custom_components.voice_assistant_manager.elevenlabs import ElevenLabsError, Piece

from .router_helpers import add_router, options_with

BASE = "http://livetalking.local:8010"
MP3 = b"ID3\x04\x00" + b"\x01" * 64
WAV_CHUNKS = [b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 16, b"\x02" * 40, b"\x03" * 40]


class FakeEngine(tts.TextToSpeechEntity):
    """A cloud-like engine: whole MP3 clips, its own voices."""

    def __init__(self, entity_id: str, voices: list[str], languages: list[str]) -> None:
        self.entity_id = entity_id
        self._attr_name = entity_id
        self._attr_unique_id = entity_id
        self._attr_supported_languages = languages
        self._attr_default_language = languages[0]
        self._attr_supported_options = ["voice"]
        self._attr_default_options = {"voice": voices[0]}
        self._voices = voices
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.error: Exception | None = None

    def async_get_supported_voices(self, language: str) -> list[tts.Voice] | None:
        return [tts.Voice(voice, voice.title()) for voice in self._voices]

    async def async_get_tts_audio(self, message, language, options):
        self.calls.append((message, language, dict(options)))
        if self.error is not None:
            raise self.error
        return "mp3", MP3


class FakeStreamingEngine(FakeEngine):
    """A local engine that streams WAV in chunks."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.fail_after_first_chunk = False
        self.fail_before_first_chunk: Exception | None = None
        self.no_audio = False
        # The pieces of text each request was given, as they came.
        self.pieces: list[list[str]] = []

    async def async_stream_tts_audio(self, request: tts.TTSAudioRequest) -> tts.TTSAudioResponse:
        pieces = [chunk async for chunk in request.message_gen]
        self.pieces.append(pieces)
        self.calls.append(("".join(pieces), request.language, dict(request.options)))

        async def chunks() -> AsyncGenerator[bytes]:
            if self.fail_before_first_chunk is not None:
                raise self.fail_before_first_chunk
            if self.no_audio:
                return
            for index, chunk in enumerate(WAV_CHUNKS):
                if index == 1 and self.fail_after_first_chunk:
                    raise HomeAssistantError("engine broke")
                yield chunk

        return tts.TTSAudioResponse("wav", chunks())


@pytest.fixture
async def engines(hass: HomeAssistant, tmp_path) -> dict[str, FakeEngine]:
    with patch("homeassistant.components.tts._init_tts_cache_dir", return_value=str(tmp_path)):
        assert await async_setup_component(hass, "tts", {})
    cloud = FakeEngine("tts.cloud_voice", ["warm", "bright"], ["en-GB", "en-US"])
    local = FakeStreamingEngine("tts.local_voice", ["calm"], ["en-GB", "nl-NL"])
    await hass.data[DATA_COMPONENT].async_add_entities([cloud, local])
    await hass.async_block_till_done()
    return {"cloud": cloud, "local": local}


# The face changes each clip the sender was asked to send came with (see `sent`).
faces_sent: list[list[dict[str, Any]]] = []


@pytest.fixture
def sent(monkeypatch) -> list[tuple[str, str, bytes, dict[str, Any]]]:
    """What the avatar sender was asked to send: (url, extension, audio, options)."""
    calls: list[tuple[str, str, bytes, dict[str, Any]]] = []
    faces_sent.clear()

    async def record(self, base_url, extension, audio, options, avatar_id="", faces=()):
        calls.append((base_url, extension, audio, dict(options)))
        faces_sent.append(list(faces))

    monkeypatch.setattr(avatar.AvatarSender, "async_send", record)
    return calls


async def add_avatar(
    hass: HomeAssistant, entry, engine: str, *, enabled: bool = True, title: str = "Ada avatar"
) -> str:
    subentry = ConfigSubentry(
        data=MappingProxyType(
            {avatar.CONF_ENGINE: engine, avatar.CONF_URL: BASE, avatar.CONF_ENABLED: enabled}
        ),
        subentry_type=avatar.SUBENTRY_TYPE,
        title=title,
        unique_id=None,
    )
    hass.config_entries.async_add_subentry(entry, subentry)
    # The entry's update listener reloads it, which adds the entity.
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id("tts", DOMAIN, subentry.subentry_id)
    assert entity_id is not None
    return entity_id


def set_avatar(hass: HomeAssistant, entry, **changes: Any) -> None:
    subentry = next(iter(entry.subentries.values()))
    hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, **changes})


async def speak(
    hass: HomeAssistant, engine: str, message: str = "Hello there", *, streamed: bool = False,
    options: dict[str, Any] | None = None, fmt: str | None = None,
) -> tuple[str, bytes]:
    """Speak as a satellite would. `fmt` is the format asked for; HA converts to it."""
    if fmt is not None:
        options = {**(options or {}), "preferred_format": fmt}
    stream = hass.data[DATA_TTS_MANAGER].async_create_result_stream(
        engine, use_file_cache=False, options=options
    )
    if streamed:

        async def words() -> AsyncGenerator[str]:
            for word in message.split(" "):
                yield word + " "

        stream.async_set_message_stream(words())
    else:
        stream.async_set_message(message)
    audio = b"".join([chunk async for chunk in stream.async_stream_result()])
    await hass.async_block_till_done()
    return stream.extension, audio


# Speech passes through unchanged


async def test_an_mp3_engine_speaks_through_the_avatar_unchanged(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")

    extension, audio = await speak(hass, avatar_id, options={"voice": "bright"})

    assert (extension, audio) == ("mp3", MP3)
    assert engines["cloud"].calls == [("Hello there", "en-GB", {"voice": "bright"})]


async def test_a_streaming_wav_engine_speaks_through_the_avatar_unchanged(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")

    extension, audio = await speak(hass, avatar_id, "Hello there", streamed=True, fmt="wav")

    assert (extension, audio) == ("wav", b"".join(WAV_CHUNKS))
    assert engines["local"].calls[0][0].strip() == "Hello there"


async def test_the_avatar_streams_exactly_when_its_engine_does(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    entity = tts.get_engine_instance(hass, avatar_id)
    assert entity.async_supports_streaming_input() is False

    set_avatar(hass, entry, engine="tts.local_voice")

    assert entity.async_supports_streaming_input() is True


# A finished copy goes to the avatar


async def test_a_finished_mp3_clip_is_sent_to_the_avatar_unconverted(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")

    await speak(hass, avatar_id)

    assert [(url, ext, audio) for url, ext, audio, _ in sent] == [(BASE, "mp3", MP3)]


async def test_a_streamed_clip_is_sent_once_complete(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")

    await speak(hass, avatar_id, streamed=True, fmt="wav")

    assert [(ext, audio) for _, ext, audio, _ in sent] == [("wav", b"".join(WAV_CHUNKS))]


TAGGED = "Hello there. [sad] Oh no."


def follows(on: bool = True) -> dict[str, Any]:
    return options_with(advanced={"face_follows": on, "voice_tags": True})


@pytest.mark.parametrize("streamed", [False, True])
async def test_without_timings_a_copy_has_its_faces_placed_by_sentence(
    hass, engines, sent, streamed
):
    entry = await add_router(hass, follows())
    engine = "tts.local_voice" if streamed else "tts.cloud_voice"
    avatar_id = await add_avatar(hass, entry, engine)

    await speak(hass, avatar_id, TAGGED, streamed=streamed, fmt="wav" if streamed else None)

    assert faces_sent == [[{"emotion": "sad", "sentence": 1, "share": round(10 / 14, 4)}]]


async def test_a_copy_has_no_faces_when_the_face_does_not_follow(hass, engines, sent):
    entry = await add_router(hass, follows(on=False))
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")

    await speak(hass, avatar_id, TAGGED)

    assert faces_sent == [[]]


async def test_regression_a_streamed_reply_feeds_its_faces_before_the_speech(
    hass, engines, sent, monkeypatch
):
    fed: list[Any] = []

    class Feed:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def async_open(self) -> bool:
            return True

        async def async_run(self) -> None:
            return None

        def face(self, change: dict[str, Any]) -> None:
            fed.append(change)

        def write(self, audio: bytes) -> None:
            fed.append("audio")

        def finish(self) -> None:
            fed.append("end")

    monkeypatch.setattr(
        avatar_stream, "feed_target", lambda *args: avatar_stream.FeedTarget(BASE, "s", "")
    )
    monkeypatch.setattr(avatar_stream, "ReplyFeed", Feed)
    entry = await add_router(hass, follows())
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")

    await speak(hass, avatar_id, TAGGED, streamed=True, fmt="wav")

    # After the audio, the avatar would only change its face at the very end.
    assert fed == [{"emotion": "sad", "sentence": 1}, "audio", "audio", "audio", "end"]
    # The copy of the whole clip is still placed by share as well.
    assert faces_sent == [[{"emotion": "sad", "sentence": 1, "share": round(10 / 14, 4)}]]


# With an ElevenLabs voice on the avatar: the faces at the moment they are said

SECOND = b"\xff\xfb" + b"\x00" * 15_998  # one second of MP3 at 128 kbit/s


class FakeElevenLabs:
    """One second of audio per request; every character takes 0.05 s."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.error: Exception | None = None

    async def stream(self, session: Any, voice: Any, text: str) -> AsyncGenerator[Piece]:
        self.asked.append((voice.voice_id, text))
        if self.error is not None:
            raise self.error
        timed = [(c, i * 0.05, (i + 1) * 0.05) for i, c in enumerate(text)]
        yield Piece(SECOND, timed)


@pytest.fixture
def eleven(monkeypatch) -> FakeElevenLabs:
    fake = FakeElevenLabs()
    monkeypatch.setattr(face_speech.elevenlabs, "async_stream", fake.stream)
    return fake


async def add_eleven_avatar(hass: HomeAssistant, entry, engine: str = "tts.cloud_voice") -> str:
    avatar_id = await add_avatar(hass, entry, engine)
    set_avatar(
        hass, entry, elevenlabs_voice="voice-1", elevenlabs_key="key-123456789"
    )
    await hass.async_block_till_done()
    return avatar_id


async def test_an_elevenlabs_avatar_speaks_with_elevenlabs_and_times_its_faces(
    hass, engines, sent, eleven
):
    entry = await add_router(hass, follows())
    avatar_id = await add_eleven_avatar(hass, entry)

    extension, audio = await speak(hass, avatar_id, TAGGED)

    assert (extension, audio) == ("mp3", SECOND * 2)
    assert [text for _, text in eleven.asked] == ["Hello there. ", "[sad] Oh no."]
    assert engines["cloud"].calls == []
    # "[sad]" opens the second part, which starts one second in.
    assert faces_sent == [[{"emotion": "sad", "at_s": 1.0}]]


async def test_an_elevenlabs_avatar_streams_even_when_its_engine_does_not(
    hass, engines, sent, eleven
):
    entry = await add_router(hass, follows())
    avatar_id = await add_eleven_avatar(hass, entry)

    assert tts.get_engine_instance(hass, avatar_id).async_supports_streaming_input() is True


async def test_elevenlabs_is_not_used_when_the_face_does_not_follow(hass, engines, sent, eleven):
    entry = await add_router(hass, follows(on=False))
    avatar_id = await add_eleven_avatar(hass, entry)

    assert await speak(hass, avatar_id, TAGGED) == ("mp3", MP3)
    assert eleven.asked == []


async def test_when_elevenlabs_fails_the_assistants_voice_says_the_reply(
    hass, engines, sent, eleven
):
    eleven.error = ElevenLabsError("ElevenLabs answered with status 401")
    entry = await add_router(hass, follows())
    avatar_id = await add_eleven_avatar(hass, entry)

    assert await speak(hass, avatar_id, TAGGED) == ("mp3", MP3)
    assert "".join(call[0] for call in engines["cloud"].calls) == TAGGED


async def test_when_elevenlabs_fails_a_voice_that_is_not_mp3_cannot_take_over(
    hass, engines, sent, eleven
):
    eleven.error = ElevenLabsError("ElevenLabs answered with status 401")
    entry = await add_router(hass, follows())
    avatar_id = await add_eleven_avatar(hass, entry, "tts.local_voice")

    with pytest.raises(ElevenLabsError, match="gives wav, not mp3"):
        await speak(hass, avatar_id, TAGGED)
    assert sent == []


async def test_a_clip_the_engine_failed_part_way_is_not_sent(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")
    engines["local"].fail_after_first_chunk = True

    with pytest.raises(HomeAssistantError):
        await speak(hass, avatar_id, streamed=True, fmt="wav")

    assert sent == []


async def test_a_disabled_avatar_sends_nothing_but_still_speaks(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice", enabled=False)

    assert await speak(hass, avatar_id) == ("mp3", MP3)
    assert sent == []


async def test_switching_the_engine_needs_no_reload(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    entity = tts.get_engine_instance(hass, avatar_id)

    set_avatar(hass, entry, engine="tts.local_voice")
    await hass.async_block_till_done()

    assert tts.get_engine_instance(hass, avatar_id) is entity
    assert entity.supported_languages == ["en-GB", "nl-NL"]
    assert [voice.voice_id for voice in entity.async_get_supported_voices("en-GB")] == ["calm"]
    assert entity.default_options == {"voice": "calm"}
    assert await speak(hass, avatar_id, fmt="wav") == ("wav", b"".join(WAV_CHUNKS))
    assert engines["cloud"].calls == []


async def test_the_avatar_offers_its_engines_languages_and_voices(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    entity = tts.get_engine_instance(hass, avatar_id)

    assert entity.supported_languages == ["en-GB", "en-US"]
    assert entity.default_language == "en-GB"
    assert entity.supported_options == ["voice"]
    voices = entity.async_get_supported_voices("en-GB")
    assert [voice.voice_id for voice in voices] == ["warm", "bright"]


# Nothing about the avatar can break or delay speech


async def test_unreachable_livetalking_does_not_affect_speech(hass, engines, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/admin/sessions", exc=aiohttp.ClientConnectionError())
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")

    assert await speak(hass, avatar_id) == ("mp3", MP3)
    assert aioclient_mock.call_count == 1


async def test_a_slow_avatar_does_not_delay_speech(hass, engines, monkeypatch):
    release = asyncio.Event()
    started = asyncio.Event()

    async def slow(self, *args, **kwargs):
        started.set()
        await release.wait()

    monkeypatch.setattr(avatar.AvatarSender, "async_send", slow)
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    stream = hass.data[DATA_TTS_MANAGER].async_create_result_stream(
        avatar_id, use_file_cache=False
    )
    stream.async_set_message("Hello there")

    audio = b"".join([chunk async for chunk in stream.async_stream_result()])

    assert audio == MP3
    await started.wait()
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_an_engine_error_reaches_home_assistant_unchanged(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    engines["cloud"].error = HomeAssistantError("quota used up")

    with pytest.raises(HomeAssistantError, match="quota used up"):
        await speak(hass, avatar_id)
    assert sent == []


async def test_a_missing_engine_offers_no_language_so_home_assistant_refuses(
    hass, engines, sent
):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    set_avatar(hass, entry, engine="tts.gone")

    with pytest.raises(HomeAssistantError) as raised:
        await speak(hass, avatar_id)
    assert raised.value.translation_key == "language_not_supported"
    assert engines["cloud"].calls == []
    assert sent == []


async def test_an_engine_that_vanished_mid_request_fails_as_not_found(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    entity = tts.get_engine_instance(hass, avatar_id)
    set_avatar(hass, entry, engine="tts.gone")

    with pytest.raises(HomeAssistantError) as raised:
        await entity.async_get_tts_audio("Hello", "en-GB", {})
    assert raised.value.translation_key == "provider_not_found"


async def test_an_avatar_never_wraps_another_avatar(hass, engines, sent):
    entry = await add_router(hass)
    first = await add_avatar(hass, entry, "tts.cloud_voice")
    entity = tts.get_engine_instance(hass, first)
    set_avatar(hass, entry, engine=first)

    with pytest.raises(HomeAssistantError):
        await entity.async_get_tts_audio("Hello", "en-GB", {})


# Without an avatar, nothing changes


async def test_an_assistant_without_an_avatar_has_no_tts_entity(hass):
    entry = await add_router(hass)

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert [entity.domain for entity in entities] == ["conversation"]
    assert "tts" not in hass.config.components


async def test_removing_the_avatar_removes_its_entity(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    subentry_id = next(iter(entry.subentries))

    hass.config_entries.async_remove_subentry(entry, subentry_id)
    await hass.async_block_till_done()

    assert er.async_get(hass).async_get(avatar_id) is None
    assert hass.states.get(avatar_id) is None
    assert entry.state is ConfigEntryState.LOADED
    unloaded = hass.config_entries.async_unload_platforms
    with patch.object(hass.config_entries, "async_unload_platforms", wraps=unloaded) as unload:
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert unload.call_args.args[1] == [Platform.CONVERSATION]


# The Add avatar and Reconfigure dialogs


async def start_flow(hass, entry, source: str = "user", subentry_id: str | None = None):
    context: dict[str, Any] = {"source": source}
    if subentry_id is not None:
        context["subentry_id"] = subentry_id
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, avatar.SUBENTRY_TYPE), context=context
    )


AVATAR_FORM = {
    "name": "Ada avatar",
    avatar.CONF_ENGINE: "tts.cloud_voice",
    avatar.CONF_URL: "http://livetalking.local:8010/",
    avatar.CONF_ENABLED: True,
}


async def test_adding_an_avatar_creates_its_tts_entity(hass, engines, sent):
    entry = await add_router(hass)

    result = await start_flow(hass, entry)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], AVATAR_FORM)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    (subentry,) = entry.subentries.values()
    assert subentry.title == "Ada avatar"
    assert dict(subentry.data) == {
        avatar.CONF_ENGINE: "tts.cloud_voice",
        avatar.CONF_URL: BASE,
        avatar.CONF_ENABLED: True,
        avatar.CONF_AVATAR_ID: "",
    }
    assert hass.states.get("tts.ada_avatar") is not None


@pytest.mark.parametrize("url", ["livetalking.local", "ftp://livetalking.local"])
async def test_the_add_dialog_refuses_an_address_that_is_not_http(hass, engines, url):
    entry = await add_router(hass)

    result = await start_flow(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**AVATAR_FORM, avatar.CONF_URL: url}
    )

    assert result["errors"] == {avatar.CONF_URL: "invalid_url"}
    assert entry.subentries == {}


async def test_the_add_dialog_refuses_an_avatar_as_the_engine(hass, engines, sent):
    entry = await add_router(hass)
    first = await add_avatar(hass, entry, "tts.cloud_voice")

    result = await start_flow(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**AVATAR_FORM, "name": "Second", avatar.CONF_ENGINE: first}
    )

    assert result["errors"] == {avatar.CONF_ENGINE: "engine_is_avatar"}


async def test_reconfigure_switches_the_engine_without_a_new_entity(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    entity = tts.get_engine_instance(hass, avatar_id)
    subentry_id = next(iter(entry.subentries))

    result = await start_flow(hass, entry, "reconfigure", subentry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {**AVATAR_FORM, avatar.CONF_ENGINE: "tts.local_voice", avatar.CONF_ENABLED: False},
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[subentry_id].data[avatar.CONF_ENGINE] == "tts.local_voice"
    assert entry.subentries[subentry_id].data[avatar.CONF_ENABLED] is False
    assert tts.get_engine_instance(hass, avatar_id) is entity


async def test_saving_assistant_settings_does_not_reload_it(hass, engines, sent):
    entry = await add_router(hass)
    await add_avatar(hass, entry, "tts.cloud_voice")

    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        hass.config_entries.async_update_entry(entry, options={**entry.options, "extra": 1})
        set_avatar(hass, entry, enabled=False)
        await hass.async_block_till_done()

    reload.assert_not_called()


async def test_renaming_an_avatar_renames_its_entity(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    subentry = next(iter(entry.subentries.values()))

    hass.config_entries.async_update_subentry(entry, subentry, title="Ada face")
    await hass.async_block_till_done()

    assert hass.states.get(avatar_id).name == "Ada face"



async def test_the_add_dialog_refuses_an_engine_that_does_not_exist(hass, engines):
    entry = await add_router(hass)

    result = await start_flow(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**AVATAR_FORM, avatar.CONF_ENGINE: "tts.nope"}
    )

    assert result["errors"] == {avatar.CONF_ENGINE: "engine_missing"}


async def test_reconfigure_refuses_the_avatar_itself_as_its_engine(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    subentry_id = next(iter(entry.subentries))

    result = await start_flow(hass, entry, "reconfigure", subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**AVATAR_FORM, avatar.CONF_ENGINE: avatar_id}
    )

    assert result["errors"] == {avatar.CONF_ENGINE: "engine_is_avatar"}
    assert entry.subentries[subentry_id].data[avatar.CONF_ENGINE] == "tts.cloud_voice"


async def test_a_send_still_running_is_cancelled_when_the_assistant_unloads(
    hass, engines, monkeypatch
):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def hang(self, *args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(avatar.AvatarSender, "async_send", hang)
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")
    await speak(hass, avatar_id)
    await started.wait()

    assert await hass.config_entries.async_unload(entry.entry_id)

    assert cancelled.is_set()


@pytest.mark.parametrize("streamed", [False, True])
async def test_the_debug_log_has_the_tags_but_not_the_words(
    hass, engines, sent, caplog, streamed
):
    caplog.set_level("DEBUG", logger="custom_components.voice_assistant_manager")
    entry = await add_router(hass, follows())
    avatar_id = await add_avatar(
        hass, entry, "tts.local_voice" if streamed else "tts.cloud_voice"
    )

    await speak(hass, avatar_id, TAGGED, streamed=streamed, fmt="wav" if streamed else None)

    ours = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith("custom_components.voice")
    )
    assert "[sad] -> sad" in ours
    assert "Hello there" not in ours
