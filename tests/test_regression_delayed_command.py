# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regression: a command a person set for later is done when its time comes.

"Turn off the kitchen light in 5 minutes" is a built-in command: Home Assistant keeps it in
a timer and, when that ends, sends "turn off the kitchen light" to the assistant again from
the same device. Nobody speaks then, so there was no voice match, and the assistant refused
its own person's command after telling them "Command will be executed in 5 minutes".
"""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed, async_mock_service

from custom_components.voice_assistant_manager import delayed

from .router_helpers import MAIN_AGENT, FakeAgents, add_router, options_with, router_entity_id
from .test_speaker_follow_up import add_satellite, match

LATER = "turn off the kitchen light in 5 minutes"
COMMAND = "turn off the kitchen light"


@pytest.fixture
async def house(hass: HomeAssistant):
    """An assistant with built-in commands on, a satellite, and a light to switch."""
    assert await async_setup_component(hass, "intent", {})
    entry = await add_router(hass, options_with(local={"enabled": True}))
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen light"})
    async_expose_entity(hass, "conversation", "light.kitchen", True)
    return entry, add_satellite(hass), async_mock_service(hass, "light", "turn_off")


async def say(hass, entry, device_id, text, context: Context | None = None):
    return await conversation.async_converse(
        hass,
        text,
        None,
        context or Context(),
        language="en",
        agent_id=router_entity_id(hass, entry),
        device_id=device_id,
    )


async def five_minutes_pass(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5, seconds=1))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_regression_delayed_command_is_done_when_its_time_comes(hass, house):
    entry, kitchen, turned_off = house
    match(hass, kitchen, "owner")
    await say(hass, entry, kitchen, LATER)
    assert not turned_off
    match(hass, kitchen, "pending")  # nobody is speaking when the timer ends

    await five_minutes_pass(hass)

    assert len(turned_off) == 1
    assert turned_off[0].data["entity_id"] == ["light.kitchen"]


async def test_someone_else_speaking_meanwhile_does_not_stop_it(hass, house):
    entry, kitchen, turned_off = house
    match(hass, kitchen, "owner")
    await say(hass, entry, kitchen, LATER)
    match(hass, kitchen, "stranger")

    await five_minutes_pass(hass)

    assert len(turned_off) == 1


async def test_the_same_words_without_that_turns_context_are_refused(hass, house):
    entry, kitchen, turned_off = house
    match(hass, kitchen, "owner")
    await say(hass, entry, kitchen, LATER)
    match(hass, kitchen, "stranger")

    result = await say(hass, entry, kitchen, COMMAND)

    assert not turned_off
    assert result.response.speech["plain"]["speech"] == "The answer is no."


async def test_a_command_set_for_later_is_taken_once(hass, house):
    entry, kitchen, turned_off = house
    match(hass, kitchen, "owner")
    asked = Context()
    await say(hass, entry, kitchen, LATER, asked)
    match(hass, kitchen, "stranger")
    await five_minutes_pass(hass)
    assert len(turned_off) == 1

    await say(hass, entry, kitchen, COMMAND, Context(parent_id=asked.id))

    assert len(turned_off) == 1


async def test_it_survives_a_reload_of_the_assistant(hass, house):
    entry, kitchen, turned_off = house
    match(hass, kitchen, "owner")
    await say(hass, entry, kitchen, LATER)
    match(hass, kitchen, "pending")

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await five_minutes_pass(hass)

    assert len(turned_off) == 1


async def test_a_command_no_built_in_knows_goes_to_the_main_agent_as_that_person(hass, house):
    entry, kitchen, _ = house
    agents = FakeAgents()
    match(hass, kitchen, "owner")
    asked = Context()
    turn = turn_asking(kitchen, asked, "Feed the cat")
    delayed.remember(hass, entry.entry_id, turn, timer_set("Feed the cat", minutes=5), "owner")
    match(hass, kitchen, "pending")

    entity = hass.data[conversation.DATA_COMPONENT].get_entity(router_entity_id(hass, entry))
    with agents.patched():
        await entity.async_process(
            turn_asking(kitchen, Context(parent_id=asked.id), "Feed the cat")
        )

    (call,) = agents.calls_to(MAIN_AGENT)
    assert "Alex" in call["text"]


# --- delayed.py on its own -------------------------------------------------------------


def turn_asking(device_id: str | None, context: Context, text: str = COMMAND):
    return conversation.ConversationInput(
        text=text,
        context=context,
        conversation_id=None,
        device_id=device_id,
        satellite_id=None,
        language="en",
        agent_id=None,
    )


def timer_set(
    command: str | None = COMMAND, intent_type: str = intent.INTENT_START_TIMER, **length
):
    """What a built-in answers after setting a timer, with the command it holds (if any)."""
    slots = {unit: {"value": value, "text": str(value)} for unit, value in length.items()}
    if command is not None:
        slots["conversation_command"] = {"value": command, "text": command}
    asked = intent.Intent(None, "test", intent_type, slots, None, Context(), "en")  # type: ignore[arg-type]
    return intent.IntentResponse(language="en", intent=asked)


def left(hass, device_id: str | None = "kitchen", response=None, who="owner") -> Context:
    """A person leaves a command for later; returns the context of the turn that asked."""
    asked = Context()
    delayed.remember(
        hass, "entry", turn_asking(device_id, asked, LATER), response or timer_set(minutes=5), who
    )
    return asked


def back(asked: Context, device_id: str | None = "kitchen", text: str = COMMAND):
    return turn_asking(device_id, Context(parent_id=asked.id), text)


async def test_the_command_that_comes_back_is_its_persons(hass):
    asked = left(hass, who="wife")

    assert delayed.take(hass, "entry", back(asked)) == "wife"


async def test_spaces_around_the_command_do_not_matter(hass):
    asked = left(hass, response=timer_set(f"  {COMMAND} ", minutes=5))

    assert delayed.take(hass, "entry", back(asked, text=f"{COMMAND} ")) == "owner"


@pytest.mark.parametrize(
    "request_back",
    [
        lambda asked: turn_asking("kitchen", Context()),  # no parent
        lambda asked: turn_asking("kitchen", Context(parent_id="another")),
        lambda asked: turn_asking("kitchen", asked),  # the asking turn itself, replayed
        lambda asked: back(asked, device_id="hall"),
        lambda asked: back(asked, device_id=None),
        lambda asked: back(asked, text="unlock the front door"),
    ],
    ids=["no-parent", "other-parent", "same-context", "other-device", "no-device", "other-words"],
)
async def test_anything_else_is_nobodys(hass, request_back):
    asked = left(hass)

    assert delayed.take(hass, "entry", request_back(asked)) is None


async def test_a_mismatch_does_not_use_it_up(hass):
    asked = left(hass)
    delayed.take(hass, "entry", back(asked, text="unlock the front door"))

    assert delayed.take(hass, "entry", back(asked)) == "owner"


async def test_another_assistant_does_not_take_it(hass):
    asked = left(hass)

    assert delayed.take(hass, "another entry", back(asked)) is None


async def test_it_is_still_taken_a_little_after_its_time(hass):
    asked = left(hass)

    with patch.object(
        dt_util, "utcnow", return_value=dt_util.utcnow() + timedelta(minutes=5, seconds=50)
    ):
        assert delayed.take(hass, "entry", back(asked)) == "owner"


async def test_long_after_its_time_it_is_not_trusted_and_is_dropped(hass):
    asked = left(hass)

    with patch.object(dt_util, "utcnow", return_value=dt_util.utcnow() + timedelta(minutes=7)):
        assert delayed.take(hass, "entry", back(asked)) is None
    assert delayed.take(hass, "entry", back(asked)) is None


async def test_hours_minutes_and_seconds_add_up(hass):
    # Numbers as Home Assistant gives them: a float for one that was spoken.
    asked = left(hass, response=timer_set(hours=1.0, minutes=30, seconds="15"))

    late = timedelta(hours=1, minutes=30, seconds=15) + delayed.LATE_BY
    with patch.object(
        dt_util, "utcnow", return_value=dt_util.utcnow() + late - timedelta(seconds=5)
    ):
        assert delayed.take(hass, "entry", back(asked)) == "owner"


@pytest.mark.parametrize(
    "response",
    [
        timer_set(command=None, minutes=5),  # a plain timer
        timer_set(command="   ", minutes=5),
        timer_set(minutes=5, intent_type="HassTurnOff"),
        timer_set(),  # no length
        timer_set(minutes="soon"),
        intent.IntentResponse(language="en"),  # no intent at all
    ],
    ids=["plain-timer", "empty-command", "other-intent", "no-length", "odd-length", "no-intent"],
)
async def test_only_a_timer_with_a_command_and_a_length_is_kept(hass, response):
    asked = left(hass, response=response)

    assert delayed.take(hass, "entry", back(asked)) is None


async def test_the_list_does_not_grow_without_end(hass):
    first = left(hass)
    others = [left(hass) for _ in range(delayed.KEPT)]

    assert delayed.take(hass, "entry", back(first)) is None
    assert delayed.take(hass, "entry", back(others[0])) == "owner"
    assert delayed.take(hass, "entry", back(others[-1])) == "owner"


async def test_commands_past_their_time_make_room_first(hass):
    long_one = left(hass, response=timer_set(hours=2))
    for _ in range(delayed.KEPT - 1):
        left(hass, response=timer_set(seconds=1))

    with patch.object(dt_util, "utcnow", return_value=dt_util.utcnow() + timedelta(hours=1)):
        left(hass)

    assert delayed.take(hass, "entry", back(long_one)) == "owner"


async def test_a_removed_assistant_forgets_them(hass):
    asked = left(hass)

    delayed.forget(hass, "entry")

    assert delayed.take(hass, "entry", back(asked)) is None


async def test_forgetting_an_assistant_that_kept_nothing_is_fine(hass):
    delayed.forget(hass, "never seen")


async def test_remembering_never_raises(hass):
    turn = turn_asking("kitchen", Context())

    delayed.remember(hass, "entry", turn, object(), "owner")  # type: ignore[arg-type]
