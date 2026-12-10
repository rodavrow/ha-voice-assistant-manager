# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recorded chat is laid out as the stage card showed it: the same boxes and moves."""

import re

import pytest

from custom_components.voice_assistant_manager import chat_compose as c
from custom_components.voice_assistant_manager.chat_compose import (
    FULL,
    INSET,
    PHOTO_INSET,
    Turn,
    compose,
    contain,
    cut,
    ease,
    first_line,
    spans,
    turns,
    when,
)

WIDE = (1280, 720)
TALL = (720, 1280)
# Jeeves (the first avatar) and Ada take turns.
SPEAKERS = [(0, 2.5), (1, 6.5), (0, 10.5), (1, 14.5)]


def commands(script: str) -> dict[float, dict[str, int]]:
    """A script as {time: {"filter option": value}}."""
    out: dict[float, dict[str, int]] = {}
    for line in script.splitlines():
        at, rest = line.rstrip(";").split(" ", 1)
        out[float(at)] = {
            " ".join(part.split()[:2]): int(part.split()[2]) for part in rest.split(", ")
        }
    return out


# The card's easing and boxes


def test_a_move_starts_and_ends_where_it_should_and_is_fastest_early():
    assert ease(0) == 0.0
    assert ease(1) == 1.0
    assert ease(-1) == 0.0
    assert ease(2) == 1.0
    # CSS "ease" is past four fifths of the way at half time.
    assert ease(0.5) == pytest.approx(0.8024, abs=0.001)
    assert [ease(i / 10) for i in range(11)] == sorted(ease(i / 10) for i in range(11))


@pytest.mark.parametrize(
    ("size", "box"),
    [
        (WIDE, (0, 0, 1280, 720)),
        ((1920, 1080), (0, 0, 1280, 720)),
        (TALL, (438, 0, 404, 720)),
        ((1000, 1000), (280, 0, 720, 720)),
        ((2000, 500), (0, 200, 1280, 320)),
    ],
)
def test_a_picture_across_the_screen_is_shown_whole_in_the_middle(size, box):
    assert contain(*size) == box


@pytest.mark.parametrize(
    ("size", "box", "part"),
    [
        # Wider than the inset: the sides are cut off.
        (WIDE, INSET, (1066, 720)),
        # Taller: the top and bottom are.
        (TALL, INSET, (720, 486)),
        # The same shape: all of it.
        (WIDE, FULL, WIDE),
    ],
)
def test_a_picture_is_cut_to_the_shape_of_its_box(size, box, part):
    assert cut(*size, box) == part


def test_a_box_part_way_through_a_move_has_even_sides():
    box = c.between(FULL, INSET, 0.5)

    assert box == (461, 238, 800, 468)
    assert c.between(FULL, INSET, 0) == FULL
    assert c.between(FULL, INSET, 1) == INSET


# Who is across the picture when


def test_the_first_avatar_is_across_the_picture_until_the_other_speaks():
    assert turns(SPEAKERS) == [Turn(6.16, 1), Turn(10.16, 0), Turn(14.16, 1)]


def test_the_picture_changes_hands_at_once_when_the_second_avatar_speaks_first():
    assert turns([(1, 3.0), (1, 6.0), (0, 9.0)]) == [Turn(2.64, 1), Turn(8.64, 0)]


def test_a_turn_never_starts_before_the_video_or_during_the_move_before():
    assert turns([(1, 0.1)]) == [Turn(0.0, 1)]
    assert turns([(1, 5.0), (0, 5.1)]) == [Turn(4.64, 1), Turn(4.64 + c.GLIDE, 0)]


def test_nobody_speaking_changes_nothing():
    assert turns([]) == []
    assert turns([(0, 1.0), (0, 5.0)]) == []


def test_each_avatar_is_across_the_picture_between_its_turns():
    found = turns(SPEAKERS)

    assert spans(found, 1, 20.0) == [(6.16, 10.16), (14.16, 20.0)]
    assert spans(found, 0, 20.0) == [(0.0, 6.16), (10.16, 14.16)]
    assert spans([], 1, 20.0) == []
    assert spans([Turn(0.0, 1)], 1, 20.0) == [(0.0, 20.0)]


