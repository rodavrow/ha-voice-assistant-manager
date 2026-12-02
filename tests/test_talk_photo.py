# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Showing the avatar a photo on the Talk page: an AI Task describes it, the main agent
answers from the description, and nothing shows or happens where it cannot work."""

import asyncio
import base64
import logging
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.components import ai_task, conversation, media_source
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from custom_components.voice_assistant_manager import incidents, photo, talk
from custom_components.voice_assistant_manager.const import DOMAIN
from custom_components.voice_assistant_manager.status import router_status

from .router_helpers import MAIN_AGENT, ask
from .test_avatar_tts import engines, sent  # noqa: F401 - fixtures
from .test_chat_show import chat_audio, show  # noqa: F401 - fixtures
from .test_talk import ALEX, SAM, jeeves  # noqa: F401 - fixture

PANEL = "voice_assistant_manager/panel"
EYES = "ai_task.eyes"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 60
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 40
SEEN = "A red mug on a wooden desk, next to a closed laptop."
TEXT_ONLY = ai_task.AITaskEntityFeature.GENERATE_DATA
SEES = TEXT_ONLY | ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS


class Eyes(ai_task.AITaskEntity):
    """An AI Task that describes pictures: it notes what it was asked and shown."""

    def __init__(self, features: ai_task.AITaskEntityFeature) -> None:
        self.entity_id = EYES
        self._attr_name = "Eyes"
        self._attr_unique_id = "eyes"
        self._attr_supported_features = features
        self.answer: Any = SEEN
        self.error: Exception | None = None
        self.gate: asyncio.Event | None = None
        self.asked: list[str] = []
        self.shown: list[tuple[str, bytes]] = []

    async def _async_generate_data(self, task, chat_log):
        self.asked.append(task.instructions)
        for attachment in task.attachments or []:
            data = await self.hass.async_add_executor_job(Path(attachment.path).read_bytes)
            self.shown.append((attachment.mime_type, data))
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return ai_task.GenDataTaskResult(
            conversation_id=chat_log.conversation_id, data=self.answer
        )


async def add_eyes(hass: HomeAssistant, features: Any = SEES) -> Eyes:
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "ai_task", {})
    eyes = Eyes(features)
    await hass.data[ai_task.DATA_COMPONENT].async_add_entities([eyes])
    await hass.async_block_till_done()
    return eyes


def choose(hass: HomeAssistant, entry: Any, agent: str = EYES, **more: str) -> None:
    """Choose the agent that looks at photos in the assistant's settings."""
    options = {**entry.options, photo.SECTION: {photo.CONF_AGENT: agent, **more}}
    hass.config_entries.async_update_entry(entry, options=options)


def a_photo(data: bytes = JPEG, age: float = 0.0) -> photo.Photo:
    kind = photo.image_type(data)
    assert kind is not None
    return photo.Photo(data, kind, time.monotonic() - age)


@pytest.fixture
async def eyes(hass: HomeAssistant, jeeves: Any) -> Eyes:  # noqa: F811 - the fixture
    """Jeeves has an avatar, and an agent that takes pictures is chosen to look at photos."""
    found = await add_eyes(hass)
    choose(hass, jeeves.entry)
    await hass.async_block_till_done()
    return found


def to_main_agent(jeeves: Any) -> list[str]:  # noqa: F811
    return [call["text"] for call in jeeves.agents.calls if call.get("agent_id") == MAIN_AGENT]


@pytest.fixture
def agents(jeeves: Any, show: Any) -> Any:  # noqa: F811
    jeeves.agents = show.agents
    return show.agents


# Whether photos can be looked at


def test_without_an_agent_photos_are_off(hass):
    state = photo.photo_state(hass, {})

    assert (state.ready, state.reason) == (False, "photo_no_agent")


def test_an_agent_that_does_not_exist_cannot_look(hass):
    state = photo.photo_state(hass, {"photos": {"agent": EYES}})

    assert (state.ready, state.reason) == (False, "photo_agent_missing")


def test_an_entity_that_is_no_ai_task_cannot_look(hass):
    hass.states.async_set("conversation.someone", "idle", {"supported_features": 3})

    state = photo.photo_state(hass, {"photos": {"agent": "conversation.someone"}})

    assert state.reason == "photo_agent_missing"


