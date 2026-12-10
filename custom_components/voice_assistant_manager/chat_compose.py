# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lays a recorded chat out as the stage card showed it (frontend/stage.js), for ffmpeg.

The card moves things: when the speaker changes, the two avatars glide into each other's
place, and a chat's photo shrinks from across the screen into its inset at the first line.
ffmpeg is told the same moves frame by frame, as commands to named filters (its `sendcmd`):
each picture is cut to the shape of its box, scaled to the box's size and put at its place.
Each avatar carries its name as the card shows it, drawn with Pillow, which Home Assistant
ships; without a usable Pillow the video has no names.

Everything here is worked out from the plan of a recording (chat_record.Plan) and writes
nothing: chat_record.py writes the files and runs ffmpeg.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

# The picture, and the card's boxes on it: left, top, width, height.
WIDTH: Final = 1280
HEIGHT: Final = 720
FPS: Final = 25
Rect = tuple[int, int, int, int]
FULL: Final[Rect] = (0, 0, WIDTH, HEIGHT)
# .actor.inset: left 72 %, top 66 %, 25 % x 30 %.
INSET: Final[Rect] = (922, 475, 320, 216)
# .photo.inset: the same, at top 33 %.
PHOTO_INSET: Final[Rect] = (922, 238, 320, 216)
# How long the card takes over a move (its CSS transitions), in seconds.
GLIDE: Final = 0.35
PHOTO_GLIDE: Final = 0.6
# The card changes the speaker when a line is sent, a moment before its first sound.
LEAD: Final = 0.35
# How long a photo is across the picture when no line's time is known.
PHOTO_INTRO: Final = 5.0

# Shapes this close count as the same.
NEARLY_SAME: Final = 0.01

# The name on an avatar: .name, and .main .name.
SMALL_NAME: Final = (18, 12, 10)  # font size, left, top
LARGE_NAME: Final = (26, 0.03, 0.04)  # font size, left and top as a share of the box
OUTLINE: Final = "outline.png"

# Input numbers of the avatars; the pictures drawn here follow.
A: Final = 0
B: Final = 1


def ease(share: float) -> float:
    """CSS "ease", cubic-bezier(0.25, 0.1, 0.25, 1): how far a move is after this share
    of its time."""
    if share <= 0:
        return 0.0
    if share >= 1:
        return 1.0

    def curve(t: float, first: float, second: float) -> float:
        return 3 * (1 - t) ** 2 * t * first + 3 * (1 - t) * t**2 * second + t**3

    low, high = 0.0, 1.0
    for _ in range(30):
        middle = (low + high) / 2
        if curve(middle, 0.25, 0.25) < share:
            low = middle
        else:
            high = middle
    return curve((low + high) / 2, 0.1, 1.0)


def _even(value: float, least: int = 2) -> int:
    return max(least, round(value / 2) * 2)


