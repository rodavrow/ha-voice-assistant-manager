"""Tests for elevenlabs: speech with character timings from ElevenLabs."""

import base64
import json

import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.voice_assistant_manager import elevenlabs
from custom_components.voice_assistant_manager.elevenlabs import ElevenLabsError, Voice

VOICE = Voice(api_key="key-123", voice_id="voice-1", model_id="eleven_v3")
URL = f"{elevenlabs.API}/v1/text-to-speech/voice-1/stream/with-timestamps"
AUDIO = b"\xff\xfb" + b"\x00" * 1598  # 1600 bytes: 0.1 s at 128 kbit/s


def chunk(text: str, start: float, audio: bytes = AUDIO, key: str = "alignment") -> dict:
    return {
        "audio_base64": base64.b64encode(audio).decode(),
        key: {
            "characters": list(text),
            "character_start_times_seconds": [start + i * 0.01 for i in range(len(text))],
            "character_end_times_seconds": [start + (i + 1) * 0.01 for i in range(len(text))],
        },
    }


def body(*chunks: dict, separator: str = "\n") -> bytes:
    return separator.join(json.dumps(c) for c in chunks).encode()


async def speak(hass, text: str = "Hi there") -> list[elevenlabs.Piece]:
    session = async_get_clientsession(hass)
    return [piece async for piece in elevenlabs.async_stream(session, VOICE, text)]


async def test_the_request_names_the_voice_model_and_key(hass, aioclient_mock):
    aioclient_mock.post(URL, content=body(chunk("Hi", 0.0)))

    await speak(hass, "Hi")

    (call,) = aioclient_mock.mock_calls
    _method, url, data, headers = call
    assert str(url).startswith(URL)
    assert url.query["output_format"] == elevenlabs.OUTPUT_FORMAT
    assert data == {"text": "Hi", "model_id": "eleven_v3"}
    assert headers["xi-api-key"] == "key-123"


async def test_each_chunk_gives_its_audio_and_timings(hass, aioclient_mock):
    aioclient_mock.post(URL, content=body(chunk("Hi", 0.0), chunk(" there", 0.02)))

    pieces = await speak(hass)

    assert [piece.audio for piece in pieces] == [AUDIO, AUDIO]
    assert pieces[1].alignment[0] == (" ", pytest.approx(0.02), pytest.approx(0.03))


@pytest.mark.parametrize("separator", ["\n", "\n\n", "", "\r\n"])
async def test_chunks_are_read_whatever_separates_them(hass, aioclient_mock, separator):
    aioclient_mock.post(URL, content=body(chunk("Hi", 0.0), chunk("!", 0.02), separator=separator))

    assert len(await speak(hass)) == 2


async def test_timings_that_restart_per_chunk_are_made_continuous(hass, aioclient_mock):
    # Some ElevenLabs endpoints time each chunk from 0: the audio before it is added.
    aioclient_mock.post(URL, content=body(chunk("Hello", 0.0), chunk(" you", 0.0)))

    pieces = await speak(hass)

    assert pieces[1].alignment[0][1] == pytest.approx(0.1)  # after 0.1 s of audio


async def test_a_chunk_without_timings_still_gives_its_audio(hass, aioclient_mock):
    plain = {"audio_base64": base64.b64encode(AUDIO).decode(), "alignment": None}
    aioclient_mock.post(URL, content=body(plain))

    (piece,) = await speak(hass)

    assert (piece.audio, piece.alignment) == (AUDIO, [])


async def test_the_normalized_timings_are_used_when_there_are_no_others(hass, aioclient_mock):
    aioclient_mock.post(URL, content=body(chunk("Hi", 0.0, key="normalized_alignment")))

    (piece,) = await speak(hass)

    assert [c for c, _s, _e in piece.alignment] == ["H", "i"]


@pytest.mark.parametrize("status", [401, 422, 500])
async def test_a_refusal_raises_without_the_key_in_the_message(hass, aioclient_mock, status):
    aioclient_mock.post(URL, status=status, text="nope")

    with pytest.raises(ElevenLabsError) as raised:
        await speak(hass)

    assert str(status) in str(raised.value)
    assert "key-123" not in str(raised.value)


async def test_an_answer_that_is_not_json_raises(hass, aioclient_mock):
    aioclient_mock.post(URL, content=b"<html>busy</html>")

    with pytest.raises(ElevenLabsError):
        await speak(hass)


async def test_a_voice_id_is_quoted_into_the_address(hass, aioclient_mock):
    voice = Voice(api_key="k", voice_id="a/b", model_id="m")
    aioclient_mock.post(
        f"{elevenlabs.API}/v1/text-to-speech/a%2Fb/stream/with-timestamps",
        content=body(chunk("Hi", 0.0)),
    )
    session = async_get_clientsession(hass)

    assert [p async for p in elevenlabs.async_stream(session, voice, "Hi")]


def test_seconds_of_audio_counts_mp3_bytes_at_the_bitrate():
    assert elevenlabs.seconds_of(AUDIO * 10) == pytest.approx(1.0)