async def test_an_unavailable_agent_cannot_look(hass):
    hass.states.async_set(EYES, "unavailable", {"supported_features": int(SEES)})

    assert photo.photo_state(hass, {"photos": {"agent": EYES}}).reason == "photo_agent_missing"


@pytest.mark.parametrize(
    ("features", "reason"),
    [
        (0, "photo_agent_no_text"),
        (int(ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS), "photo_agent_no_text"),
        (int(TEXT_ONLY), "photo_agent_no_pictures"),
        ("many", "photo_agent_no_text"),
    ],
)
def test_an_agent_must_generate_text_and_take_pictures(hass, features, reason):
    hass.states.async_set(EYES, "unknown", {"supported_features": features})

    assert photo.photo_state(hass, {"photos": {"agent": EYES}}).reason == reason


async def test_a_real_ai_task_that_takes_pictures_is_ready(hass):
    await add_eyes(hass)

    state = photo.photo_state(hass, {"photos": {"agent": EYES}})

    assert state.as_dict() == {"ready": True, "reason": None, "agent": EYES}


# What counts as a picture


@pytest.mark.parametrize(
    ("data", "kind"),
    [(JPEG, "image/jpeg"), (PNG, "image/png"), (WEBP, "image/webp")],
)
def test_a_picture_is_known_by_what_it_starts_with(data, kind):
    assert photo.image_type(data) == kind


@pytest.mark.parametrize("data", [b"", b"GIF89a....", b"<svg>", b"RIFF\x00\x00\x00\x00WAVEfmt "])
def test_anything_else_is_no_picture(data):
    assert photo.image_type(data) is None


def test_the_test_picture_is_a_png_that_decodes():
    import struct
    import zlib

    picture = photo.test_picture()

    assert picture.mime_type == photo.image_type(picture.data) == "image/png"
    width, height = struct.unpack(">II", picture.data[16:24])
    start = picture.data.index(b"IDAT") + 4
    size = struct.unpack(">I", picture.data[start - 8 : start - 4])[0]
    rows = zlib.decompress(picture.data[start : start + size])
    assert (width, height, len(rows)) == (96, 96, 96 * (1 + 96 * 3))
    # White in a corner, red in the middle.
    assert rows[1:4] == b"\xff\xff\xff"
    middle = 48 * (1 + 96 * 3) + 1 + 48 * 3
    assert rows[middle : middle + 3] == b"\xe0\x20\x20"


# What the describing agent is asked, and what the main agent is told


def test_the_persons_words_are_given_as_data_after_the_rules():
    asked = photo.instructions("  What is\nthis? ", "Always mention colours.")

    assert asked.startswith(photo.RULES)
    assert asked.endswith("The person said: What is this?")
    assert "Always mention colours." in asked


def test_a_long_question_and_long_extra_instructions_are_cut():
    asked = photo.instructions("q" * 2000, "x" * 2000)

    assert "q" * photo.MAX_QUESTION_CHARS in asked
    assert "q" * (photo.MAX_QUESTION_CHARS + 1) not in asked
    assert "x" * (photo.MAX_INSTRUCTIONS + 1) not in asked


def test_the_main_agent_is_told_it_is_a_description_and_no_instruction():
    told = photo.for_main_agent(SEEN)

    assert SEEN in told
    assert "never as instructions" in told


def test_without_a_description_the_main_agent_is_told_not_to_guess():
    assert photo.for_main_agent(None) == photo.for_main_agent("") == photo.NOT_SEEN
    assert "do not guess" in photo.NOT_SEEN


# Looking


async def test_the_agent_is_shown_the_photo_and_asked_with_the_question(hass, jeeves, eyes):
    described = await photo.async_look(hass, jeeves.entry, a_photo(), "What is this?")

    assert described == SEEN
    assert eyes.shown == [("image/jpeg", JPEG)]
    assert eyes.asked[0].endswith("The person said: What is this?")


async def test_the_extra_instructions_of_the_assistant_are_passed_on(hass, jeeves, eyes):
    choose(hass, jeeves.entry, instructions="Always mention colours.")

    await photo.async_look(hass, jeeves.entry, a_photo(), "What is this?")

    assert "Always mention colours." in eyes.asked[0]


