# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What went wrong lately: the list an assistant keeps, who is told what, and that nothing
from outside ever gets into it."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm

from custom_components.voice_assistant_manager import incidents
from custom_components.voice_assistant_manager.const import DOMAIN
from custom_components.voice_assistant_manager.conversation import DEFAULT_AGENT_DOWN_LINE
from custom_components.voice_assistant_manager.favorites_context import Asker, remember
from custom_components.voice_assistant_manager.incidents import Reason

from .router_helpers import FakeAgents, add_router, ask, options_with
from .test_panel import Page, page  # noqa: F401 - fixture

ASSISTANT = "entry-one"
NOON = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
SECRET = "sk-live-0123456789 at http://10.9.8.7:8123/api?token=abc"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    """The time incidents are kept and read at; move it by replacing clock[0]."""
    now = [NOON]
    monkeypatch.setattr(incidents, "_now", lambda: now[0])
    return now


def reasons(found: list[incidents.Incident]) -> list[Reason]:
    return [incident.reason for incident in found]


def spoken(result: Any) -> str:
    return str(result.response.speech["plain"]["speech"])


async def turn(hass: HomeAssistant, entry: Any, agents: FakeAgents, text: str) -> Any:
    with agents.patched():
        result = await ask(hass, entry, text)
        await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def what_went_wrong(
    hass: HomeAssistant, entry_id: str | None, role: str = "owner"
) -> dict[str, Any]:
    """Call the tool as the main agent would, in a turn of `role` (None: nobody known)."""
    context = Context()
    if entry_id is not None:
        remember(hass, context.id, Asker(entry_id, role, None))  # type: ignore[arg-type]
    api = await llm.async_get_api(
        hass,
        DOMAIN,
        llm.LLMContext(
            platform="test", context=context, language="en", assistant="conversation",
            device_id=None,
        ),
    )
    result = await api.async_call_tool(
        llm.ToolInput(tool_name="what_went_wrong", tool_args={})
    )
    return dict(result.data)


async def test_the_helper_gets_the_tools_own_answer(hass: HomeAssistant):
    """api.async_call_tool hands back the tool's data, which is what a model is given."""
    entry = await add_router(hass)

    assert (await what_went_wrong(hass, entry.entry_id))["status"] == "ok"


# The wording.


@pytest.mark.parametrize("reason", list(Reason))
def test_every_reason_has_its_own_wording(reason: Reason):
    wording = incidents.WORDING[reason]

    assert wording.what.endswith(".")
    assert wording.fix.endswith(".")


def test_no_two_reasons_say_the_same():
    said = [wording.what for wording in incidents.WORDING.values()]

    assert len(set(said)) == len(said)


# The list.


def test_an_incident_is_kept_for_its_assistant_and_person(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "owner")

    (kept,) = incidents.recent(hass, ASSISTANT, "owner")
    assert (kept.reason, kept.who, kept.at, kept.count) == (
        Reason.MAIN_AGENT_FAILED, "owner", NOON, 1,
    )
    assert incidents.recent(hass, "another-assistant", "owner") == []


def test_the_other_persons_incidents_are_never_told(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "wife")
    incidents.note(hass, Reason.MEMORY_NOT_SAVED, ASSISTANT, "owner")

    assert reasons(incidents.recent(hass, ASSISTANT, "owner")) == [Reason.MEMORY_NOT_SAVED]
    assert reasons(incidents.recent(hass, ASSISTANT, "wife")) == [Reason.MAIN_AGENT_FAILED]


def test_an_incident_that_is_nobodys_is_told_to_both(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.AVATAR_UNREACHABLE, ASSISTANT)

    assert reasons(incidents.recent(hass, ASSISTANT, "owner")) == [Reason.AVATAR_UNREACHABLE]
    assert reasons(incidents.recent(hass, ASSISTANT, "wife")) == [Reason.AVATAR_UNREACHABLE]


def test_the_newest_comes_first_and_only_a_few_are_told(hass: HomeAssistant, clock):
    for reason in list(Reason)[: incidents.TOLD + 2]:
        incidents.note(hass, reason, ASSISTANT)

    told = reasons(incidents.recent(hass, ASSISTANT, "owner"))

    assert told == list(reversed(list(Reason)[: incidents.TOLD + 2]))[: incidents.TOLD]


def test_the_same_thing_again_is_counted_not_kept_twice(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.AVATAR_UNREACHABLE, ASSISTANT)
    clock[0] = NOON + timedelta(minutes=3)
    incidents.note(hass, Reason.AVATAR_UNREACHABLE, ASSISTANT)

    (kept,) = incidents.everything(hass, ASSISTANT)
    assert (kept.count, kept.at) == (2, NOON + timedelta(minutes=3))


