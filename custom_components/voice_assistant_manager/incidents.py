# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What went wrong lately, for an assistant to tell the person who asks.

An assistant never reads Home Assistant's log: a log holds text from outside (error
messages of other servers, names, what was said), which an agent with tools must not be
handed, and it can hold addresses, tokens and the other person's requests. So each place
that already logs a failure also notes a Reason here. A reason is one of a fixed list, and
all an assistant ever gets is the wording written for it below, with when it happened and
how often. Nothing from outside is kept: not the error, not the request, not a name.

The list is kept in memory, per assistant, and is gone after a restart. An incident
belongs to the person whose turn it happened in, or to nobody: one that happened outside
a recognised person's turn (a refused voice, the avatar, a calendar) is shown to both.
"""

from __future__ import annotations

import enum
import logging
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import data_keys
from .const import Person

_LOGGER = logging.getLogger(__name__)

# How many incidents an assistant keeps; the oldest goes first.
KEPT: Final = 40
# An incident older than this is not told any more.
RECENT: Final = timedelta(hours=24)
# How many a person is told at once, newest first.
TOLD: Final = 5
# How many the answer without a model speaks: it is said aloud, so it stays short.
SPOKEN: Final = 2
# The clock; tests replace it.
_now: Callable[[], datetime] = dt_util.utcnow


class Step(enum.StrEnum):
    """The part of a turn, or of the assistant, that an incident is about."""

    WHO = "working out who is speaking"
    REFUSAL = "refusing an unknown voice"
    MAIN_AGENT = "the main agent"
    ACTION = "doing what was asked"
    REMINDER = "reminders"
    SHORTCUT = "quick commands"
    MEMORY = "memory"
    PHOTO = "looking at a photo"
    VOICE = "the voice"
    AVATAR = "the avatar"
    ANNOUNCEMENT = "announcements"
    CALENDAR = "calendar announcements"


@dataclass(frozen=True)
class _Wording:
    step: Step
    what: str
    fix: str


class Reason(enum.StrEnum):
    """Every failure an assistant can tell about. The value is kept and shown as a code."""

    REQUEST_TOO_LONG = "request_too_long"
    LOOKUP_FAILED = "lookup_failed"
    NO_VOICE_HELPER = "no_voice_helper"
    NO_VOICE_MATCH = "no_voice_match"
    SCRIPT_NO_REPLY = "script_no_reply"
    REFUSAL_AGENT_UNSAFE = "refusal_agent_unsafe"
    REFUSAL_AGENT_FAILED = "refusal_agent_failed"
    MAIN_AGENT_FAILED = "main_agent_failed"
    MAIN_AGENT_NO_WORDS = "main_agent_no_words"
    ACTION_NOT_DONE = "action_not_done"
    REMINDER_NOT_SET = "reminder_not_set"
    REMINDER_NOT_CANCELLED = "reminder_not_cancelled"
    REMINDERS_NOT_LOOKED_UP = "reminders_not_looked_up"
    BUILT_IN_FAILED = "built_in_failed"
    FAVORITE_FAILED = "favorite_failed"
    MEMORY_AGENT_UNSAFE = "memory_agent_unsafe"
    MEMORY_NOT_READ = "memory_not_read"
    MEMORY_NOT_SAVED = "memory_not_saved"
    PHOTO_NOT_SEEN = "photo_not_seen"
    VOICE_FAILED = "voice_failed"
    AVATAR_UNREACHABLE = "avatar_unreachable"
    AVATAR_STREAM_BROKE = "avatar_stream_broke"
    ANNOUNCEMENT_AGENT_UNSAFE = "announcement_agent_unsafe"
    CALENDAR_LINE_FAILED = "calendar_line_failed"
    CALENDAR_UNREACHABLE = "calendar_unreachable"
    CALENDAR_SCRIPT_FAILED = "calendar_script_failed"


_ADMIN_LOG: Final = (
    "An administrator finds the error itself in Home Assistant's log, under "
    "voice_assistant_manager."
)
_NO_TOOLS: Final = (
    "An administrator should choose an agent without tools for it on the Voice Manager page."
)

# What the person is told: what happened, then what can be done about it. Written here and
# nowhere else, so nothing that comes from outside ever reaches an agent through this.
WORDING: Final[dict[Reason, _Wording]] = {
    Reason.REQUEST_TOO_LONG: _Wording(
        Step.WHO,
        "A request was longer than an assistant takes, so it was refused.",
        "Say it in fewer words.",
    ),
    Reason.LOOKUP_FAILED: _Wording(
        Step.WHO,
        "The check of who was speaking failed, so the request was refused.",
        _ADMIN_LOG,
    ),
    Reason.NO_VOICE_HELPER: _Wording(
        Step.WHO,
        "The satellite recognises voices but has no helper that says who spoke, so its "
        "request was refused.",
        "An administrator should make the helper, or run the setup guide again on the Voice "
        "Manager page if the satellite was paired again.",
    ),
    Reason.NO_VOICE_MATCH: _Wording(
        Step.WHO,
        "No voice match arrived from the satellite for a request, so it was refused.",
        "Check that the satellite's speaker recognition sensors are available and that the "
        "automation that copies them into its helper runs.",
    ),
    Reason.SCRIPT_NO_REPLY: _Wording(
        Step.WHO,
        "The \"who is speaking\" script named no known person and gave no reply to use, so "
        "the request was refused.",
        "An administrator should save the settings on the Voice Manager page, which replaces "
        "the script.",
    ),
    Reason.REFUSAL_AGENT_UNSAFE: _Wording(
        Step.REFUSAL,
        "The agent that writes refusals is missing or could control the home, so an unknown "
        "voice got a fixed line.",
        _NO_TOOLS,
    ),
    Reason.REFUSAL_AGENT_FAILED: _Wording(
        Step.REFUSAL,
        "The agent that writes refusals failed, so an unknown voice got a fixed line.",
        "Check that this agent's model can be reached.",
    ),
    Reason.MAIN_AGENT_FAILED: _Wording(
        Step.MAIN_AGENT,
        "The main agent, which answers requests, failed before it gave an answer.",
        "Most often its model or service could not be reached. Try again; if it keeps "
        "happening, an administrator should check the agent's integration.",
    ),
    Reason.MAIN_AGENT_NO_WORDS: _Wording(
        Step.MAIN_AGENT,
        "The main agent answered with an error and no words.",
        "Try again; if it keeps happening, an administrator should check the agent's "
        "integration and its model.",
    ),
    Reason.ACTION_NOT_DONE: _Wording(
        Step.ACTION,
        "The main agent said it had done something although no tool did it, twice, so the "
        "person was told it was not done.",
        "Ask again, naming the device. If it keeps happening, the main agent's model is weak "
        "at using its tools.",
    ),
    Reason.REMINDER_NOT_SET: _Wording(
        Step.REMINDER,
        "The main agent confirmed a reminder that was not set, so the person was told it was "
        "not set.",
        "Ask again, with the time. If it keeps happening, an administrator should check the "
        "reminder scripts.",
    ),
    Reason.REMINDER_NOT_CANCELLED: _Wording(
        Step.REMINDER,
        "The main agent confirmed cancelling a reminder that was not cancelled, so the person "
        "was told so.",
        "Ask again, naming the reminder.",
    ),
    Reason.REMINDERS_NOT_LOOKED_UP: _Wording(
        Step.REMINDER,
        "The main agent said which reminders there are without looking them up, so the "
        "person was told it could not say.",
        "Ask again.",
    ),
    Reason.BUILT_IN_FAILED: _Wording(
        Step.SHORTCUT,
        "Handling a request as a built-in command failed, so it went to the main agent.",
        _ADMIN_LOG,
    ),
    Reason.FAVORITE_FAILED: _Wording(
        Step.SHORTCUT,
        "Playing a favorite by its name failed, so the request was handled as any other.",
        _ADMIN_LOG,
    ),
    Reason.MEMORY_AGENT_UNSAFE: _Wording(
        Step.MEMORY,
        "The memory agent is missing or could control the home, so nothing new is "
        "remembered. What was remembered before is still used.",
        _NO_TOOLS,
    ),
    Reason.MEMORY_NOT_READ: _Wording(
        Step.MEMORY,
        "What is remembered could not be read, so a request was answered without it.",
        _ADMIN_LOG,
    ),
    Reason.MEMORY_NOT_SAVED: _Wording(
        Step.MEMORY,
        "The memory agent failed or took too long after a reply, so nothing was remembered "
        "from it.",
        "Say it again if it was to be remembered. If it keeps happening, check that the "
        "memory agent's model can be reached.",
    ),
    Reason.PHOTO_NOT_SEEN: _Wording(
        Step.PHOTO,
        "The agent that looks at photos could not look at a photo, so the request was "
        "answered without it.",
        "An administrator can try it with \"Test with a picture\" under Avatar on the Voice "
        "Manager page.",
    ),
    Reason.VOICE_FAILED: _Wording(
        Step.VOICE,
        "The voice engine failed before it made any sound, so a reply was not spoken.",
        "Check the text-to-speech engine this assistant's avatar uses.",
    ),
    Reason.AVATAR_UNREACHABLE: _Wording(
        Step.AVATAR,
        "The avatar server could not be reached or answered oddly, so the avatar did not "
        "speak a reply. The speech itself was not affected.",
        "Check that the avatar server is running and that its address under Avatar is right.",
    ),
    Reason.AVATAR_STREAM_BROKE: _Wording(
        Step.AVATAR,
        "Feeding a reply to the avatar while it was spoken could not start or broke off, so "
        "the avatar's lips may have stopped. The speech itself was not affected.",
        "Check the avatar server; an administrator finds the reason in Home Assistant's log.",
    ),
    Reason.ANNOUNCEMENT_AGENT_UNSAFE: _Wording(
        Step.ANNOUNCEMENT,
        "The agent that writes spoken lines is missing or could control the home, so "
        "reminders and announcements are spoken as plain text.",
        _NO_TOOLS,
    ),
    Reason.CALENDAR_LINE_FAILED: _Wording(
        Step.CALENDAR,
        "The spoken line for a calendar event could not be written, so the event's own "
        "title was used.",
        "Check that the announcement agent's model can be reached.",
    ),
    Reason.CALENDAR_UNREACHABLE: _Wording(
        Step.CALENDAR,
        "A calendar did not answer, so its events could not be announced.",
        "Check that the calendar's integration works.",
    ),
    Reason.CALENDAR_SCRIPT_FAILED: _Wording(
        Step.CALENDAR,
        "The script that announces calendar events could not be called.",
        "An administrator should check the script chosen under Calendar announcements.",
    ),
}


@dataclass
class Incident:
    """One thing that went wrong, and how often in a row."""

    reason: Reason
    # Whose turn it happened in; None when it belongs to nobody.
    who: Person | None
    at: datetime
    count: int = 1

    @property
    def wording(self) -> _Wording:
        return WORDING[self.reason]


# The assistant and the person of the turn that is running, for the places that note a
# failure without knowing either (voice_identity.py, deep in conversation.py).
_TURN: ContextVar[tuple[str, Person | None] | None] = ContextVar(
    "voice_assistant_manager_incident_turn", default=None
)


def begin_turn(entry_id: str) -> Token[tuple[str, Person | None] | None]:
    """A turn with this assistant starts: nobody is recognised yet."""
    return _TURN.set((entry_id, None))


def turn_person(who: Person | None) -> None:
    """The turn that is running turned out to be this person's."""
    turn = _TURN.get()
    if turn is not None:
        _TURN.set((turn[0], who))