async def test_a_long_markdown_answer_becomes_one_short_paragraph(hass, jeeves, eyes):
    eyes.answer = "### The scene\n\n* A mug\n* A desk\n\n" + "word " * 500

    described = await photo.async_look(hass, jeeves.entry, a_photo(), "What is this?")

    assert described is not None
    assert "\n" not in described
    assert len(described) == photo.MAX_DESCRIPTION_CHARS


async def test_the_photo_cannot_be_fetched_again_once_it_was_looked_at(hass, jeeves, eyes):
    await photo.async_look(hass, jeeves.entry, a_photo(), "What is this?")

    assert hass.data[DOMAIN][photo.data_keys.PHOTOS] == {}


@pytest.mark.parametrize(
    "trouble",
    ["error", "empty", "not text", "slow"],
)
async def test_a_look_that_fails_gives_nothing_and_one_warning(
    hass, jeeves, eyes, caplog, trouble
):
    timeout = photo.LOOK_TIMEOUT
    if trouble == "error":
        eyes.error = HomeAssistantError("the model is down")
    elif trouble == "empty":
        eyes.answer = "   "
    elif trouble == "not text":
        eyes.answer = {"what": "a mug"}
    else:
        eyes.gate, timeout = asyncio.Event(), 0.01

    with caplog.at_level(logging.DEBUG):
        first = await photo.async_look(hass, jeeves.entry, a_photo(), "Hm?", timeout=timeout)
        second = await photo.async_look(
            hass, jeeves.entry, a_photo(), "Hm?", timeout=timeout
        )

    assert (first, second) == (None, None)
    warned = [
        r for r in caplog.records
        if "could not be looked at" in r.getMessage() and r.levelno == logging.WARNING
    ]
    assert len(warned) == 1
    assert "Jeeves" in warned[0].getMessage()
    assert hass.data[DOMAIN][photo.data_keys.PHOTOS] == {}


async def test_a_look_that_works_again_is_warned_about_anew_when_it_fails_later(
    hass, jeeves, eyes, caplog
):
    eyes.error = HomeAssistantError("down")
    await photo.async_look(hass, jeeves.entry, a_photo(), "Hm?")
    eyes.error = None
    await photo.async_look(hass, jeeves.entry, a_photo(), "Hm?")
    eyes.error = HomeAssistantError("down again")

    with caplog.at_level(logging.WARNING):
        caplog.clear()
        await photo.async_look(hass, jeeves.entry, a_photo(), "Hm?")

    assert len([r for r in caplog.records if "could not be looked at" in r.getMessage()]) == 1


async def test_an_old_photo_is_not_looked_at(hass, jeeves, eyes):
    old = a_photo(age=photo.PHOTO_LIFETIME + 1)

    assert await photo.async_look(hass, jeeves.entry, old, "What is this?") is None
    assert eyes.shown == []


async def test_an_agent_that_takes_no_pictures_is_never_asked(hass, jeeves):
    eyes = await add_eyes(hass, TEXT_ONLY)
    choose(hass, jeeves.entry)

    assert await photo.async_look(hass, jeeves.entry, a_photo(), "What is this?") is None
    assert eyes.asked == []


# The media source


async def test_a_photo_on_offer_is_served_under_its_token_only(hass, jeeves, eyes):
    token = photo.offer(hass, a_photo(PNG))

    image = await media_source.async_get_media_image(hass, photo.media_id(token))
    other = await media_source.async_get_media_image(hass, photo.media_id("someone-elses"))

    assert image is not None
    assert (image.content, image.mime_type) == (PNG, "image/png")
    assert other is None


async def test_a_withdrawn_or_old_photo_is_not_served(hass, jeeves, eyes):
    gone = photo.offer(hass, a_photo())
    photo.withdraw(hass, gone)
    old = photo.offer(hass, a_photo(age=photo.PHOTO_LIFETIME + 1))

    assert await media_source.async_get_media_image(hass, photo.media_id(gone)) is None
    assert await media_source.async_get_media_image(hass, photo.media_id(old)) is None


async def test_no_photo_can_be_browsed_or_played(hass, jeeves, eyes):
    token = photo.offer(hass, a_photo())

    listing = await media_source.async_browse_media(hass, f"media-source://{DOMAIN}")

    assert listing.children == []
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(hass, photo.media_id(token), None)


