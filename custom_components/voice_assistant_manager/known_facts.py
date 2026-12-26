# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an assistant is told about the person it speaks with, from its memory.

Used for ordinary turns (conversation.py) and for video calls (call_context.py).
"""

from __future__ import annotations

import logging
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from . import incidents
from .const import PERSON_SECTION
from .incidents import Reason
from .memory import (
    MemoryItem,
    MemorySettings,
    Person,
    entry_key,
    get_loaded_memory,
    global_key,
    memory_block,
    shared_list_ok,
)

_LOGGER = logging.getLogger(__name__)

OTHER_PERSON: Final[dict[Person, Person]] = {"owner": "wife", "wife": "owner"}


def person_name(entry: ConfigEntry, person: Person) -> str:
    section = entry.options.get(PERSON_SECTION[person]) or {}
    return str(section.get("name") or "").strip()


def facts_about(
    hass: HomeAssistant, entry: ConfigEntry, who: Person, name: str, settings: MemorySettings
) -> str:
    """What this assistant remembers about one person. Reads memory only, no I/O."""
    try:
        memory = get_loaded_memory(hass)
        if memory is None:
            return ""

        def lists(person: Person, shareable_only: bool = False) -> list[list[MemoryItem]]:
            found = [memory.items(entry_key(entry.entry_id, person))]
            # Only while the person is the same in every router using the shared lists.
            shared = settings.use_global and shared_list_ok(hass, person)
            found.append(memory.items(global_key(person)) if shared else [])
            if shareable_only:
                found = [[i for i in items if not i.get("private")] for items in found]
            return found

        blocks = [memory_block(name, *lists(who), max_items=settings.max_items)]
        if settings.shared:
            # What the other named person told this assistant, unless they asked
            # to keep it private.
            other = OTHER_PERSON[who]
            blocks.append(
                memory_block(
                    person_name(entry, other),
                    *lists(other, shareable_only=True),
                    max_items=settings.max_items,
                    other=True,
                )
            )
        return "\n\n".join(block for block in blocks if block)
    except Exception:  # noqa: BLE001 - memory must never cost the person their persona
        _LOGGER.exception("Could not read memory, answering without it")
        incidents.note(hass, Reason.MEMORY_NOT_READ)
        return ""
