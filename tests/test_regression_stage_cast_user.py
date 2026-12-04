# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regression: the chat stage never connected on a cast device on Home Assistant 2026.12.

Seen in the house: a chat on a Cast TV opened the stage dashboard and then nothing happened.
Home Assistant 2026.12 makes its "Home Assistant Cast" user an ordinary user (it was an
administrator), and the stage let only an administrator watch as a cast device. The card
was refused without a word in the log, and the chat waited 45 seconds before it played as
audio.
"""

import logging
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from pytest_homeassistant.common import MockConfigEntry

from custom_components.voice_assistant_manager import stage

from .router_helpers import add_router
from .test_avatar_tts import engines, sent  # noqa: F401 - fixtures
from .test_chat_show import chat_audio, show  # noqa: F401 - fixtures
from .test_stage import add_cast_player, cast, chat_on_tv  # noqa: F401 - fixtures

PREFIX = "voice_assistant_manager/stage"
OFFER = {"token": "chat-1", "key": "ada", "sdp": "offer-sdp"}
CONNECTED = {"token": "chat-1", "key": "ada", "up": True}


async def system_user(hass: HomeAssistant, name: str) -> tuple[User, str]:
    """A system user without administrator rights, and an access token for it."""
    user = await hass.auth.async_create_system_user(name, group_ids=[GROUP_ID_USER])
    refresh = await hass.auth.async_create_refresh_token(user)
    return user, hass.auth.async_create_access_token(refresh)


async def cast_user(hass: HomeAssistant) -> str:
    """The cast integration's user as Home Assistant 2026.12 makes it: its access token."""
    user, token = await system_user(hass, "Home Assistant Cast")
    MockConfigEntry(domain="cast", data={"user_id": user.id}).add_to_hass(hass)
    return token


async def call(client, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"{PREFIX}/{command}", **data})
    return await client.receive_json()


async def test_the_cast_user_watches_the_stage_without_being_an_administrator(hass, hass_ws_client):
    await add_router(hass)
    device = await hass_ws_client(hass, await cast_user(hass))

    answer = await call(device, "subscribe")

    assert answer["success"] is True
    assert (await device.receive_json())["event"] == {"event": "idle"}


async def test_the_cast_user_offers_and_reports(hass, hass_ws_client):
    await add_router(hass)
    device = await hass_ws_client(hass, await cast_user(hass))

    with (
        patch.object(stage, "async_offer", return_value="answer-sdp") as offer,
        patch.object(stage, "connected") as seen,
    ):
        offered = await call(device, "offer", **OFFER)
        reported = await call(device, "connected", **CONNECTED)

    assert offered["result"] == {"sdp": "answer-sdp", "type": "answer"}
    assert reported["success"] is True
    offer.assert_called_once()
    seen.assert_called_once()


@pytest.mark.parametrize(
    ("command", "data"), [("subscribe", {}), ("offer", OFFER), ("connected", CONNECTED)]
)
async def test_another_system_user_is_not_taken_for_the_cast_user(
    hass, hass_ws_client, command, data
):
    await add_router(hass)
    await cast_user(hass)
    _, token = await system_user(hass, "Home Assistant Cast")
    other = await hass_ws_client(hass, token)

    with patch.object(stage, "async_offer") as offer, patch.object(stage, "connected") as seen:
        answer = await call(other, command, **data)

    assert answer["error"]["code"] == "unauthorized"
    offer.assert_not_called()
    seen.assert_not_called()