def test_the_same_thing_for_another_person_is_kept_apart(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "owner")
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "wife")

    assert [i.count for i in incidents.everything(hass, ASSISTANT)] == [1, 1]


def test_an_incident_of_more_than_a_day_ago_is_not_told(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "owner")

    clock[0] = NOON + incidents.RECENT
    assert len(incidents.recent(hass, ASSISTANT, "owner")) == 1
    clock[0] = NOON + incidents.RECENT + timedelta(seconds=1)
    assert incidents.recent(hass, ASSISTANT, "owner") == []


def test_only_so_many_are_kept(hass: HomeAssistant, clock):
    for number in range(incidents.KEPT + 5):
        # Alternating, so that none is counted onto the one before.
        incidents.note(hass, list(Reason)[number % 2], ASSISTANT)

    assert len(incidents.everything(hass, ASSISTANT)) == incidents.KEPT


def test_an_incident_outside_a_turn_and_without_an_assistant_is_dropped(hass: HomeAssistant):
    incidents.note(hass, Reason.LOOKUP_FAILED)

    assert hass.data.get(DOMAIN, {}).get("incidents", {}) == {}


def test_within_a_turn_it_belongs_to_the_turns_assistant_and_person(hass: HomeAssistant, clock):
    token = incidents.begin_turn(ASSISTANT)
    incidents.note(hass, Reason.LOOKUP_FAILED)
    incidents.turn_person("wife")
    incidents.note(hass, Reason.MAIN_AGENT_FAILED)
    incidents.end_turn(token)
    incidents.note(hass, Reason.MEMORY_NOT_READ)

    kept = incidents.everything(hass, ASSISTANT)

    assert [(i.reason, i.who) for i in kept] == [
        (Reason.MAIN_AGENT_FAILED, "wife"),
        (Reason.LOOKUP_FAILED, None),
    ]


def test_noting_never_raises(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch):
    def broken() -> datetime:
        raise RuntimeError("no clock")

    monkeypatch.setattr(incidents, "_now", broken)

    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "owner")


def test_a_removed_assistants_incidents_are_forgotten(hass: HomeAssistant, clock):
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "owner")

    incidents.forget(hass, ASSISTANT)

    assert incidents.everything(hass, ASSISTANT) == []


# Spoken without a model.


@pytest.mark.parametrize(
    ("minutes", "said"),
    [(0, "Just now"), (1, "A minute ago"), (59, "59 minutes ago"), (60, "An hour ago"),
     (185, "3 hours ago")],
)
def test_the_spoken_answer_says_how_long_ago(hass: HomeAssistant, clock, minutes, said):
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, ASSISTANT, "owner")
    clock[0] = NOON + timedelta(minutes=minutes)

    answer = incidents.spoken(incidents.recent(hass, ASSISTANT, "owner"))

    wording = incidents.WORDING[Reason.MAIN_AGENT_FAILED]
    assert answer == f"{said}: {wording.what} {wording.fix}"


def test_the_spoken_answer_stays_short(hass: HomeAssistant, clock):
    for reason in list(Reason)[:4]:
        incidents.note(hass, reason, ASSISTANT)

    answer = incidents.spoken(incidents.recent(hass, ASSISTANT, "owner"))

    assert answer.count("Just now:") == incidents.SPOKEN


def test_with_nothing_wrong_the_spoken_answer_says_so():
    assert incidents.spoken([]) == incidents.NOTHING_WRONG


@pytest.mark.parametrize(
    "text",
    ["What went wrong?", "what went wrong", "  Why didn't that work? ", "What's the error?",
     "WHAT HAPPENED"],
)
def test_asking_what_went_wrong_is_recognised(text: str):
    assert incidents.asks_what_went_wrong(text) is True


@pytest.mark.parametrize(
    "text",
    ["", "what went wrong with the lights", "turn on the lights", "what happened in 1066",
     "tell me what went wrong and turn off the heating"],
)
def test_anything_more_than_the_question_is_not_recognised(text: str):
    assert incidents.asks_what_went_wrong(text) is False


# In a turn.


async def test_a_main_agent_that_fails_is_kept_for_the_person(hass: HomeAssistant):
    entry = await add_router(hass)

    await turn(hass, entry, FakeAgents(main_raises=RuntimeError(SECRET)), "what's on today?")

    assert reasons(incidents.recent(hass, entry.entry_id, "owner")) == [
        Reason.MAIN_AGENT_FAILED
    ]
    assert incidents.recent(hass, entry.entry_id, "wife") == []