def contain(width: int, height: int) -> Rect:
    """Where a picture of this size sits when it is shown whole across the screen."""
    scale = min(WIDTH / width, HEIGHT / height)
    w, h = min(_even(width * scale), WIDTH), min(_even(height * scale), HEIGHT)
    return ((WIDTH - w) // 2, (HEIGHT - h) // 2, w, h)


def between(start: Rect, end: Rect, done: float) -> Rect:
    """The box this far along a move from one box to another."""
    x, y, w, h = (a + (b - a) * done for a, b in zip(start, end, strict=True))
    return (round(x), round(y), _even(w), _even(h))


def cut(width: int, height: int, box: Rect) -> tuple[int, int]:
    """The middle part of a picture that has the shape of the box: its width and height."""
    shape = box[2] / box[3]
    if abs(width / height - shape) < NEARLY_SAME * shape:
        # A box rounded to whole points: nothing is cut off for that.
        return width, height
    if width / height > shape:
        return min(_even(height * shape), width), height
    return width, min(_even(width / shape), height)


@dataclass(frozen=True)
class Source:
    """A picture that moves: an avatar's recording or the photo."""

    number: int
    width: int
    height: int


@dataclass
class Layout:
    """The moves of one video: what ffmpeg starts with, and the commands that follow."""

    # Filter name -> its options at the start.
    start: dict[str, str] = field(default_factory=dict)
    # Time in seconds -> the commands sent then.
    commands: dict[float, list[str]] = field(default_factory=dict)

    def place(
        self, source: Source, box: Rect, at: float | None, frame: Rect | None = None
    ) -> None:
        """Put the source in the box: from the start (`at` None), or by commands at a time.

        `frame` is the card's box around an avatar, which its name sits in: the whole
        screen while the avatar is across it, whatever the shape of its picture. None for
        a picture without a name.
        """
        n = source.number
        crop_w, crop_h = cut(source.width, source.height, box)
        x, y, w, h = box
        values = {f"crop@c{n}": (("w", crop_w), ("h", crop_h)), f"scale@s{n}": (("w", w), ("h", h))}
        for layer in ("lo", "hi"):
            values[f"overlay@{layer}{n}"] = (("x", x), ("y", y))
        if frame is not None:
            _, left, top = SMALL_NAME
            values[f"overlay@small{n}"] = (("x", frame[0] + left), ("y", frame[1] + top))
            _, left_share, top_share = LARGE_NAME
            values[f"overlay@large{n}"] = (
                ("x", frame[0] + round(frame[2] * left_share)),
                ("y", frame[1] + round(frame[3] * top_share)),
            )
        for target, pairs in values.items():
            if at is None:
                self.start[target] = ":".join(f"{key}={value}" for key, value in pairs)
            else:
                self.commands.setdefault(at, []).extend(
                    f"{target} {key} {value}" for key, value in pairs
                )

    def move(
        self,
        source: Source,
        start: Rect,
        end: Rect,
        at: float,
        seconds: float,
        frames: tuple[Rect, Rect] | None = None,
    ) -> None:
        """Move the source from one box to another, a frame of the video at a time.
        `frames` are the card's boxes around an avatar at the start and the end."""
        steps = max(round(seconds * FPS), 1)
        for step in range(1, steps + 1):
            done = ease(step / steps)
            around = between(*frames, done) if frames else None
            self.place(
                source, between(start, end, done), round(at + (step - 1) / FPS, 3), around
            )

    def script(self) -> str:
        """The commands as ffmpeg's sendcmd reads them."""
        return "".join(
            f"{at:.3f} {', '.join(commands)};\n" for at, commands in sorted(self.commands.items())
        )


@dataclass(frozen=True)
class Turn:
    """From `at` on, this avatar (A or B) is the one across the picture."""

    at: float
    main: int


def _frame(seconds: float) -> float:
    """The time of the frame nearest to a time."""
    return round(max(seconds, 0.0) * FPS) / FPS


def turns(speakers: Sequence[tuple[int, float]]) -> list[Turn]:
    """When the picture changes hands, from who speaks from when: the first avatar is
    across it until someone else speaks, as on the card. No turn starts while the one
    before is still moving."""
    found: list[Turn] = []
    main, free = A, 0.0
    for track, start in speakers:
        if track == main:
            continue
        at = max(_frame(start - LEAD), free)
        found.append(Turn(at, track))
        main, free = track, at + GLIDE
    return found


def first_line(speakers: Sequence[tuple[int, float]]) -> float:
    """When the photo leaves the middle of the picture: as the first line is sent."""
    if not speakers:
        return PHOTO_INTRO
    return _frame(speakers[0][1] - LEAD)


def spans(found: Sequence[Turn], main: int, seconds: float) -> list[tuple[float, float]]:
    """The times from which this avatar is across the picture, until the next turn."""
    out: list[tuple[float, float]] = []
    current, since = A, 0.0
    for turn in [*found, Turn(seconds, -1)]:
        if current == main and turn.at > since:
            out.append((since, turn.at))
        current, since = turn.main, turn.at
    return out


def when(times: Sequence[tuple[float, float]]) -> str:
    """An ffmpeg expression that is true within the spans: from each start up to its end."""
    return "+".join(f"gte(t,{a:.3f})*lt(t,{b:.3f})" for a, b in times) or "0"


@dataclass(frozen=True)
class Composition:
    """What ffmpeg needs for one video, besides its inputs."""

    graph: str
    script: str


def compose(
    sizes: Sequence[tuple[int, int]],
    speakers: Sequence[tuple[int, float]],
    seconds: float,
    photo: tuple[int, int] | None,
    outline: bool,
    names: bool,
) -> Composition:
    """The filter graph and the commands for a video of this length.

    `sizes` are the two recordings' picture sizes and `speakers` who speaks from when.
    The inputs are, in order: the two recordings, the photo if any (`photo` is its size),
    with `outline` the inset's outline, and with `names` each avatar's name small and large.
    """
    layout = Layout()
    found = turns(speakers)
    avatars = [Source(number, *size) for number, size in enumerate(sizes)]
    across = [contain(source.width, source.height) for source in avatars]

    layout.place(avatars[A], across[A], None, FULL if names else None)
    layout.place(avatars[B], INSET, None, INSET if names else None)
    main = A
    for turn in found:
        if turn.main == main:
            continue
        grow, shrink = ((INSET, FULL), (FULL, INSET)) if names else (None, None)
        layout.move(avatars[turn.main], INSET, across[turn.main], turn.at, GLIDE, grow)
        layout.move(avatars[main], across[main], INSET, turn.at, GLIDE, shrink)
        main = turn.main

    b_across = when(spans(found, B, seconds))
    moving = when([(turn.at, turn.at + GLIDE) for turn in found])
    parts = [f"color=c=black:s={WIDTH}x{HEIGHT}:r={FPS}[base]"]
    for source in avatars:
        parts.append(_chain(layout, source, commanded=source.number == A))
    # Below: whoever is across the picture. Above: whoever is in the inset.
    parts += [
        f"[base][lo{A}]overlay@lo{A}={layout.start[f'overlay@lo{A}']}:enable='not({b_across})'[v0]",
        f"[v0][lo{B}]overlay@lo{B}={layout.start[f'overlay@lo{B}']}:enable='{b_across}'[v1]",
    ]
    last = "v1"
    inputs = 2
    intro = first_line(speakers)
    if photo is not None:
        picture = Source(inputs, *photo)
        inputs += 1
        layout.place(picture, contain(*photo), None)
        layout.move(picture, contain(*photo), PHOTO_INSET, intro, PHOTO_GLIDE)
        parts.append(_chain(layout, picture, commanded=False))
        n = picture.number
        parts.append(
            f"[{last}][lo{n}]overlay@lo{n}={layout.start[f'overlay@lo{n}']}"
            f":enable='gte(t,{intro:.3f})'[p0]"
        )
        last = "p0"
    parts += [
        f"[{last}][hi{A}]overlay@hi{A}={layout.start[f'overlay@hi{A}']}:enable='{b_across}'[v2]",
        f"[v2][hi{B}]overlay@hi{B}={layout.start[f'overlay@hi{B}']}:enable='not({b_across})'[v3]",
    ]
    last = "v3"
    if outline:
        marks = 2 if photo is not None else 1
        parts.append(
            f"[{inputs}:v]format=rgba,split={marks}"
            + "".join(f"[o{index}]" for index in range(marks))
        )
        inputs += 1
        # The inset's outline, while nothing is moving into or out of it.
        parts.append(
            f"[{last}][o0]overlay=x={INSET[0]}:y={INSET[1]}:enable='not({moving})'[v4]"
        )
        last = "v4"
        if photo is not None:
            parts.append(
                f"[{last}][o1]overlay=x={PHOTO_INSET[0]}:y={PHOTO_INSET[1]}"
                f":enable='gte(t,{intro + PHOTO_GLIDE:.3f})'[v5]"
            )
            last = "v5"
    if names:
        for source in avatars:
            n = source.number
            small_on = b_across if n == A else f"not({b_across})"
            large_on = f"not({b_across})" if n == A else b_across
            for kind, enabled in (("small", small_on), ("large", large_on)):
                parts.append(
                    f"[{last}][{inputs}:v]overlay@{kind}{n}={layout.start[f'overlay@{kind}{n}']}"
                    f":enable='{enabled}'[n{inputs}]"
                )
                last = f"n{inputs}"
                inputs += 1
    if photo is not None:
        # Across everything until the first line, names included.
        n = picture.number
        parts.append(
            f"[{last}][hi{n}]overlay@hi{n}={layout.start[f'overlay@hi{n}']}"
            f":enable='lt(t,{intro:.3f})'[p1]"
        )
        last = "p1"
    parts.append(f"[{last}]format=yuv420p[v]")
    parts.append("[0:a][1:a]amix=inputs=2:duration=longest:normalize=0,aresample=48000[a]")
    return Composition(";".join(parts), layout.script())


def _chain(layout: Layout, source: Source, commanded: bool) -> str:
    """One moving picture: cut to its box's shape, scaled to its size, for both layers."""
    n = source.number
    # The commands for every filter are read on the first avatar's way in.
    reader = "sendcmd=f=moves.txt," if commanded else ""
    return (
        f"[{n}:v]{reader}fps={FPS},crop@c{n}={layout.start[f'crop@c{n}']},"
        f"scale@s{n}={layout.start[f'scale@s{n}']},setsar=1,split=2[lo{n}][hi{n}]"
    )


# The pictures drawn here


def outline_png() -> bytes | None:
    """The inset's thin light outline, or None without Pillow."""
    try:
        from PIL import Image, ImageDraw  # noqa: PLC0415 - only when a video is made
    except ImportError:
        return None
    image = Image.new("RGBA", INSET[2:], (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle(
        (0, 0, INSET[2] - 1, INSET[3] - 1), outline=(255, 255, 255, 64), width=2
    )
    return _png(image)


def name_png(name: str, size: int) -> bytes | None:
    """An avatar's name as the card shows it: light letters on a dark pill. None when
    Pillow cannot draw letters of that size."""
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

        font = ImageFont.load_default(size)
    except (ImportError, OSError, TypeError):
        return None
    text = " ".join(name.split())[:40] or " "
    left, top, right, bottom = font.getbbox(text)
    # .name: padding 4px 10px, fully rounded.
    width, height = int(right - left) + 20, int(size * 1.3) + 8
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=height // 2, fill=(0, 0, 0, 140))
    draw.text((10, height // 2), text, font=font, fill=(255, 255, 255, 255), anchor="lm")
    return _png(image)


def _png(image: object) -> bytes:
    data = io.BytesIO()
    image.save(data, format="PNG")  # type: ignore[attr-defined]
    return data.getvalue()
