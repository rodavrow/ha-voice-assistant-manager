# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for face_speech: a reply spoken by ElevenLabs, with its face changes timed."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from custom_components.voice_assistant_manager import face_speech
from custom_components.voice_assistant_manager.elevenlabs import ElevenLabsError, Piece, Voice
from custom_components.voice_assistant_manager.face_speech import FaceLog, segments

VOICE = Voice("key-123", "voice-1")
ACCEPTED = frozenset({"neutral", "happy", "sad", "laughing"})
TABLE = {"laughs": "laughing"}
SECOND = b"\x00" * 16_000  # one second of MP3 at 128 kbit/s


async def pieces_of(*texts: str) -> AsyncIterator[str]:
    for text in texts:
        yield text


async def collect(gen: AsyncIterator[str]) -> list[str]:
    return [text async for text in gen]


# Cutting the reply into parts


async def test_the_first_part_is_the_first_sentence():
    parts = await collect(segments(pieces_of("Hello there. ", "How are you today? Fine.")))

    assert parts[0] == "Hello there. "
    assert "".join(parts) == "Hello there. How are you today? Fine."


async def test_later_parts_gather_sentences_up_to_a_size():
    long = "This is a sentence that goes on a while. " * 8
    parts = await collect(segments(pieces_of("Hi. ", long)))

    assert len(parts) >= 2
    assert all(len(part) <= face_speech.PART_CHARS + 60 for part in parts[1:])
    assert "".join(parts) == "Hi. " + long


async def test_a_part_is_never_cut_inside_a_tag():
    parts = await collect(segments(pieces_of("Hi. [sad", "]. Oh. Bye.")))

    assert all(part.count("[") == part.count("]") for part in parts)


async def test_a_blank_line_ends_a_part_at_once():
    parts = await collect(segments(pieces_of("Let me look", " that up.\n\n", "Found it.")))

    assert parts[0] == "Let me look that up.\n\n"


# Speaking, with the faces timed


class FakeVoice:
    """ElevenLabs as the tests want it: one second of audio per part, letters 0.05 s each."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.fail_on: int | None = None

    async def stream(self, session: Any, voice: Voice, text: str) -> AsyncIterator[Piece]:
        self.asked.append(text)
        if self.fail_on == len(self.asked):
            raise ElevenLabsError("ElevenLabs answered with status 500")
        spoken = [c for c in text if not c.isspace()] or ["."]
        timed = [(c, i * 0.05, (i + 1) * 0.05) for i, c in enumerate(spoken)]
        yield Piece(SECOND, timed)


@pytest.fixture
def voice(monkeypatch) -> FakeVoice:
    fake = FakeVoice()
    monkeypatch.setattr(face_speech.elevenlabs, "async_stream", fake.stream)
    return fake


async def speak(texts: AsyncIterator[str], log: FaceLog) -> bytes:
    audio = face_speech.async_speak(None, VOICE, texts, ACCEPTED, TABLE, log)
    return b"".join([chunk async for chunk in audio])


async def test_the_audio_of_every_part_comes_in_order(voice):
    log = FaceLog()

    audio = await speak(pieces_of("One. ", "Two. Three."), log)

    assert audio == SECOND * len(voice.asked)
    assert "".join(voice.asked) == "One. Two. Three."


async def test_a_tag_in_a_later_part_is_timed_from_the_start_of_the_reply(voice):
    log = FaceLog()

    await speak(pieces_of("Hello. ", "Well [sad] oh."), log)

    # Part 2 starts after 1 s of audio; "Well" ends at its 4th letter, 0.2 s in.
    assert log.changes == [{"emotion": "sad", "at_s": pytest.approx(1.2)}]


async def test_a_tag_that_fits_no_face_changes_nothing(voice):
    log = FaceLog()

    await speak(pieces_of("Hi. [whispers] Bye."), log)

    assert log.changes == []


async def test_the_same_face_twice_is_one_change(voice):
    log = FaceLog()

    await speak(pieces_of("[sad] Oh. ", "[sad] Oh dear."), log)

    assert [change["emotion"] for change in log.changes] == ["sad"]


async def test_a_feed_attached_late_gets_the_changes_so_far_and_the_rest():
    got: list[dict[str, Any]] = []
    log = FaceLog()
    log.add({"emotion": "sad", "at_s": 0.0})

    log.attach(got.append)
    log.add({"emotion": "happy", "at_s": 1.0})

    assert [change["emotion"] for change in got] == ["sad", "happy"]


class NormalVoice:
    """The assistant's normal engine: records what it is given, says b"N" per piece."""

    def __init__(self) -> None:
        self.given: list[str] = []

    async def speak(self, texts: AsyncIterator[str]) -> AsyncIterator[bytes]:
        async for text in texts:
            self.given.append(text)
            yield b"N"


async def test_a_failure_before_any_audio_has_the_normal_voice_say_all_of_it(voice):
    voice.fail_on = 1
    normal = NormalVoice()
    log = FaceLog()
    gen = face_speech.async_speak(
        None, VOICE, pieces_of("Hello there. ", "More."), ACCEPTED, TABLE, log, normal.speak
    )

    audio = b"".join([chunk async for chunk in gen])

    assert "".join(normal.given) == "Hello there. More."
    assert audio == b"N" * len(normal.given)


async def test_a_failure_after_audio_has_the_normal_voice_say_the_rest(voice):
    voice.fail_on = 2
    normal = NormalVoice()
    log = FaceLog()
    gen = face_speech.async_speak(
        None, VOICE, pieces_of("Hello. ", "More words. ", "And more."), ACCEPTED, TABLE, log,
        normal.speak,
    )

    audio = b"".join([chunk async for chunk in gen])

    assert audio.startswith(SECOND)
    assert "".join(normal.given) == "More words. And more."


async def test_without_a_normal_voice_a_failure_ends_the_reply_there(voice, caplog):
    voice.fail_on = 2
    log = FaceLog()

    audio = await speak(pieces_of("Hello. ", "More words here. ", "And more."), log)

    assert audio == SECOND
    assert "ElevenLabs stopped" in caplog.text


async def test_without_a_normal_voice_a_failure_before_any_audio_raises(voice):
    voice.fail_on = 1

    with pytest.raises(ElevenLabsError):
        await speak(pieces_of("Hello. "), FaceLog())


async def test_the_next_part_is_asked_for_while_the_first_is_still_playing(monkeypatch):
    started: list[str] = []
    release = asyncio.Event()

    async def stream(session, voice, text):
        started.append(text)
        if len(started) == 1:
            await release.wait()
        yield Piece(SECOND, [])

    monkeypatch.setattr(face_speech.elevenlabs, "async_stream", stream)
    log = FaceLog()
    gen = face_speech.async_speak(None, VOICE, pieces_of("One. ", "Two."), ACCEPTED, TABLE, log)
    first = asyncio.ensure_future(anext(gen))
    for _ in range(20):
        await asyncio.sleep(0)
    asked_before_first_played = list(started)
    release.set()
    await first
    await gen.aclose()

    assert asked_before_first_played == ["One. ", "Two."]