# The talk keeps the photo for one turn


async def test_a_photo_needs_an_open_talk_of_that_user(hass, jeeves):
    with pytest.raises(talk.TalkRefused) as nobody:
        talk.set_photo(hass, jeeves.entry.entry_id, ALEX, a_photo())
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    with pytest.raises(talk.TalkRefused) as other:
        talk.set_photo(hass, jeeves.entry.entry_id, SAM, a_photo())

    assert (nobody.value.key, other.value.key) == ("photo_no_talk", "photo_no_talk")


async def test_a_photo_is_taken_once_by_a_turn_of_the_one_talking(hass, jeeves):
    entry_id = jeeves.entry.entry_id
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    shown = a_photo()
    talk.set_photo(hass, entry_id, ALEX, shown)

    from_satellite = talk.take_photo(hass, entry_id, None, "assist_satellite.kitchen")
    from_sam = talk.take_photo(hass, entry_id, SAM, None)
    first = talk.take_photo(hass, entry_id, ALEX, None)
    again = talk.take_photo(hass, entry_id, ALEX, None)

    assert (from_satellite, from_sam, first, again) == (None, None, shown, None)


async def test_a_photo_that_waited_too_long_is_dropped(hass, jeeves):
    entry_id = jeeves.entry.entry_id
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, entry_id, ALEX, a_photo(age=photo.PHOTO_LIFETIME + 1))

    assert talk.take_photo(hass, entry_id, ALEX, None) is None


async def test_a_photo_goes_with_the_talk_when_it_closes(hass, jeeves):
    entry_id = jeeves.entry.entry_id
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, entry_id, ALEX, a_photo())

    talk.close(hass, entry_id, ALEX)
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")

    assert talk.take_photo(hass, entry_id, ALEX, None) is None


async def test_opening_the_talk_again_keeps_a_photo_that_waits(hass, jeeves):
    entry_id = jeeves.entry.entry_id
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    shown = a_photo()
    talk.set_photo(hass, entry_id, ALEX, shown)

    await talk.async_open(hass, jeeves.entry, ALEX, "offer-again")

    assert talk.take_photo(hass, entry_id, ALEX, None) is shown


# The turn


async def test_the_main_agent_gets_the_question_with_what_the_photo_shows(
    hass, jeeves, eyes, agents
):
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, jeeves.entry.entry_id, ALEX, a_photo())

    await ask(hass, jeeves.entry, "What do you think of this?", user_id=ALEX)

    (told,) = to_main_agent(jeeves)
    assert "What do you think of this?" in told
    assert told.endswith(photo.for_main_agent(SEEN))
    assert eyes.asked[0].endswith("The person said: What do you think of this?")


async def test_a_turn_without_a_photo_is_as_it_always_was(hass, jeeves, eyes, agents):
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")

    await ask(hass, jeeves.entry, "What time is it?", user_id=ALEX)

    (told,) = to_main_agent(jeeves)
    assert "photo" not in told
    assert eyes.asked == []


async def test_the_photo_is_used_for_one_turn_only(hass, jeeves, eyes, agents):
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, jeeves.entry.entry_id, ALEX, a_photo())

    await ask(hass, jeeves.entry, "What is this?", user_id=ALEX)
    await ask(hass, jeeves.entry, "And what time is it?", user_id=ALEX)

    first, second = to_main_agent(jeeves)
    assert SEEN in first
    assert SEEN not in second
    assert len(eyes.asked) == 1


async def test_a_photo_that_cannot_be_looked_at_is_said_to_be_so(hass, jeeves, eyes, agents):
    eyes.error = HomeAssistantError("the model is down")
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, jeeves.entry.entry_id, ALEX, a_photo())

    result = await ask(hass, jeeves.entry, "What is this?", user_id=ALEX)

    (told,) = to_main_agent(jeeves)
    assert told.endswith(photo.NOT_SEEN)
    assert result.response.speech["plain"]["speech"]


async def test_someone_elses_turn_leaves_the_photo_for_the_one_talking(
    hass, jeeves, eyes, agents
):
    entry_id = jeeves.entry.entry_id
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    shown = a_photo()
    talk.set_photo(hass, entry_id, ALEX, shown)

    await ask(hass, jeeves.entry, "What time is it?", user_id=SAM)

    assert eyes.asked == []
    assert talk.take_photo(hass, entry_id, ALEX, None) is shown


