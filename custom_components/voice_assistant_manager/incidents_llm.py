# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tool that tells the main agent what went wrong lately (incidents.py).

It reads nothing but the assistant's own list of incidents, and hands over only wording
that is written in incidents.py: no log, no error text, nothing anyone said. It takes no
arguments, so the model cannot ask for another person's or another assistant's. Who is
asking comes from the router's record for the turn's context, as for the favorites tools.
"""

from typing import Final, override

import probatio
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util.json import JsonObjectType, JsonValueType

from . import incidents
from .const import DOMAIN
from .favorites_context import asker

PROMPT: Final = (
    "When the person asks what went wrong, why something failed or why something did not "
    "work, call what_went_wrong and tell them what it says, in your own words. Do not guess "
    "at a cause it does not give."
)
UNKNOWN_ASKER: Final = "I can't tell who is asking."
FOUND: Final = (
    "What went wrong lately, newest first. Only this assistant's own part since Home "
    "Assistant last started is known: not the microphone, the speech recognition or other "
    "integrations."
)


def _told(incident: incidents.Incident) -> JsonObjectType:
    wording = incident.wording
    return {
        "minutes_ago": incidents.minutes_ago(incident),
        "times": incident.count,
        "about": str(wording.step),
        "what_happened": wording.what,
        "what_to_do": wording.fix,
    }


class WhatWentWrongTool(llm.Tool):
    name = "what_went_wrong"
    description = (
        "What went wrong with this assistant in the last day, for the person who is "
        "speaking: what happened and what can be done about it. Use it when they ask why "
        "something failed or did not work."
    )
    integration = DOMAIN
    annotations = llm.ToolAnnotations(
        read_only=True, destructive=False, idempotent=True, open_world=False
    )
    parameters = probatio.Schema({})

    @override
    async def async_call(
        self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
    ) -> llm.ToolResult:
        # No arguments: anything the model adds is refused, not silently dropped.
        self.parameters(tool_input.tool_args)
        context = llm_context.context
        found = asker(hass, context.id) if context is not None else None
        entry = hass.config_entries.async_get_entry(found.entry_id) if found else None
        if found is None or entry is None or entry.domain != DOMAIN:
            return llm.ToolResult(
                data={"status": "error", "message": UNKNOWN_ASKER}, error=True
            )
        told: list[JsonValueType] = [
            _told(i) for i in incidents.recent(hass, found.entry_id, found.role)
        ]
        if not told:
            return llm.ToolResult(data={"status": "ok", "message": incidents.NOTHING_WRONG})
        return llm.ToolResult(data={"status": "ok", "message": FOUND, "incidents": told})