async def test_an_error_answer_without_words_is_kept(hass: HomeAssistant):
    entry = await add_router(hass)

    await turn(hass, entry, FakeAgents(main_reply="", main_error=True), "what's on today?")

    assert reasons(incidents.everything(hass, entry.entry_id)) == [Reason.MAIN_AGENT_NO_WORDS]


async def test_a_turn_that_goes_well_keeps_nothing(hass: HomeAssistant):
    entry = await add_router(hass)

    await turn(hass, entry, FakeAgents(), "what's on today?")

    assert incidents.everything(hass, entry.entry_id) == []


async def test_a_request_that_is_too_long_is_kept_as_nobodys(hass: HomeAssistant):
    entry = await add_router(hass)

    await turn(hass, entry, FakeAgents(), "word " * 500)

    assert [(i.reason, i.who) for i in incidents.everything(hass, entry.entry_id)] == [
        (Reason.REQUEST_TOO_LONG, None)
    ]


async def test_a_memory_pass_that_fails_is_kept_for_the_person(hass: HomeAssistant):
    entry = await add_router(hass)
    agents = FakeAgents(memory_raises=RuntimeError(SECRET))

    await turn(hass, entry, agents, "remember that I like jazz a lot")

    assert [(i.reason, i.who) for i in incidents.everything(hass, entry.entry_id)] == [
        (Reason.MEMORY_NOT_SAVED, "owner")
    ]


async def test_a_refusal_agent_that_fails_is_kept_as_nobodys(hass: HomeAssistant):
    entry = await add_router(
        hass,
        options_with(
            advanced={"no_helper_role": "stranger"},
            strangers={"mode": "ai", "reply_agent": "conversation.refusal_writer"},
        ),
    )

    await turn(hass, entry, FakeAgents(writer_raises=RuntimeError(SECRET)), "open the door")

    assert [(i.reason, i.who) for i in incidents.everything(hass, entry.entry_id)] == [
        (Reason.REFUSAL_AGENT_FAILED, None)
    ]


async def test_the_person_is_not_carried_over_to_the_next_turn(hass: HomeAssistant):
    entry = await add_router(hass)
    await turn(hass, entry, FakeAgents(), "what's on today?")

    await turn(hass, entry, FakeAgents(), "word " * 500)

    assert [i.who for i in incidents.everything(hass, entry.entry_id)] == [None]


# Asked while the main agent is down.


async def test_asked_what_went_wrong_while_the_main_agent_is_down(hass: HomeAssistant):
    entry = await add_router(hass)
    agents = FakeAgents(main_raises=RuntimeError(SECRET))
    await turn(hass, entry, agents, "what's on today?")

    answer = spoken(await turn(hass, entry, agents, "What went wrong?"))

    wording = incidents.WORDING[Reason.MAIN_AGENT_FAILED]
    assert answer == f"Just now: {wording.what} {wording.fix}"
    assert SECRET not in answer


async def test_any_other_request_still_gets_the_short_line(hass: HomeAssistant):
    entry = await add_router(hass)
    agents = FakeAgents(main_raises=RuntimeError("down"))

    assert spoken(await turn(hass, entry, agents, "what's on today?")) == DEFAULT_AGENT_DOWN_LINE


async def test_a_main_agent_that_works_answers_the_question_itself(hass: HomeAssistant):
    entry = await add_router(hass)
    await turn(hass, entry, FakeAgents(main_raises=RuntimeError("down")), "what's on today?")

    answer = spoken(await turn(hass, entry, FakeAgents(main_reply="Let me see."), "What went wrong?"))

    assert answer == "Let me see."


# The tool.


async def test_the_tool_is_offered_next_to_the_favorites_tools(hass: HomeAssistant):
    await add_router(hass)

    api = await llm.async_get_api(
        hass,
        DOMAIN,
        llm.LLMContext(
            platform="test", context=Context(), language="en", assistant="conversation",
            device_id=None,
        ),
    )

    assert "what_went_wrong" in [tool.name for tool in api.tools]
    assert "what_went_wrong" in api.api_prompt