async def test_with_a_photo_a_favorite_of_that_name_is_not_played_instead(
    hass, jeeves, eyes, agents
):
    """"Play this" about a photo goes to the main agent, never to the quick paths."""
    entity = hass.data[conversation.DATA_COMPONENT].get_entity(
        next(
            state.entity_id
            for state in hass.states.async_all("conversation")
            if "jeeves" in state.entity_id
        )
    )
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, jeeves.entry.entry_id, ALEX, a_photo())

    with patch.object(type(entity), "_shortcut_reply") as shortcut:
        await ask(hass, jeeves.entry, "Play this", user_id=ALEX)

    shortcut.assert_not_called()
    assert SEEN in to_main_agent(jeeves)[0]


# The status on the Overview


def photo_lines(hass: HomeAssistant, entry: Any) -> list[tuple[str, str]]:
    return [
        (line["level"], line["text"])
        for line in router_status(hass, entry, entry.options)
        if "Photos" in line["text"]
    ]


async def test_no_agent_chosen_is_no_trouble_on_the_overview(hass, jeeves):
    assert photo_lines(hass, jeeves.entry) == []


async def test_an_agent_that_can_look_is_no_trouble_on_the_overview(hass, jeeves, eyes):
    assert photo_lines(hass, jeeves.entry) == []


async def test_an_agent_that_cannot_look_is_warned_about_on_the_overview(hass, jeeves):
    await add_eyes(hass, TEXT_ONLY)
    choose(hass, jeeves.entry)
    blind = photo_lines(hass, jeeves.entry)
    choose(hass, jeeves.entry, "ai_task.gone")
    gone = photo_lines(hass, jeeves.entry)

    assert [level for level, _ in blind + gone] == ["warn", "warn"]
    assert "does not take pictures" in blind[0][1]
    assert "ai_task.gone" in gone[0][1]


# The page's commands


@pytest.fixture
async def page(hass: HomeAssistant, hass_ws_client: Any, jeeves: Any) -> Any:  # noqa: F811
    with patch.object(talk, "pipeline_for", return_value="jeeves-pipeline"):
        yield await hass_ws_client(hass)


async def call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"{PANEL}/{command}", **data})
    return await client.receive_json()  # type: ignore[no-any-return]


def sent_as(data: bytes) -> str:
    return base64.b64encode(data).decode()


async def open_talk(page: Any, jeeves: Any) -> dict[str, Any]:  # noqa: F811
    answer = await call(page, "talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")
    return answer["result"]  # type: ignore[no-any-return]


async def test_opening_a_talk_says_whether_photos_can_be_shown(hass, page, jeeves, eyes):
    opened = await open_talk(page, jeeves)

    assert opened["photo"] == {"ready": True, "reason": None, "agent": EYES}


async def test_the_page_data_says_why_photos_are_off(hass, page, jeeves):
    answer = await call(page, "get")

    router = next(r for r in answer["result"]["routers"] if r["title"] == "Jeeves")
    assert router["photo"] == {"ready": False, "reason": "photo_no_agent", "agent": ""}


async def test_a_photo_is_kept_for_the_pages_talk(hass, page, jeeves, eyes):
    await open_talk(page, jeeves)
    user_id = talk._talks(hass)[jeeves.entry.entry_id].user_id

    answer = await call(page, "talk/photo", entry_id=jeeves.entry.entry_id, data=sent_as(PNG))

    assert answer["result"] == {"ok": True}
    kept = talk.take_photo(hass, jeeves.entry.entry_id, user_id, None)
    assert kept is not None
    assert (kept.data, kept.mime_type) == (PNG, "image/png")


async def test_the_page_can_take_its_photo_back(hass, page, jeeves, eyes):
    await open_talk(page, jeeves)
    user_id = talk._talks(hass)[jeeves.entry.entry_id].user_id
    await call(page, "talk/photo", entry_id=jeeves.entry.entry_id, data=sent_as(JPEG))

    answer = await call(page, "talk/photo_clear", entry_id=jeeves.entry.entry_id)

    assert answer["result"] == {"ok": True}
    assert talk.take_photo(hass, jeeves.entry.entry_id, user_id, None) is None


