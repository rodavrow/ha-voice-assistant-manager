# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Talking to the avatar from My assistant: a person of an assistant, who is no
administrator, opens a talk with their own assistant and no other."""

import base64
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockUser

from custom_components.voice_assistant_manager import photo, talk

from .router_helpers import MAIN_AGENT, FakeAgents, ask
from .test_avatar_tts import add_avatar, engines, sent, set_avatar  # noqa: F401 - fixtures
from .test_mine_api import NOT_YOURS, Mine, alex_router, mine  # noqa: F401 - fixture
from .test_stage import FakeLiveTalking
from .test_talk_photo import EYES, JPEG, add_eyes, choose

FRONTEND = Path(__file__).parent.parent / "custom_components/voice_assistant_manager/frontend"


@pytest.fixture
async def jeeves(
    hass: HomeAssistant, hass_read_only_user: MockUser, engines: Any, sent: Any  # noqa: F811
) -> Any:
    """An assistant in which the signed-in person is Alex, with an avatar that is on, a
    voice pipeline to talk through and an avatar server that takes offers."""
    entry = await alex_router(hass, hass_read_only_user, title="Jeeves")
    await add_avatar(hass, entry, "tts.cloud_voice", title="Jeeves avatar")
    set_avatar(hass, entry, avatar_id="jeeves")
    await hass.async_block_till_done()
    server = FakeLiveTalking()
    with (
        patch.object(talk, "LiveTalkingClient", server.client),
        patch.object(talk, "pipeline_for", return_value="jeeves-pipeline"),
    ):
        yield type("Jeeves", (), {"entry": entry, "server": server, "user": hass_read_only_user})


async def router_view(mine: Mine) -> dict[str, Any]:  # noqa: F811
    return (await mine.ok("get"))["routers"][0]  # type: ignore[no-any-return]


# What the page is told


async def test_the_page_is_told_the_avatar_can_be_talked_to(hass, mine, jeeves):
    view = await router_view(mine)

    assert view["talk"] == {"available": True, "reason": "", "zoom": 50, "photo": False}


async def test_without_an_avatar_the_page_says_to_ask_an_administrator(
    hass, mine, hass_read_only_user
):
    await alex_router(hass, hass_read_only_user)

    view = await router_view(mine)

    assert view["talk"]["available"] is False
    assert "no avatar that is switched on" in view["talk"]["reason"]
    assert "administrator" in view["talk"]["reason"]


async def test_without_a_voice_pipeline_the_page_says_what_is_missing(hass, mine, jeeves):
    with patch.object(talk, "pipeline_for", return_value=None):
        view = await router_view(mine)

    assert view["talk"]["available"] is False
    assert "speech-to-text" in view["talk"]["reason"]


async def test_the_page_learns_that_photos_are_on_but_not_which_agent_looks(hass, mine, jeeves):
    await add_eyes(hass)
    choose(hass, jeeves.entry)
    await hass.async_block_till_done()

    view = await router_view(mine)
    opened = await mine.ok("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")

    assert view["talk"]["photo"] is True
    assert opened["photo"] == {"ready": True}
    assert EYES not in str(view) + str(opened)


# Opening and closing


async def test_a_person_opens_a_talk_with_their_own_assistant(hass, mine, jeeves):
    opened = await mine.ok("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")

    assert opened == {
        "ok": True,
        "sdp": "answer-jeeves",
        "pipeline": "jeeves-pipeline",
        "photo": {"ready": False},
    }
    assert jeeves.server.offers == [("offer-sdp", "jeeves")]
    assert talk._talks(hass)[jeeves.entry.entry_id].user_id == jeeves.user.id


async def test_an_assistant_the_person_is_not_in_cannot_be_opened(hass, mine, jeeves):
    other = await alex_router(hass, MockUser(id="someone-else"), title="Ada")

    said = await mine.refused("talk/open", entry_id=other.entry_id, sdp="offer-sdp")

    assert said == NOT_YOURS
    assert jeeves.server.offers == []
    assert talk.sessions(hass) == frozenset()


async def test_a_reason_a_person_cannot_fix_is_said_in_their_words(hass, mine, jeeves):
    with patch.object(talk, "pipeline_for", return_value=None):
        said = await mine.refused("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")

    assert "An administrator has to set up a voice assistant" in said


async def test_someone_else_talking_is_said_as_it_is(hass, mine, jeeves):
    await talk.async_open(hass, jeeves.entry, "an-administrator", "offer-sdp")

    said = await mine.refused("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")

    assert "Someone else is talking" in said


async def test_the_page_closes_its_own_talk_and_never_someone_elses(hass, mine, jeeves):
    entry_id = jeeves.entry.entry_id
    await mine.ok("talk/open", entry_id=entry_id, sdp="offer-sdp")

    assert await mine.ok("talk/close", entry_id=entry_id) == {"ok": True}
    assert talk.sessions(hass) == frozenset()

    await talk.async_open(hass, jeeves.entry, "an-administrator", "offer-sdp")
    assert await mine.ok("talk/close", entry_id=entry_id) == {"ok": True}
    assert talk.sessions(hass) == frozenset({"session-jeeves"})


async def test_a_page_that_goes_away_closes_its_talk(hass, hass_ws_client, jeeves, mine):
    await mine.ok("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")

    await mine._client.close()
    await hass.async_block_till_done()

    assert talk.sessions(hass) == frozenset()


# The turn is the person's own


async def test_the_one_talking_is_answered_as_the_person_they_are(hass, mine, jeeves):
    await mine.ok("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")
    agents = FakeAgents()

    with agents.patched():
        await ask(hass, jeeves.entry, "What is for dinner?", user_id=jeeves.user.id)

    (call,) = [c for c in agents.calls if c.get("agent_id") == MAIN_AGENT]
    assert call["text"] == "Alex: What is for dinner?"
    assert talk.asking(hass, jeeves.entry.entry_id, jeeves.user.id, None) is not None


# Photos


async def test_a_person_shows_their_own_talk_a_photo(hass, mine, jeeves):
    await add_eyes(hass)
    choose(hass, jeeves.entry)
    await hass.async_block_till_done()
    entry_id = jeeves.entry.entry_id
    await mine.ok("talk/open", entry_id=entry_id, sdp="offer-sdp")

    kept = await mine.ok("talk/photo", entry_id=entry_id, data=base64.b64encode(JPEG).decode())
    waiting = talk._talks(hass)[entry_id].photo
    cleared = await mine.ok("talk/photo_clear", entry_id=entry_id)

    assert kept == {"ok": True}
    assert isinstance(waiting, photo.Photo)
    assert waiting.data == JPEG
    assert cleared == {"ok": True}
    assert talk._talks(hass)[entry_id].photo is None


async def test_a_photo_for_an_assistant_the_person_is_not_in_is_refused(hass, mine, jeeves):
    other = await alex_router(hass, MockUser(id="someone-else"), title="Ada")

    said = await mine.refused(
        "talk/photo", entry_id=other.entry_id, data=base64.b64encode(JPEG).decode()
    )

    assert said == NOT_YOURS


async def test_a_photo_is_refused_while_photos_are_off(hass, mine, jeeves):
    await mine.ok("talk/open", entry_id=jeeves.entry.entry_id, sdp="offer-sdp")

    said = await mine.refused(
        "talk/photo", entry_id=jeeves.entry.entry_id, data=base64.b64encode(JPEG).decode()
    )

    assert "No agent is chosen" in said


# The page (its text: the repository has no JavaScript test runner)


def test_the_page_talks_through_its_own_commands():
    script = (FRONTEND / "mine.js").read_text(encoding="utf-8")
    element = (FRONTEND / "talk.js").read_text(encoding="utf-8")

    assert "ws: `${WS}/talk`" in script
    assert "this._ws = ws || TALK_WS;" in element
    # Every command of a talk goes through the page's own prefix.
    assert element.count("`${TALK_WS}/") == 0
    for command in ("open", "close", "photo", "photo_clear"):
        assert f"`${{this._ws}}/{command}`" in element


def test_the_page_gives_the_link_for_a_shortcut_to_itself():
    script = (FRONTEND / "mine.js").read_text(encoding="utf-8")

    assert 'const PAGE_PATH = "my-assistant";' in script
    assert "`homeassistant://navigate/${PAGE_PATH}${query}`" in script
    assert "`${window.location.origin}/${PAGE_PATH}${query}`" in script
    assert "encodeURIComponent(this._talkName(router))" in script


def test_a_link_with_talk_opens_the_talk_when_the_page_loads():
    script = (FRONTEND / "mine.js").read_text(encoding="utf-8")

    load = script[script.index("  async _load() {") :]
    load = load[: load.index("\n  }\n")]
    assert "this._followTalkLink();" in load
    assert 'url.searchParams.delete("talk");' in script
    assert "this._openTalk(router, true);" in script


# The upright zoom is each person's own


async def test_a_persons_zoom_starts_at_the_assistants(hass, mine, jeeves):
    from custom_components.voice_assistant_manager.panel import async_set_talk_zoom

    await async_set_talk_zoom(hass, jeeves.entry.entry_id, 80)

    assert (await router_view(mine))["talk"]["zoom"] == 80


async def test_a_person_sets_their_own_zoom_and_nobody_elses(hass, mine, jeeves, hass_storage):
    from custom_components.voice_assistant_manager.panel import my_talk_zoom, talk_zoom

    entry_id = jeeves.entry.entry_id

    answer = await mine.ok("talk/set_zoom", entry_id=entry_id, zoom=20)

    assert answer == {"ok": True, "zoom": 20}
    assert (await router_view(mine))["talk"]["zoom"] == 20
    # The assistant's zoom, which the Voice Manager page uses, and the other person's stay.
    assert talk_zoom(hass, entry_id) == 50
    assert my_talk_zoom(hass, entry_id, "u-sam") == 50
    stored = hass_storage["voice_assistant_manager.panel"]["data"]
    assert stored["my_talk_zoom"] == {entry_id: {jeeves.user.id: 20}}


async def test_a_zoom_equal_to_the_assistants_is_not_kept(hass, mine, jeeves, hass_storage):
    entry_id = jeeves.entry.entry_id
    await mine.ok("talk/set_zoom", entry_id=entry_id, zoom=20)

    await mine.ok("talk/set_zoom", entry_id=entry_id, zoom=50)

    assert "my_talk_zoom" not in hass_storage["voice_assistant_manager.panel"]["data"]


async def test_the_zoom_of_an_assistant_the_person_is_not_in_is_refused(hass, mine, jeeves):
    other = await alex_router(hass, MockUser(id="someone-else"), title="Ada")

    said = await mine.refused("talk/set_zoom", entry_id=other.entry_id, zoom=20)

    assert said == NOT_YOURS


@pytest.mark.parametrize("zoom", [-5, 101, 12.5, "30", True, None])
async def test_a_zoom_that_is_no_percentage_is_refused(hass, mine, jeeves, zoom):
    answer = await mine.call("talk/set_zoom", entry_id=jeeves.entry.entry_id, zoom=zoom)

    assert answer["success"] is False
    assert answer["error"]["code"] == "invalid_format"


def test_only_whole_percentages_per_person_are_read_back_from_the_store():
    from custom_components.voice_assistant_manager.panel import stored_my_talk_zoom

    stored = {"my_talk_zoom": {"a": {"u1": 0, "u2": 101, "u3": "30"}, "b": [1], "c": {"u": True}}}

    assert stored_my_talk_zoom(stored) == {"a": {"u1": 0}}
    assert stored_my_talk_zoom({"my_talk_zoom": [1]}) == {}
    assert stored_my_talk_zoom(None) == {}
