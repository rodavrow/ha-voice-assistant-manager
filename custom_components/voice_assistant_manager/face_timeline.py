# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The avatar's face through a reply: which face each tag gives, and when it starts.

Every tag in the reply ([sad], [laughs], [smug, tired]) gives the face that suits it best
among the assistant's emotions, through its face table. A tag that fits no face is
ignored, so the face before it carries on. Nothing here touches Home Assistant.

A face starts where the last spoken word before its tag ends: a sound such as a laugh, or
the pause before a new sentence, sits in the gap after it. The time comes from the
voice's character timings when there are any (seconds), and otherwise from the tag's
place in the text (`sentence` and `share`), which LiveTalking matches to the pauses it hears.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from .emotion import AUDIO_TAG, tag_words

# One character of the voice's alignment: the character, its start and end in seconds.
Timed = tuple[str, float, float]

# Not the dot in "3.5" or "a.b": the voice does not pause there.
_SENTENCE_END: Final = re.compile(r"[.!?…]+(?=[\"')\]]*(?:\s|$))")


@dataclass(frozen=True)
class Mark:
    """A tag that changes the face: where it is in the text, and where in the speech."""

    position: int  # of the tag's "[" in the text
    face: str
    sentence: int  # the sentences that ended before it
    share: float  # of the spoken letters that come before it, 0 to 1


def best_face(tag: str, accepted: frozenset[str], table: Mapping[str, str]) -> str | None:
    """The face that suits a tag best, or None when none does.

    The whole tag first, then each part between commas, then each word: as a face on the
    accepted list itself, or through the face table to one that is on it.
    """
    whole = tag_words(tag)
    parts = [tag_words(part) for part in tag.split(",")]
    words = whole.split()
    for candidate in [whole, *parts, *words]:
        face = candidate if candidate in accepted else table.get(candidate)
        if face is not None and face in accepted:
            return face
    return None


def tag_report(text: str, accepted: frozenset[str], table: Mapping[str, str]) -> str:
    """Each tag of `text` and what it does to the face, for the log. No spoken words."""
    marks = {mark.position: mark for mark in face_marks(text, accepted, table)}
    found: list[str] = []
    for match in AUDIO_TAG.finditer(text):
        tag = match.group()
        if (mark := marks.get(match.start())) is not None:
            found.append(
                f"{tag} -> {mark.face} (after sentence {mark.sentence}, at {mark.share:.0%})"
            )
        elif (face := best_face(tag[1:-1], accepted, table)) is not None:
            found.append(f"{tag} -> {face} already")
        else:
            found.append(f"{tag} -> no fitting face")
    return ", ".join(found) or "no tags"


def _spoken(text: str) -> list[int]:
    """The positions of the spoken letters and digits: those outside square brackets."""
    positions: list[int] = []
    depth = 0
    for index, char in enumerate(text):
        if char == "[":
            depth += 1
        elif char == "]":
            depth = max(depth - 1, 0)
        elif depth == 0 and char.isalnum():
            positions.append(index)
    return positions


def face_marks(
    text: str, accepted: frozenset[str], table: Mapping[str, str], current: str | None = None
) -> list[Mark]:
    """The tags in `text` that change the face, in order. `current` is the face before it."""
    spoken = _spoken(text)
    total = len(spoken) or 1
    marks: list[Mark] = []
    for match in AUDIO_TAG.finditer(text):
        face = best_face(match.group()[1:-1], accepted, table)
        if face is None or face == current:
            continue
        current = face
        before = sum(1 for index in spoken if index < match.start())
        sentence = len(_SENTENCE_END.findall(_without_tags(text[: match.start()])))
        marks.append(Mark(match.start(), face, sentence, before / total))
    return marks


def placed_changes(
    text: str, accepted: frozenset[str], table: Mapping[str, str], current: str | None = None
) -> list[dict[str, Any]]:
    """The face changes of `text` placed by sentence and share, for speech with no timings.

    A tag before the first spoken word is the reply's opening face, which is sent with the
    reply already, so it is left out.
    """
    return [
        change(mark.face, mark=mark)
        for mark in face_marks(text, accepted, table, current)
        if letters_before(text, mark.position) > 0
    ]


class FaceTracker:
    """The face changes of a reply while its text is still coming, for a stream.

    Each is given as soon as its tag is complete, so that it reaches LiveTalking before the
    speech it belongs to. Only the sentence places it: how much of the reply comes before
    the tag is not known until the end. A tag inside the first sentence has no pause to
    wait for, so it is left out.
    """

    def __init__(self, accepted: frozenset[str], table: Mapping[str, str]) -> None:
        self._accepted = accepted
        self._table = table
        self._text = ""
        self._given = 0

    def feed(self, piece: str) -> list[dict[str, Any]]:
        self._text += piece
        if "]" not in piece:  # no tag ends here, so nothing is new
            return []
        marks = face_marks(self._text, self._accepted, self._table)
        new, self._given = marks[self._given :], len(marks)
        return [
            {"emotion": mark.face, "sentence": mark.sentence} for mark in new if mark.sentence
        ]


def _without_tags(text: str) -> str:
    return AUDIO_TAG.sub("", text)


def seconds_before(alignment: Sequence[Timed], letters: int) -> float:
    """Where the `letters`-th spoken letter of the alignment ends; 0 when it is 0.

    Characters inside square brackets are not spoken letters, so it makes no difference
    whether the voice lists a tag's own characters. Past the end: the last time there is.
    """
    if letters <= 0:
        return 0.0
    depth = 0
    counted = 0
    last = 0.0
    for char, _start, end in alignment:
        last = end
        if char == "[":
            depth += 1
        elif char == "]":
            depth = max(depth - 1, 0)
        elif depth == 0 and char.isalnum():
            counted += 1
            if counted == letters:
                return end
    return last


def spoken_letters(alignment: Sequence[Timed]) -> int:
    """How many spoken letters the alignment has timings for (see seconds_before)."""
    depth = 0
    counted = 0
    for char, _start, _end in alignment:
        if char == "[":
            depth += 1
        elif char == "]":
            depth = max(depth - 1, 0)
        elif depth == 0 and char.isalnum():
            counted += 1
    return counted


def letters_before(text: str, position: int) -> int:
    """How many spoken letters of `text` come before `position`."""
    return sum(1 for index in _spoken(text) if index < position)


def place(
    marks: Sequence[Mark], text: str, alignment: Sequence[Timed], offset: float = 0.0
) -> list[tuple[str, float]]:
    """(face, seconds from the start of the reply) of each mark, from the voice's timings.

    `text` is what the voice was given, `alignment` its timings for that text and
    `offset` where that audio starts in the reply.
    """
    return [
        (mark.face, offset + seconds_before(alignment, letters_before(text, mark.position)))
        for mark in marks
    ]


def change(face: str, *, at_s: float | None = None, mark: Mark | None = None) -> dict[str, Any]:
    """One face change as LiveTalking takes it: seconds when known, else the text's place."""
    item: dict[str, Any] = {"emotion": face}
    if at_s is not None:
        item["at_s"] = round(max(at_s, 0.0), 3)
    elif mark is not None:
        if mark.sentence:  # LiveTalking counts from 1, and refuses the whole list for a 0
            item["sentence"] = mark.sentence
        item["share"] = round(mark.share, 4)
    return item