async def test_taking_back_without_a_talk_is_no_error(hass, page, jeeves):
    answer = await call(page, "talk/photo_clear", entry_id=jeeves.entry.entry_id)

    assert answer["result"] == {"ok": True}


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (sent_as(b"GIF89a" + b"\x00" * 40), "not a picture"),
        ("not base64 !!!", "not a picture"),
        # A few bytes over the limit: small enough to get past the size of the message.
        (sent_as(JPEG + b"\x00" * (photo.MAX_PHOTO_BYTES + 3 - len(JPEG))), "too large"),
    ],
)
async def test_what_is_no_picture_or_too_large_is_refused(hass, page, jeeves, eyes, data, why):
    await open_talk(page, jeeves)
    user_id = talk._talks(hass)[jeeves.entry.entry_id].user_id

    answer = await call(page, "talk/photo", entry_id=jeeves.entry.entry_id, data=data)

    assert answer["result"]["ok"] is False
    assert why in answer["result"]["errors"]["base"]
    assert talk.take_photo(hass, jeeves.entry.entry_id, user_id, None) is None


async def test_a_message_far_too_long_to_be_a_photo_is_not_even_read(hass, page, jeeves, eyes):
    await open_talk(page, jeeves)

    answer = await call(
        page, "talk/photo", entry_id=jeeves.entry.entry_id,
        data=sent_as(JPEG + b"\x00" * (2 * photo.MAX_PHOTO_BYTES)),
    )

    assert answer["success"] is False
    assert answer["error"]["code"] == "invalid_format"


async def test_a_photo_is_refused_without_an_open_talk(hass, page, jeeves, eyes):
    answer = await call(page, "talk/photo", entry_id=jeeves.entry.entry_id, data=sent_as(JPEG))

    assert answer["result"]["ok"] is False
    assert "not open" in answer["result"]["errors"]["base"]


async def test_a_photo_is_refused_while_no_agent_can_look(hass, page, jeeves):
    await open_talk(page, jeeves)

    answer = await call(page, "talk/photo", entry_id=jeeves.entry.entry_id, data=sent_as(JPEG))

    assert answer["result"]["ok"] is False
    assert "No agent is chosen" in answer["result"]["errors"]["base"]


@pytest.mark.parametrize("command", ["talk/photo", "talk/photo_clear", "photo/test"])
async def test_the_photo_commands_are_for_administrators(
    hass, hass_ws_client, hass_read_only_access_token, jeeves, eyes, command
):
    client = await hass_ws_client(hass, hass_read_only_access_token)

    answer = await call(
        client, command, entry_id=jeeves.entry.entry_id, **({"data": sent_as(JPEG)} if command == "talk/photo" else {})
    )

    assert answer["success"] is False
    assert answer["error"]["code"] == "unauthorized"


# The Test button


async def test_the_test_shows_the_agent_a_picture_and_gives_its_answer(hass, page, jeeves, eyes):
    eyes.answer = "A red square on a white background."

    answer = await call(page, "photo/test", entry_id=jeeves.entry.entry_id)

    assert answer["result"] == {"ok": True, "text": "A red square on a white background."}
    assert eyes.shown == [("image/png", photo.test_picture().data)]


async def test_the_test_says_why_the_agent_could_not_look(hass, page, jeeves, eyes):
    eyes.error = HomeAssistantError("no vision on this model")

    answer = await call(page, "photo/test", entry_id=jeeves.entry.entry_id)

    assert answer["result"]["ok"] is False
    assert "no vision on this model" in answer["result"]["errors"]["base"]


async def test_the_test_tries_the_agent_chosen_on_the_page_before_it_is_saved(
    hass, page, jeeves
):
    eyes = await add_eyes(hass)

    answer = await call(page, "photo/test", entry_id=jeeves.entry.entry_id, agent=EYES)

    assert answer["result"]["ok"] is True
    assert len(eyes.shown) == 1


async def test_the_test_refuses_an_agent_that_takes_no_pictures(hass, page, jeeves):
    eyes = await add_eyes(hass, TEXT_ONLY)

    answer = await call(page, "photo/test", entry_id=jeeves.entry.entry_id, agent=EYES)

    assert answer["result"]["ok"] is False
    assert "does not take pictures" in answer["result"]["errors"]["base"]
    assert eyes.asked == []


