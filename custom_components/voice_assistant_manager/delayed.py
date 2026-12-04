# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Commands a person asked to have done later ("turn off the lights in five minutes").

Home Assistant keeps such a command in a timer of its own. When the timer ends it sends the
command to the assistant again, as a new request from the same device. Nobody is speaking
then, so there is no voice match to go by, and the request would be refused although the
assistant said it would be done.

So the assistant remembers, in memory only, which person it accepted the command from.
The request that comes back is theirs when it carries that turn's context as its parent,
from the same device, with the same words, in time. It is taken once.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from homeassistant.components import conversation
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.util import dt as dt_util

from . import data_keys
from .const import Person

_LOGGER = logging.getLogger(__name__)

# How many commands one assistant waits for at a time. More than a household sets; it
# only keeps the list from growing without end.
KEPT: Final = 32
# How long after its timer should have ended a command is still taken for the person's.
LATE_BY: Final = timedelta(minutes=1)
_COMMAND: Final = "conversation_command"
_UNITS: Final = {"hours": 3600, "minutes": 60, "seconds": 1}


@dataclass(frozen=True, slots=True)
class Delayed:
    """One command the assistant accepted for later."""

    who: Person
    command: str
    device_id: str | None
    until: datetime


def _waiting(hass: HomeAssistant, entry_id: str) -> dict[str, Delayed]:
    """Context id of the turn that asked -> the command it left, for one assistant."""
    by_entry: dict[str, dict[str, Delayed]] = data_keys.domain_data(hass).setdefault(
        data_keys.DELAYED_COMMANDS, {}
    )
    return by_entry.setdefault(entry_id, {})


def _slot(response: intent.IntentResponse, name: str) -> object:
    asked = response.intent
    if asked is None or asked.intent_type != intent.INTENT_START_TIMER:
        return None
    slot = asked.slots.get(name)
    return slot.get("value") if isinstance(slot, dict) else None


def _delay(response: intent.IntentResponse) -> timedelta | None:
    """How long the command waits, or None when the timer's length cannot be read."""
    seconds = 0.0
    for unit, each in _UNITS.items():
        value = _slot(response, unit)
        if value is None:
            continue
        try:
            # Home Assistant gives a spoken number as a float ("5" is 5.0).
            seconds += float(str(value)) * each
        except ValueError:
            return None
    return timedelta(seconds=seconds) if seconds > 0 else None


def remember(
    hass: HomeAssistant,
    entry_id: str,
    user_input: conversation.ConversationInput,
    response: intent.IntentResponse,
    who: Person,
) -> None:
    """Keep that `who` left a command for later, when `response` says a built-in did that.

    Never raises: the command is set by then, and the person is told so either way.
    """
    try:
        command = _slot(response, _COMMAND)
        delay = _delay(response)
        if not isinstance(command, str) or not command.strip() or delay is None:
            return
        now = dt_util.utcnow()
        waiting = _waiting(hass, entry_id)
        for asked, kept in list(waiting.items()):
            if kept.until < now:
                del waiting[asked]
        while len(waiting) >= KEPT:
            # The one asked for first; a dict keeps the order things were added in.
            del waiting[next(iter(waiting))]
        waiting[user_input.context.id] = Delayed(
            who, command.strip(), user_input.device_id, now + delay + LATE_BY
        )
    except Exception:  # noqa: BLE001 - see the docstring
        _LOGGER.exception("Could not keep who asked for a command to be done later")


def take(
    hass: HomeAssistant, entry_id: str, user_input: conversation.ConversationInput
) -> Person | None:
    """The person whose command for later this request is, or None when it is no such one.

    A request is only matched once, so a second one with the same context is nobody's.
    """
    parent = user_input.context.parent_id if user_input.context else None
    if not parent:
        return None
    waiting = _waiting(hass, entry_id)
    kept = waiting.get(parent)
    if (
        kept is None
        or kept.device_id != user_input.device_id
        or kept.command != user_input.text.strip()
    ):
        return None
    del waiting[parent]
    if kept.until < dt_util.utcnow():
        _LOGGER.warning("A command set for later came back too late, so it is not trusted")
        return None
    return kept.who


def forget(hass: HomeAssistant, entry_id: str) -> None:
    """Drop what is kept for an assistant that is removed."""
    data_keys.domain_data(hass).get(data_keys.DELAYED_COMMANDS, {}).pop(entry_id, None)
