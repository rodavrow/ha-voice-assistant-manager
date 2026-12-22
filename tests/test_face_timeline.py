# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for face_timeline: which face each tag in a reply gives, and when."""

import pytest

from custom_components.voice_assistant_manager.emotion import DEFAULT_EMOTIONS
from custom_components.voice_assistant_manager.face_timeline import (
    FaceTracker,
    Mark,
    best_face,
    face_marks,
    place,
    placed_changes,
    seconds_before,
    tag_report,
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


# Placed by the text alone: what LiveTalking can use


def test_regression_a_tag_inside_the_first_sentence_is_placed_by_share_only():
    # LiveTalking counts sentences from 1: a 0 made it refuse every change of the clip.
    (item,) = placed_changes("Well [laughs] that is funny.", ACCEPTED, TABLE)

    assert item == {"emotion": "laughing", "share": round(4 / 15, 4)}


@pytest.mark.parametrize("text", ["It is 3.5 degrees. [sad] Cold.", "See a.b.com now. [sad] Bye."])
def test_regression_a_dot_inside_a_word_does_not_end_a_sentence(text):
    (item,) = placed_changes(text, ACCEPTED, TABLE)

    assert item["sentence"] == 1


def test_faces_are_known_as_soon_as_their_tag_is_written():
    tracker = FaceTracker(ACCEPTED, TABLE)

    given = [tracker.feed(piece) for piece in ("Hello there. [s", "ad] Oh", " no. [laughs]", " Ha.")]

    assert given == [
        [],
        [{"emotion": "sad", "sentence": 1}],
        [{"emotion": "laughing", "sentence": 2}],
        [],
    ]


def test_the_opening_face_and_a_repeated_face_are_not_given_again():
    tracker = FaceTracker(ACCEPTED, TABLE)

    assert tracker.feed("[sad] Oh. [sighs] Oh dear.") == []


def test_a_change_a_stream_cannot_place_is_not_given():
    # Inside the first sentence there is no pause to wait for, and a stream has no length.
    assert FaceTracker(ACCEPTED, TABLE).feed("Well [laughs] that") == []


def test_the_report_says_what_each_tag_did_and_none_of_the_words():
    report = tag_report("Secret. [sad] Oh. [sighs] Oh. [pause] Bye.", ACCEPTED, TABLE)

    assert report == (
        "[sad] -> sad (after sentence 1, at 46%), [sighs] -> sad already, "
        "[pause] -> no fitting face"
    )


def test_the_report_of_a_reply_without_tags():
    assert tag_report("Just words.", ACCEPTED, TABLE) == "no tags"
