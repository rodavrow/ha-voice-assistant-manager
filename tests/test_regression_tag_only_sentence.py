# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regression: an avatar reply went silent when a sentence held only audio tags.

With voice tags on, "[concerned?] Nope…" reached ElevenLabs as it was. Home Assistant's
ElevenLabs streaming splits the text into sentences and ends one at the "?" inside the
brackets; ElevenLabs leaves tags out, found the sentence "[concerned?]" empty and refused
the reply (400 input_text_empty) before any audio, so the avatar was fed nothing. A tag
after the last sentence ("Great. [laughs]") did the same.
"""

import logging

import pytest
from homeassistant.exceptions import HomeAssistantError
from sentence_stream import SentenceBoundaryDetector

from custom_components.voice_assistant_manager import incidents
from custom_components.voice_assistant_manager.emotion import LoneTagFilter, strip_audio_tags

from .router_helpers import add_router
from .test_avatar_tts import add_avatar, engines, sent, speak  # noqa: F401 - fixtures

SEEN = [
    "[concerned?] Nope tag invalid. choose sad face. [sad] [softly] I'm sorry, Alex.",
    "[agreeing] [sheepish?] Audio tag invalid. Use [thoughtful]. Nee, je hebt gelijk…",
]
NO_AUDIO = "the voice engine failed before any audio"


def filtered(text: str) -> str:
    lone_tags = LoneTagFilter()
    return lone_tags.feed(text) + lone_tags.flush()


def sentences(text: str) -> list[str]:
    """The sentences Home Assistant's ElevenLabs streaming sends one by one."""
    detector = SentenceBoundaryDetector()
    found = list(detector.add_chunk(text))
    if rest := detector.finish():
        found.append(rest)
    return found


# The filter


@pytest.mark.parametrize("text", SEEN)
def test_the_replies_seen_have_no_sentence_without_words_any_more(text):
    assert [s for s in sentences(text) if not strip_audio_tags(s).strip()] != []

    assert all(strip_audio_tags(s).strip() for s in sentences(filtered(text)))


def test_a_tag_shaped_group_with_a_question_mark_is_left_out_with_its_space():
    assert filtered(SEEN[0]) == (
        "Nope tag invalid. choose sad face. [sad] [softly] I'm sorry, Alex."
    )


def test_a_good_tag_before_a_bad_one_stays_with_the_words():
    assert filtered(SEEN[1]) == (
        "[agreeing] Audio tag invalid. Use [thoughtful]. Nee, je hebt gelijk…"
    )


@pytest.mark.parametrize("mark", ["?", "!", ".", "…"])
def test_any_sentence_mark_in_a_group_leaves_it_out(mark):
    assert filtered(f"Hi [why{mark}] there") == "Hi there"


def test_a_tag_after_the_last_sentence_is_left_out():
    assert filtered("Great. [laughs]") == "Great."


def test_a_tag_between_sentences_is_kept():
    assert filtered("Great. [laughs] Off we go.") == "Great. [laughs] Off we go."


@pytest.mark.parametrize(
    "text",
    [
        "Hello there, how are you? ", "[1] and [2b] are notes", "Unclosed [oops", "[sad] Hi",
        "[[sad] Hi", "[-] a list item",
    ],
)
def test_other_text_is_unchanged(text):
    assert filtered(text) == text


@pytest.mark.parametrize("text", [*SEEN, "Great. [laughs]", "Hi [why?] there", "[sad] Hi "])
def test_one_character_at_a_time_gives_the_same(text):
    lone_tags = LoneTagFilter()

    pieces = "".join(lone_tags.feed(char) for char in text) + lone_tags.flush()

    assert pieces == filtered(text)


@pytest.mark.parametrize("text", ["[laughs] [sighs]", "[concerned?]", " [sad] "])
def test_a_message_of_only_tags_is_passed_on_as_it_came(text):
    assert filtered(text) == text


def test_what_was_left_out_is_listed():
    lone_tags = LoneTagFilter()

    lone_tags.feed("[concerned?] Fine. [laughs]")
    lone_tags.flush()

    assert lone_tags.left_out == ["[concerned?]", "[laughs]"]


# Through the avatar


async def test_a_streamed_reply_reaches_the_engine_without_lone_tags(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")

    await speak(hass, avatar_id, "[concerned?] Hello. [laughs]", streamed=True, fmt="wav")

    pieces = engines["local"].pieces[-1]
    assert "".join(pieces) == "Hello."
    assert all("[" not in piece for piece in pieces)


async def test_a_reply_that_is_not_streamed_reaches_the_engine_without_lone_tags(
    hass, engines, sent
):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.cloud_voice")

    await speak(hass, avatar_id, "[concerned?] Hello. [laughs]")

    assert engines["cloud"].calls[-1][0] == "Hello."


async def test_an_engine_failing_before_any_audio_is_warned_about_once(
    hass, engines, sent, caplog
):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")
    engines["local"].fail_before_first_chunk = HomeAssistantError("input_text_empty")

    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(HomeAssistantError, match="^input_text_empty$"),
    ):
        await speak(hass, avatar_id, "Hello.", streamed=True, fmt="wav")

    warned = [r for r in caplog.records if NO_AUDIO in r.getMessage()]
    assert [(r.levelno, avatar_id in r.getMessage()) for r in warned] == [(logging.WARNING, True)]
    assert sent == []


async def test_an_engine_that_gives_no_audio_is_warned_about(hass, engines, sent, caplog):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")
    engines["local"].no_audio = True

    with caplog.at_level(logging.WARNING):
        await speak(hass, avatar_id, "Hello.", streamed=True, fmt="wav")

    assert len([r for r in caplog.records if NO_AUDIO in r.getMessage()]) == 1


async def test_an_engine_failing_after_its_first_audio_is_not_warned_about(
    hass, engines, sent, caplog
):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")
    engines["local"].fail_after_first_chunk = True

    with caplog.at_level(logging.WARNING), pytest.raises(HomeAssistantError):
        await speak(hass, avatar_id, "Hello.", streamed=True, fmt="wav")

    assert not [r for r in caplog.records if NO_AUDIO in r.getMessage()]


async def test_a_voice_that_fails_before_any_audio_is_kept_as_an_incident(hass, engines, sent):
    entry = await add_router(hass)
    avatar_id = await add_avatar(hass, entry, "tts.local_voice")
    engines["local"].no_audio = True

    await speak(hass, avatar_id, "Hello.", streamed=True, fmt="wav")

    assert [(i.reason, i.who) for i in incidents.everything(hass, entry.entry_id)] == [
        (incidents.Reason.VOICE_FAILED, None)
    ]
