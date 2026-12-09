"""Regression: too many LiveTalking sessions at once (seen in the house, 2026-12-09).

An assistant set to "Always connected" held a session on each of five displays, and a chat
show on a phone opened two more while the pair of the chat before it was still on the
server. LiveTalking fell behind real time and then stopped answering. Two things came of
it: "Always connected" can be kept to chosen satellites, and the room for a stage or a talk
goes by what LiveTalking itself reports.
"""

from unittest.mock import AsyncMock, patch

import aiohttp
import pytest

from custom_components.voice_assistant_manager import avatar, avatar_devices, panel, talk
from custom_components.voice_assistant_manager.avatar_devices import (
    CONNECTION_OPTIONS,
    connected_on,
    wish_for,
)
from custom_components.voice_assistant_manager.chat_show import ChatRefused

from .router_helpers import add_router, options_with
from .test_avatar_devices import (  # noqa: F401 - fixtures
    SATELLITE,
    device,
    reconcile,
    slots,
)
from .test_avatar_tts import add_avatar, engines, sent  # noqa: F401 - fixtures
from .test_chat_show import chat_audio, show  # noqa: F401 - fixtures
from .test_stage import cast, chat_on_tv  # noqa: F401 - fixtures
from .test_stage_page import chat_here, page  # noqa: F401 - fixtures
from .test_talk import ALEX, jeeves  # noqa: F401 - fixtures

ALWAYS = CONNECTION_OPTIONS["always"]
ON_WAKE = CONNECTION_OPTIONS["on_wake"]
OTHER = "assist_satellite.bedroom_satellite"
URL = "http://livetalking.local:8010"


def reports(count: int | Exception):
    """LiveTalking says it holds this many sessions, or fails to say."""
    said = AsyncMock(side_effect=count) if isinstance(count, Exception) else AsyncMock(
        return_value=count
    )
    return patch.object(avatar.LiveTalkingClient, "async_session_count", said)


async def always_on(hass, satellites: object):
    entry = await add_router(
        hass,
        options_with(
            advanced={"avatar_connection": "always", "avatar_connected_on": satellites}
        ),
    )
    await add_avatar(hass, entry, "tts.cloud_voice")
    return entry


# "Always connected" kept to chosen satellites


async def test_a_chosen_satellite_stays_connected(hass, engines, sent):
    entry = await always_on(hass, [SATELLITE])

    assert wish_for(entry, SATELLITE).connection == ALWAYS


async def test_a_satellite_that_was_not_chosen_connects_when_woken(hass, engines, sent):
    entry = await always_on(hass, [OTHER])

    wish = wish_for(entry, SATELLITE)

    assert wish.on
    assert wish.connection == ON_WAKE


@pytest.mark.parametrize("saved", [[], None, "assist_satellite.kitchen_satellite", [""], [7]])
async def test_no_usable_choice_means_every_satellite(hass, engines, sent, saved):
    entry = await always_on(hass, saved)

    assert connected_on(entry) == frozenset()
    assert wish_for(entry, SATELLITE).connection == ALWAYS


async def test_the_choice_does_nothing_with_connect_when_woken(hass, engines, sent):
    entry = await add_router(
        hass,
        options_with(
            advanced={"avatar_connection": "on_wake", "avatar_connected_on": [SATELLITE]}
        ),
    )
    await add_avatar(hass, entry, "tts.cloud_voice")

    assert wish_for(entry, SATELLITE).connection == ON_WAKE


async def test_the_device_of_a_satellite_that_was_not_chosen_is_set_to_connect_when_woken(
    hass, engines, sent, device
):
    entry = await always_on(hass, [OTHER])
    device.calls.clear()

    with slots(entry, None):
        await reconcile(hass)

    select = "select_option select.kitchen_assistant_1_avatar_connection"
    assert f"{select} {ALWAYS}" not in device.calls
    assert "turn_on switch.kitchen_assistant_1_avatar_mode None" in device.calls


async def test_the_device_of_a_chosen_satellite_is_set_to_always_connected(
    hass, engines, sent, device
):
    entry = await always_on(hass, [SATELLITE])
    device.calls.clear()

    with slots(entry, None):
        await reconcile(hass)

    assert (
        f"select_option select.kitchen_assistant_1_avatar_connection {ALWAYS}" in device.calls
    )


# Room, by what LiveTalking reports


async def test_the_room_is_what_livetalking_has_left(hass):
    with reports(3):
        assert await avatar.async_live_room(hass, [URL]) == avatar.DEFAULT_MAX_SESSIONS - 3


async def test_the_room_follows_the_sessions_setting(hass, show):
    await panel.async_set_avatar_sessions(hass, 8)

    with reports(9):
        assert await avatar.async_live_room(hass, [URL]) == -1


@pytest.mark.parametrize(
    "failure", [aiohttp.ClientError(), TimeoutError(), avatar.LiveTalkingError("no list")]
)
async def test_the_room_is_not_known_when_livetalking_does_not_say(hass, failure):
    with reports(failure):
        assert await avatar.async_live_room(hass, [URL]) is None


async def test_regression_a_page_chat_is_refused_while_an_earlier_pair_is_still_there(
    hass, show, page
):
    """Home Assistant counts no session of its own, but LiveTalking still holds three."""
    with reports(avatar.DEFAULT_MAX_SESSIONS - 1), pytest.raises(ChatRefused) as refused:
        await chat_here(hass, show)

    assert refused.value.key == "chat_page_no_room"
    assert page.live.offers == []


async def test_a_page_chat_starts_when_livetalking_has_room_for_two(hass, show, page):
    with reports(avatar.DEFAULT_MAX_SESSIONS - 2):
        await chat_here(hass, show)

    assert len(page.live.offers) == 2


async def test_a_page_chat_starts_when_livetalking_does_not_say(hass, show, page):
    with reports(aiohttp.ClientError()):
        await chat_here(hass, show)

    assert len(page.live.offers) == 2


async def test_regression_a_cast_chat_plays_as_audio_when_livetalking_is_full(
    hass, show, cast, caplog
):
    with reports(avatar.DEFAULT_MAX_SESSIONS - 1):
        await chat_on_tv(hass, show)

    assert cast.device.shown == []
    assert len(show.speakers.played) == 2
    assert any("room" in record.getMessage() for record in caplog.records)


async def test_a_cast_chat_is_shown_when_livetalking_has_room(hass, show, cast):
    with reports(avatar.DEFAULT_MAX_SESSIONS - 2):
        await chat_on_tv(hass, show)

    assert len(cast.device.shown) == 1


async def test_regression_a_talk_is_refused_when_livetalking_is_full(hass, jeeves):
    with reports(avatar.DEFAULT_MAX_SESSIONS), pytest.raises(talk.TalkRefused) as refused:
        await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")

    assert refused.value.key == "talk_no_room"
    assert jeeves.server.offers == []


async def test_opening_a_talk_again_may_replace_its_own_session_on_a_full_server(
    hass, jeeves
):
    with reports(avatar.DEFAULT_MAX_SESSIONS - 1):
        await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")
    with reports(avatar.DEFAULT_MAX_SESSIONS):
        await talk.async_open(hass, jeeves.entry, ALEX, "offer-sdp")

    assert len(jeeves.server.offers) == 2


def test_the_setting_is_named_as_the_form_and_the_page_name_it():
    assert avatar_devices.CONF_CONNECTED_ON == "avatar_connected_on"