def test_spans_become_an_expression_that_holds_from_each_start_up_to_its_end():
    assert when([(6.16, 10.16), (14.16, 20.0)]) == (
        "gte(t,6.160)*lt(t,10.160)+gte(t,14.160)*lt(t,20.000)"
    )
    assert when([]) == "0"


def test_the_photo_leaves_the_middle_as_the_first_line_is_sent():
    assert first_line(SPEAKERS) == 2.16
    assert first_line([(0, 0.1)]) == 0.0


def test_regression_a_photo_does_not_cover_a_video_without_known_lines():
    """Without a single line's time, the photo was across the picture to the end."""
    assert first_line([]) == c.PHOTO_INTRO

    made = compose([WIDE, WIDE], [], 60.0, (800, 600), outline=False, names=False)

    assert "enable='lt(t,5.000)'" in made.graph
    assert min(commands(made.script)) == 5.0


# The moves


def test_the_avatars_start_where_the_card_puts_them():
    made = compose([TALL, WIDE], SPEAKERS, 20.0, None, outline=False, names=False)

    # The first across the picture, whole; the second cut to the inset's shape.
    assert "crop@c0=w=720:h=1280,scale@s0=w=404:h=720" in made.graph
    assert "crop@c1=w=1066:h=720,scale@s1=w=320:h=216" in made.graph
    assert "overlay@lo0=x=438:y=0:" in made.graph
    assert "overlay@hi1=x=922:y=475:" in made.graph


def test_at_a_turn_both_avatars_glide_into_each_others_place():
    made = compose([WIDE, WIDE], SPEAKERS, 20.0, None, outline=False, names=False)
    sent = commands(made.script)

    glide = sorted(at for at in sent if 6.16 <= at < 6.6)
    # One step for every frame of the card's 0.35 s.
    assert glide == [pytest.approx(6.16 + i / 25) for i in range(9)]
    last = sent[glide[-1]]
    assert (last["scale@s1 w"], last["scale@s1 h"]) == (1280, 720)
    assert (last["overlay@lo1 x"], last["overlay@lo1 y"]) == (0, 0)
    assert (last["scale@s0 w"], last["scale@s0 h"]) == (320, 216)
    assert (last["overlay@hi0 x"], last["overlay@hi0 y"]) == (922, 475)
    assert (last["crop@c0 w"], last["crop@c0 h"]) == (1066, 720)
    # On the way the boxes only shrink, or only grow.
    widths = [sent[at]["scale@s0 w"] for at in glide]
    assert widths == sorted(widths, reverse=True)
    assert 320 < widths[0] < 1280


def test_every_command_names_a_filter_the_graph_has():
    made = compose([TALL, WIDE], SPEAKERS, 20.0, (800, 600), outline=True, names=True)

    named = set(re.findall(r"(?:crop|scale|overlay)@\w+", made.graph))
    sent = {key.split()[0] for values in commands(made.script).values() for key in values}

    assert sent <= named
    assert "sendcmd=f=moves.txt" in made.graph


def test_whoever_is_in_the_inset_is_drawn_above_whoever_is_across_the_picture():
    made = compose([WIDE, WIDE], SPEAKERS, 20.0, None, outline=False, names=False)

    second = when(spans(turns(SPEAKERS), 1, 20.0))
    order = [made.graph.index(f"overlay@{name}") for name in ("lo0", "lo1", "hi0", "hi1")]
    assert order == sorted(order)
    assert f"overlay@lo0=x=0:y=0:enable='not({second})'" in made.graph
    assert f"overlay@lo1=x=922:y=475:enable='{second}'" in made.graph
    assert f"overlay@hi0=x=0:y=0:enable='{second}'" in made.graph
    assert f"overlay@hi1=x=922:y=475:enable='not({second})'" in made.graph


