# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The avatar's face in a video call: which face each tag of an answer gives, and when.

The agent's words come with their tags ([laughs]) once its voice has started, and the voice
may bring the time of each character. A tag's face starts where the last letter before it
ends. All times are seconds of the call's speech, counted from its start.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from .emotion import AUDIO_TAG, NEUTRAL
from .face_timeline import (
    Timed,
    face_marks,
    letters_before,
    seconds_before,
    spoken_letters,
    tag_report,
)

# How long a spoken letter takes, about, for a voice that brings no timings. On the short
# side: a face a little early looks better than one that is late.
LETTER_SECONDS: Final = 0.065

Placed = list[tuple[str, float]]


class CallFaces:
    """Places the faces of one answer after the other."""

    def __init__(self, accepted: frozenset[str], table: Mapping[str, str]) -> None:
        self._accepted = accepted
        self._table = table
        self.begin(0.0)

    def begin(self, at: float) -> None:
        """A new answer starts at `at`."""
        self._start = at
        self._text = ""
        self._timings: list[Timed] = []
        self._has_audio = False
        self._opened = False
        self._given = 0

    def said(self, text: str) -> Placed:
        """The answer's words, or more of them, with their tags."""
        self._text = f"{self._text} {text}" if self._text else text
        return self._place()

    def report(self, text: str) -> str:
        """What each tag of `text` does to the face, for the log. No spoken words."""
        return tag_report(text, self._accepted, self._table)

    def spoken(self, timings: Sequence[Timed], at: float) -> Placed:
        """A piece of the voice that starts at `at`, with its timings if any."""
        self._has_audio = True
        if timings:
            # Some voices time each piece from its own start, others the whole answer: then
            # the first time is about where the piece is in the answer, and not about 0.
            # Where they end tells nothing: they can run on after the audio of their piece.
            offset = self._start if timings[0][1] > (at - self._start) / 2 else at
            self._timings += [(char, offset + s, offset + e) for char, s, e in timings]
        return self._place()

    def _place(self) -> Placed:
        """The changes whose time has become known."""
        # A voice that times its tags too tells them before the words come.
        text = self._text or "".join(char for char, _start, _end in self._timings)
        if not self._text and not AUDIO_TAG.search(text):
            return []
        placed: Placed = []
        marks = face_marks(text, self._accepted, self._table)
        if not self._opened:
            self._opened = True
            if not marks or letters_before(text, marks[0].position):
                # The last face of the answer before does not stay.
                placed.append((NEUTRAL, self._start))
        for mark in marks[self._given :]:
            letters = letters_before(text, mark.position)
            if letters == 0:
                at = self._start
            elif self._timings:
                if spoken_letters(self._timings) < letters:
                    break
                at = seconds_before(self._timings, letters)
            elif self._has_audio:
                at = self._start + letters * LETTER_SECONDS
            else:
                break
            placed.append((mark.face, at))
            self._given += 1
        return placed
