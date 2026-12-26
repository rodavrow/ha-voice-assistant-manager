# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The avatar's face in a video call: which face each tag gives, and when."""

from custom_components.voice_assistant_manager.call_faces import LETTER_SECONDS, CallFaces
from custom_components.voice_assistant_manager.face_timeline import Timed

FACES = frozenset({"neutral", "happy", "sad", "laughing"})
TABLE = {"laughs": "laughing", "excited": "happy"}


def timed(text: str, start: float = 0.0, each: float = 0.1) -> list[Timed]:
    """Every character of `text` takes `each` seconds."""
    return [(char, start + i * each, start + (i + 1) * each) for i, char in enumerate(text)]


def faces() -> CallFaces:
    return CallFaces(FACES, TABLE)


def test_an_opening_tag_gives_the_face_from_the_start_of_the_answer():
    answer = faces()
    answer.begin(12.0)

    assert answer.said("[excited] Hello there.") == [("happy", 12.0)]


def test_an_answer_without_an_opening_tag_starts_neutral():
    """Otherwise the last face of the answer before would stay."""
    answer = faces()
    answer.begin(3.0)

    assert answer.said("Hello there.") == [("neutral", 3.0)]


def test_a_later_tag_waits_for_the_timing_of_the_words_before_it():
    answer = faces()
    answer.begin(10.0)
    opening = answer.said("Ab. [laughs] Cd.")

    placed = answer.spoken(timed("Ab. "), at=10.0)

    assert opening == [("neutral", 10.0)]
    assert [(face, round(at, 3)) for face, at in placed] == [("laughing", 10.2)]


def test_a_tag_whose_timing_came_before_the_text_is_placed_with_the_text():
    answer = faces()
    answer.begin(0.0)
    assert answer.spoken(timed("Ab. Cd."), at=0.0) == []

    placed = answer.said("Ab. [laughs] Cd.")

    assert [(face, round(at, 3)) for face, at in placed] == [("neutral", 0.0), ("laughing", 0.2)]


def test_timings_that_start_again_with_each_piece_of_audio():
    answer = faces()
    answer.begin(0.0)
    answer.said("Abcde [laughs] fg [sad] hi")
    answer.spoken(timed("Abcde "), at=0.0)

    placed = answer.spoken(timed("fg "), at=0.6)

    assert [(face, round(at, 3)) for face, at in placed] == [("sad", 0.8)]


def test_timings_that_count_on_through_the_answer():
    answer = faces()
    answer.begin(5.0)
    answer.said("Abcde [laughs] fg [sad] hi")
    answer.spoken(timed("Abcde "), at=5.0)

    placed = answer.spoken(timed("fg ", start=0.6), at=5.6)

    assert [(face, round(at, 3)) for face, at in placed] == [("sad", 5.8)]


def test_without_timings_a_tag_is_placed_by_the_letters_before_it():
    answer = faces()
    answer.begin(1.0)
    answer.spoken([], at=1.0)

    placed = answer.said("Abcd. [laughs] Ef.")

    assert placed == [("neutral", 1.0), ("laughing", 1.0 + 4 * LETTER_SECONDS)]


def test_each_change_is_given_once():
    answer = faces()
    answer.begin(0.0)
    answer.said("[sad] Ab.")

    assert answer.spoken(timed("Ab."), at=0.0) == []


def test_an_unknown_tag_changes_nothing():
    answer = faces()
    answer.begin(0.0)
    answer.spoken(timed("Ab. Cd."), at=0.0)

    assert answer.said("[happy] Ab. [clears throat] Cd.") == [("happy", 0.0)]


def test_a_new_answer_forgets_the_one_before():
    answer = faces()
    answer.begin(0.0)
    answer.said("[sad] Ab.")
    answer.begin(9.0)

    assert answer.said("[happy] Cd.") == [("happy", 9.0)]


def test_a_voice_that_times_its_tags_gives_the_faces_before_the_words_come():
    answer = faces()
    answer.begin(0.0)

    placed = answer.spoken(timed("[happy] Ab. [laughs] Cd."), at=0.0)

    assert [(face, round(at, 3)) for face, at in placed] == [("happy", 0.0), ("laughing", 1.0)]
    assert answer.said("[happy] Ab. [laughs] Cd.") == []


def test_regression_timings_a_little_longer_than_their_audio_still_count_from_the_piece():
    """They were taken for times of the whole answer, so the face came seconds early."""
    answer = faces()
    answer.begin(0.0)
    answer.spoken(timed("Abcd. "), at=0.0)

    placed = answer.spoken(timed("Ef. [laughs] Gh."), at=6.0)

    assert [(face, round(at, 3)) for face, at in placed] == [("neutral", 0.0), ("laughing", 6.2)]