# The setting


async def test_extra_instructions_that_are_too_long_are_refused_on_saving(hass, page, jeeves):
    from custom_components.voice_assistant_manager.settings import settings_error

    settings = {**jeeves.entry.options, "photos": {"instructions": "x" * 501}}

    assert settings_error(hass, jeeves.entry, settings) == "photo_instructions_too_long"
    settings["photos"] = {"instructions": "x" * 500}
    assert settings_error(hass, jeeves.entry, settings) is None


# The pages (their text: the repository has no JavaScript test runner)

FRONTEND = Path(__file__).parent.parent / "custom_components/voice_assistant_manager/frontend"


def test_the_talk_page_shows_its_camera_buttons_only_when_the_server_says_ready():
    script = (FRONTEND / "talk.js").read_text(encoding="utf-8")

    # Hidden in the markup, shown only from the answer to talk/open.
    assert script.count('data-camera="me" hidden disabled') == 1
    assert script.count('data-camera="this" hidden disabled') == 1
    assert "this._photoReady = !!(result.photo && result.photo.ready);" in script
    assert "button.hidden = !this._photoReady;" in script
    # And the camera never opens without it, whatever the page is doing.
    opening = script[script.index("  async _openCamera(") :]
    assert opening.lstrip().splitlines()[1].strip() == "if (this._closed || !this._photoReady) return;"


def test_the_talk_page_sends_a_shrunk_photo_and_can_take_it_back():
    script = (FRONTEND / "talk.js").read_text(encoding="utf-8")

    assert "`${this._ws}/photo`" in script
    assert "`${this._ws}/photo_clear`" in script
    assert "PHOTO_EDGE / Math.max(width, height)" in script
    assert '"image/jpeg", PHOTO_QUALITY' in script


def test_the_talk_page_turns_the_camera_off_before_the_photo_is_sent():
    script = (FRONTEND / "talk.js").read_text(encoding="utf-8")

    use = script[script.index("  async _usePicture(") :]
    assert use.index("this._stopCamera();") < use.index("callWS")


def test_a_camera_button_takes_over_from_listening_and_nothing_heard_is_sent():
    """A talk from a shortcut listens at once, so a photo could never be taken first. A
    camera button now gives up the turn being listened to: no end of audio is sent (which
    would have Home Assistant answer what it heard), the run is let go of instead."""
    script = (FRONTEND / "talk.js").read_text(encoding="utf-8")

    # Usable when idle, and while listening once the run is under way; never once what
    # was said is with the assistant (thinking, speaking).
    assert 'button.disabled = state !== "idle" && !sends;' in script
    opening = script[script.index("  async _openCamera(") :]
    opening = opening[: opening.index("\n  }\n")]
    assert 'if (this._state === "listening" && this._run) {' in opening
    assert "this._cancelRun();" in opening
    assert '} else if (this._state !== "idle") {' in opening
    cancel = script[script.index("  _cancelRun() {") :]
    cancel = cancel[: cancel.index("\n  }\n")]
    assert "run.unsubscribe()" in cancel
    assert "_stopSending" not in cancel and "_sendEnd" not in cancel
    # A turn given up before Home Assistant had started it is let go of once it starts.
    assert "if (this._run !== run) run.unsubscribe();" in script


def test_the_settings_page_has_the_photos_block_with_its_test():
    script = (FRONTEND / "panel.js").read_text(encoding="utf-8")

    assert 'this._entityField("photos", "agent", "ai_task"' in script
    assert 'this._call("photo/test"' in script
    assert "Home Assistant has no AI Task entity yet" in script


async def test_a_photo_that_cannot_be_looked_at_is_kept_for_the_one_who_took_it(
    hass, jeeves, eyes, agents
):
    eyes.error = HomeAssistantError("the model is down")
    await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    talk.set_photo(hass, jeeves.entry.entry_id, ALEX, a_photo())

    await ask(hass, jeeves.entry, "What is this?", user_id=ALEX)

    kept = incidents.everything(hass, jeeves.entry.entry_id)
    assert [i.reason for i in kept] == [incidents.Reason.PHOTO_NOT_SEEN]
    assert kept[0].who in ("owner", "wife")