def end_turn(token: Token[tuple[str, Person | None] | None]) -> None:
    _TURN.reset(token)


def _lists(hass: HomeAssistant) -> dict[str, deque[Incident]]:
    lists: dict[str, deque[Incident]] = data_keys.domain_data(hass).setdefault(
        data_keys.INCIDENTS, {}
    )
    return lists


def note(
    hass: HomeAssistant,
    reason: Reason,
    entry_id: str | None = None,
    who: Person | None = None,
) -> None:
    """Keep that this went wrong. Never raises: it sits next to the handling of a failure.

    Without an `entry_id` it belongs to the turn that is running, and to its person. With
    one, it belongs to that assistant and to `who`. The same thing again, straight after,
    is counted and not kept twice.
    """
    try:
        if entry_id is None:
            turn = _TURN.get()
            if turn is None:
                _LOGGER.debug("An incident (%s) outside a turn is not kept", reason)
                return
            entry_id, who = turn
        kept = _lists(hass).setdefault(entry_id, deque(maxlen=KEPT))
        last = kept[-1] if kept else None
        if last is not None and last.reason is reason and last.who == who:
            last.count += 1
            last.at = _now()
            return
        kept.append(Incident(reason, who, _now()))
    except Exception:  # noqa: BLE001 - noting a failure must never add one
        _LOGGER.debug("Could not keep an incident", exc_info=True)