async def test_a_person_named_in_a_cast_entry_is_not_the_cast_user(
    hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    """Only a user Home Assistant made itself counts: an entry cannot lend a person the stage."""
    await add_router(hass)
    MockConfigEntry(domain="cast", data={"user_id": hass_read_only_user.id}).add_to_hass(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)

    answer = await call(reader, "subscribe")

    assert answer["error"]["code"] == "unauthorized"


def refuse_the_card(hass: HomeAssistant, device, user: User) -> None:
    """The cast device opens the dashboard, and its card is refused as on 2026.12."""

    async def show_view(call: ServiceCall) -> None:
        device.shown.append(dict(call.data))
        stage.card_refused(hass, user)

    hass.services.async_register("cast", "show_lovelace_view", show_view)


async def test_a_refused_card_does_not_hold_the_chat_up(hass, show, cast, caplog):  # noqa: F811
    user, _ = await system_user(hass, "Home Assistant Cast")
    refuse_the_card(hass, cast.device, user)

    # Limits no test waits for: the chat must go on at once.
    with (
        patch.object(stage, "OPEN_WAIT", 3600),
        patch.object(stage, "CONNECT_WAIT", 3600),
        caplog.at_level(logging.WARNING),
    ):
        await chat_on_tv(hass, show)

    assert len(show.speakers.played) == 2
    assert show.manager.state()["stage_problem"] == stage.PROBLEM_REFUSED
    said = [r.getMessage() for r in caplog.records if "Chat stage" in r.getMessage()]
    assert any("Home Assistant Cast may not watch the stage" in line for line in said)
    assert any("plays as audio" in line for line in said)


async def test_a_device_that_never_opens_the_stage_is_given_up_on_first(
    hass,
    show,
    cast,
    caplog,  # noqa: F811
):
    async def show_view(call: ServiceCall) -> None:
        cast.device.shown.append(dict(call.data))

    hass.services.async_register("cast", "show_lovelace_view", show_view)

    with (
        patch.object(stage, "OPEN_WAIT", 0.05),
        patch.object(stage, "CONNECT_WAIT", 3600),
        caplog.at_level(logging.WARNING),
    ):
        await chat_on_tv(hass, show)

    assert len(show.speakers.played) == 2
    assert show.manager.state()["stage_problem"] == stage.PROBLEM_NOT_OPENED
    assert any("was not watching" in r.getMessage() for r in caplog.records)


async def test_a_card_that_watches_but_never_connects_says_so(hass, show, cast):  # noqa: F811
    cast.device.connects = False

    with patch.object(stage, "OPEN_WAIT", 3600), patch.object(stage, "CONNECT_WAIT", 0.05):
        await chat_on_tv(hass, show)

    assert len(show.speakers.played) == 2
    assert show.manager.state()["stage_problem"] == stage.PROBLEM_NOT_CONNECTED


async def test_a_cast_that_fails_says_so(hass, show, cast):  # noqa: F811
    async def show_view(call: ServiceCall) -> None:
        raise HomeAssistantError("no such device")

    hass.services.async_register("cast", "show_lovelace_view", show_view)

    await chat_on_tv(hass, show)

    assert len(show.speakers.played) == 2
    assert show.manager.state()["stage_problem"] == stage.PROBLEM_CAST_FAILED


async def test_a_chat_shown_on_the_stage_has_no_problem(hass, show, cast):  # noqa: F811
    await chat_on_tv(hass, show)

    assert show.manager.state()["stage_problem"] == ""
    assert not show.speakers.played


async def test_the_problem_of_one_chat_is_not_shown_with_the_next(hass, show, cast):  # noqa: F811
    cast.device.connects = False
    with patch.object(stage, "CONNECT_WAIT", 0.05):
        await chat_on_tv(hass, show)
    cast.device.connects = True
    add_cast_player(hass)  # The lines played as audio left the player without its features.

    await chat_on_tv(hass, show)

    assert show.manager.state()["stage_problem"] == ""


async def test_a_refusal_with_no_chat_waiting_is_not_a_warning(hass, caplog):
    user, _ = await system_user(hass, "Some service")

    with caplog.at_level(logging.DEBUG):
        stage.card_refused(hass, user)

    records = [r for r in caplog.records if "may not watch" in r.getMessage()]
    assert [r.levelno for r in records] == [logging.DEBUG]


async def test_a_person_who_is_refused_does_not_end_the_wait_for_the_device(
    hass,
    show,
    cast,
    hass_read_only_user,  # noqa: F811
):
    """Someone opening the stage's dashboard while a chat waits is not the cast device."""
    refuse_the_card(hass, cast.device, hass_read_only_user)

    with patch.object(stage, "OPEN_WAIT", 0.05):
        await chat_on_tv(hass, show)

    assert show.manager.state()["stage_problem"] == stage.PROBLEM_NOT_OPENED


async def test_each_stage_step_is_logged(hass, show, cast, caplog):  # noqa: F811
    with caplog.at_level(logging.DEBUG, logger=stage.__name__):
        await chat_on_tv(hass, show)

    said = "\n".join(r.getMessage() for r in caplog.records)
    for step in (
        "casting the stage to",
        "is watching",
        "offered and opened",
        "is connected",
        "shows",
    ):
        assert step in said, step