def test_the_photo_is_across_everything_until_the_first_line_then_glides_to_its_inset():
    made = compose([WIDE, WIDE], SPEAKERS, 20.0, (800, 600), outline=True, names=True)
    sent = commands(made.script)

    # Above the names until the first line, below the insets afterwards.
    assert made.graph.index("overlay@hi2") > made.graph.index("overlay@large1")
    assert made.graph.index("overlay@lo2") < made.graph.index("overlay@hi0")
    assert "overlay@hi2=x=160:y=0:enable='lt(t,2.160)'" in made.graph
    assert "overlay@lo2=x=160:y=0:enable='gte(t,2.160)'" in made.graph
    glide = sorted(at for at in sent if "scale@s2 w" in sent[at])
    # 0.6 s, a step per frame.
    assert len(glide) == 15
    assert glide[0] == 2.16
    last = sent[glide[-1]]
    assert (last["overlay@lo2 x"], last["overlay@lo2 y"]) == PHOTO_INSET[:2]
    assert (last["scale@s2 w"], last["scale@s2 h"]) == PHOTO_INSET[2:]


def test_the_insets_outline_is_shown_while_nothing_moves_through_it():
    made = compose([WIDE, WIDE], [(1, 6.5)], 20.0, (800, 600), outline=True, names=False)

    assert "overlay=x=922:y=475:enable='not(gte(t,6.160)*lt(t,6.510))'" in made.graph
    # The photo's own, once the photo has arrived: 6.16 s and its 0.6 s.
    assert "overlay=x=922:y=238:enable='gte(t,6.760)'" in made.graph
    assert "[3:v]format=rgba,split=2[o0][o1]" in made.graph


def test_each_avatar_carries_its_name_small_in_the_inset_and_large_across_the_picture():
    made = compose([TALL, WIDE], SPEAKERS, 20.0, None, outline=True, names=True)
    sent = commands(made.script)

    second = when(spans(turns(SPEAKERS), 1, 20.0))
    # Across the picture the name sits in the screen's corner, whatever the picture's shape.
    assert f"[3:v]overlay@small0=x=12:y=10:enable='{second}'" in made.graph
    assert f"[4:v]overlay@large0=x=38:y=29:enable='not({second})'" in made.graph
    assert f"[5:v]overlay@small1=x=934:y=485:enable='not({second})'" in made.graph
    assert f"[6:v]overlay@large1=x=932:y=484:enable='{second}'" in made.graph
    # And goes along with a move.
    arrived = sent[max(at for at in sent if at < 6.6)]
    assert (arrived["overlay@small0 x"], arrived["overlay@small0 y"]) == (934, 485)
    assert (arrived["overlay@large1 x"], arrived["overlay@large1 y"]) == (38, 29)


def test_without_names_no_name_is_placed_or_moved():
    made = compose([WIDE, WIDE], SPEAKERS, 20.0, None, outline=False, names=False)

    assert "small" not in made.graph + made.script
    assert "large" not in made.graph + made.script
    assert "format=rgba" not in made.graph


def test_a_video_in_which_nobody_speaks_has_no_moves():
    made = compose([WIDE, WIDE], [], 10.0, None, outline=False, names=False)

    assert made.script == ""
    assert "enable='not(0)'" in made.graph


def test_the_sound_of_both_avatars_is_mixed():
    made = compose([WIDE, WIDE], SPEAKERS, 20.0, None, outline=False, names=False)

    assert "[0:a][1:a]amix=inputs=2:duration=longest:normalize=0" in made.graph


# The pictures drawn


def test_a_name_is_drawn_as_a_pill_that_fits_it():
    from io import BytesIO  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    short, long = c.name_png("Ada", 18), c.name_png("Ada  Lovelace\n" * 9, 18)

    assert short is not None and long is not None
    with Image.open(BytesIO(short)) as a, Image.open(BytesIO(long)) as b:
        assert a.mode == "RGBA"
        assert a.height == b.height == 31
        assert a.width < b.width < 600
        # Clear at the corner, dark behind the letters.
        assert a.getpixel((0, 0))[3] == 0
        assert a.getpixel((a.width // 2, 2))[3] == 140


def test_a_name_of_nothing_is_still_drawn():
    assert c.name_png("  ", 26) is not None