def forget(hass: HomeAssistant, entry_id: str) -> None:
    """Drop what is kept for an assistant that is removed."""
    _lists(hass).pop(entry_id, None)


def everything(hass: HomeAssistant, entry_id: str) -> list[Incident]:
    """Every recent incident of the assistant, newest first: for administrators."""
    oldest = _now() - RECENT
    kept = _lists(hass).get(entry_id) or ()
    return [incident for incident in reversed(kept) if incident.at >= oldest]


def shown(hass: HomeAssistant, entry_id: str) -> list[dict[str, object]]:
    """Every recent incident as the Voice Manager page shows it to an administrator."""
    return [
        {
            "at": incident.at.isoformat(),
            "reason": str(incident.reason),
            "who": incident.who,
            "count": incident.count,
            "about": str(incident.wording.step),
            "what": incident.wording.what,
            "fix": incident.wording.fix,
        }
        for incident in everything(hass, entry_id)
    ]


def recent(hass: HomeAssistant, entry_id: str, who: Person, limit: int = TOLD) -> list[Incident]:
    """What this person may be told: their own incidents and nobody's, newest first.

    What happened in the other person's turn is theirs, and is never told.
    """
    mine = [i for i in everything(hass, entry_id) if i.who in (None, who)]
    return mine[:limit]


