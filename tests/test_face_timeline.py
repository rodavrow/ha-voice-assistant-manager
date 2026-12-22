# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for face_timeline: which face each tag in a reply gives, and when."""

import pytest

from custom_components.voice_assistant_manager.emotion import DEFAULT_EMOTIONS
from custom_components.voice_assistant_manager.face_timeline import (
    Mark,
    best_face,
    face_marks,
    place,
    seconds_before,
)

ACCEPTED = frozenset({"neutral", "happy", "sad", "angry", "sarcastic", "laughing"})
TABLE = {"laughs": "laughing", "sighs": "sad", "smug": "sarcastic", "excited": "happy"}


# Which face a tag gives


@pytest.mark.parametrize(
    ("tag", "face"),
    [
        ("sad", "sad"),  # a face tag
        ("SAD", "sad"),
        ("laughs", "laughing"),  # through the face table
        ("smug, tired", "sarcastic"),  # the first part that fits
        ("whispering, sighs", "sad"),
        ("very excited", "happy"),  # a word that fits
        ("pause", None),  # nothing fits: ignored
        ("whispers", None),
    ],
)
def test_best_face_is_the_nearest_available_face(tag, face):
    assert best_face(tag, ACCEPTED, TABLE) == face


def test_a_face_outside_the_accepted_list_does_not_count():
    assert best_face("laughs", DEFAULT_EMOTIONS, TABLE) is None


# Where the tags are


def test_every_tag_that_fits_is_marked_with_its_position():
    text = "Well [laughs] that is funny. [sad] But it is over. [pause] Bye."

    assert face_marks(text, ACCEPTED, TABLE) == [
        Mark(5, "laughing", 0, 4 / 29),
        Mark(29, "sad", 1, 15 / 29),
    ]


def test_a_tag_that_repeats_the_current_face_is_left_out():
    text = "[sad] Oh. [sighs] Oh dear."

    assert [mark.face for mark in face_marks(text, ACCEPTED, TABLE)] == ["sad"]


def test_the_sentence_counts_the_sentences_before_the_tag():
    text = "One. Two! Three? [sad] Four."

    (mark,) = face_marks(text, ACCEPTED, TABLE)
    assert mark.sentence == 3


def test_no_tags_no_marks():
    assert face_marks("Just words.", ACCEPTED, TABLE) == []


def test_the_share_is_of_the_spoken_letters_only():
    (mark,) = face_marks("ab [sad] cd", ACCEPTED, TABLE)

    assert mark.share == 0.5


# When: ElevenLabs' character timings


def chars(text: str, step: float = 0.1) -> list[tuple[str, float, float]]:
    return [(c, i * step, (i + 1) * step) for i, c in enumerate(text)]


def test_a_face_starts_where_the_last_word_before_it_ends():
    alignment = chars("Well that")

    assert seconds_before(alignment, 4) == pytest.approx(0.4)  # after "Well"


def test_a_face_at_the_start_starts_at_zero():
    assert seconds_before(chars("Hi"), 0) == 0.0


def test_tag_letters_in_the_alignment_are_not_counted_as_spoken():
    # Whether ElevenLabs lists the tag's own characters or not, the time is the same.
    with_tag = chars("Well [laughs] that")

    assert seconds_before(with_tag, 4) == pytest.approx(0.4)


def test_more_letters_than_the_alignment_has_gives_its_last_time():
    assert seconds_before(chars("Hi"), 10) == pytest.approx(0.2)


def test_place_gives_each_mark_its_time_from_the_start_of_the_reply():
    text = "Well [laughs] that is it. [sad] Bye."
    marks = face_marks(text, ACCEPTED, TABLE)
    alignment = chars("Well  that is it.  Bye.")

    placed = place(marks, text, alignment, offset=2.0)

    assert placed == [("laughing", pytest.approx(2.4)), ("sad", pytest.approx(3.6))]