async def test_the_tool_tells_what_went_wrong_in_the_fixed_wording(hass: HomeAssistant, clock):
    entry = await add_router(hass)
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, entry.entry_id, "owner")
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, entry.entry_id, "owner")
    clock[0] = NOON + timedelta(minutes=7)

    result = await what_went_wrong(hass, entry.entry_id)

    wording = incidents.WORDING[Reason.MAIN_AGENT_FAILED]
    assert result == {
        "status": "ok",
        "message": incidents_found(),
        "incidents": [
            {
                "minutes_ago": 7,
                "times": 2,
                "about": "the main agent",
                "what_happened": wording.what,
                "what_to_do": wording.fix,
            }
        ],
    }


def incidents_found() -> str:
    from custom_components.voice_assistant_manager.incidents_llm import FOUND  # noqa: PLC0415

    return FOUND


async def test_the_tool_never_tells_the_other_persons(hass: HomeAssistant, clock):
    entry = await add_router(hass)
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, entry.entry_id, "wife")

    result = await what_went_wrong(hass, entry.entry_id, "owner")

    assert result == {"status": "ok", "message": incidents.NOTHING_WRONG}


async def test_the_tool_never_tells_another_assistants(hass: HomeAssistant, clock):
    entry = await add_router(hass)
    other = await add_router(hass, title="Office assistant")
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, other.entry_id, "owner")

    result = await what_went_wrong(hass, entry.entry_id, "owner")

    assert result == {"status": "ok", "message": incidents.NOTHING_WRONG}


async def test_the_tool_refuses_when_nobody_is_known_to_ask(hass: HomeAssistant, clock):
    entry = await add_router(hass)
    incidents.note(hass, Reason.AVATAR_UNREACHABLE, entry.entry_id)

    result = await what_went_wrong(hass, None)

    assert result["status"] == "error"
    assert "incidents" not in result


async def test_the_tool_takes_no_arguments(hass: HomeAssistant):
    entry = await add_router(hass)
    context = Context()
    remember(hass, context.id, Asker(entry.entry_id, "owner", None))
    api = await llm.async_get_api(
        hass,
        DOMAIN,
        llm.LLMContext(
            platform="test", context=context, language="en", assistant="conversation",
            device_id=None,
        ),
    )

    with pytest.raises(Exception):  # noqa: B017, PT011 - whatever the schema raises
        await api.async_call_tool(
            llm.ToolInput(tool_name="what_went_wrong", tool_args={"who": "wife"})
        )


async def test_nothing_from_the_error_reaches_the_tool(hass: HomeAssistant):
    """The point of the fixed list: an error's own text, which comes from outside and can
    hold an address or a token, is never handed to an agent."""
    entry = await add_router(hass)
    agents = FakeAgents(main_raises=RuntimeError(SECRET), memory_raises=RuntimeError(SECRET))
    await turn(hass, entry, agents, "remember that I like jazz a lot")
    await turn(hass, entry, FakeAgents(memory_raises=RuntimeError(SECRET)), "I also like blues a lot")

    result = await what_went_wrong(hass, entry.entry_id)

    assert len(result["incidents"]) == 2
    for part in ("sk-live", "10.9.8.7", "token", "jazz", "blues"):
        assert part not in str(result)


# The Voice Manager page.


async def test_the_page_shows_every_incident_of_the_assistant(hass: HomeAssistant, page: Page, clock):
    entry = await add_router(hass)
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, entry.entry_id, "wife")
    incidents.note(hass, Reason.AVATAR_UNREACHABLE, entry.entry_id)

    router = await page.router(entry)

    wording = incidents.WORDING[Reason.MAIN_AGENT_FAILED]
    assert [row["reason"] for row in router["incidents"]] == [
        "avatar_unreachable", "main_agent_failed",
    ]
    assert router["incidents"][1] == {
        "at": NOON.isoformat(),
        "reason": "main_agent_failed",
        "who": "wife",
        "count": 1,
        "about": "the main agent",
        "what": wording.what,
        "fix": wording.fix,
    }


async def test_removing_the_assistant_forgets_its_incidents(hass: HomeAssistant, clock):
    entry = await add_router(hass)
    incidents.note(hass, Reason.MAIN_AGENT_FAILED, entry.entry_id, "owner")

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert incidents.everything(hass, entry.entry_id) == []


async def test_after_a_turn_a_failure_elsewhere_is_not_taken_for_that_turns(hass: HomeAssistant):
    """The turn's assistant and person are let go when it ends: what fails later, in the
    same task, is not put on that person's list."""
    entry = await add_router(hass)
    await turn(hass, entry, FakeAgents(), "what's on today?")

    incidents.note(hass, Reason.MEMORY_NOT_READ)

    assert incidents.everything(hass, entry.entry_id) == []