def minutes_ago(incident: Incident) -> int:
    return max(0, int((_now() - incident.at).total_seconds() // 60))


def _when(incident: Incident) -> str:
    minutes = minutes_ago(incident)
    if minutes < 1:
        return "Just now"
    if minutes == 1:
        return "A minute ago"
    if minutes < 60:
        return f"{minutes} minutes ago"
    hours = minutes // 60
    return "An hour ago" if hours == 1 else f"{hours} hours ago"


NOTHING_WRONG: Final = (
    "Nothing went wrong lately that I know of. I only know about my own part since Home "
    "Assistant last started, not about the microphone, the speech recognition or other "
    "integrations."
)


def spoken(incidents: list[Incident]) -> str:
    """The incidents as a few plain sentences, for an answer that no model writes."""
    if not incidents:
        return NOTHING_WRONG
    return " ".join(
        f"{_when(incident)}: {incident.wording.what} {incident.wording.fix}"
        for incident in incidents[:SPOKEN]
    )


# What a person says to ask for this, as the whole request. Only used when the main agent
# itself failed on it; any other wording is the main agent's to understand.
_ASKS: Final = frozenset(
    {
        "what went wrong",
        "what went wrong just now",
        "what just went wrong",
        "what was wrong",
        "what is wrong",
        "whats wrong",
        "what happened",
        "what just happened",
        "why did that fail",
        "why did it fail",
        "why did that not work",
        "why didnt that work",
        "why didnt it work",
        "why is it not working",
        "why isnt it working",
        "what was the error",
        "what is the error",
        "whats the error",
        "what was the problem",
        "what is the problem",
        "whats the problem",
    }
)


def asks_what_went_wrong(text: str) -> bool:
    """Whether the whole request, in English, asks what went wrong."""
    letters = "".join(c for c in text.lower() if c.isalnum() or c.isspace())
    return " ".join(letters.split()) in _ASKS
