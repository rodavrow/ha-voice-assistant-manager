# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the ElevenLabs agent is told when a video call starts.

It goes as the values of {{names}} in the agent's prompt at ElevenLabs, so a prompt of only
{{instructions}} keeps the whole text here:

  instructions   who the assistant is, what it remembers, and the rules of a call
  memories       only what it remembers, for a prompt written at ElevenLabs
  speaker_name   who calls
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from . import emotion
from .avatar import CONF_CALL_INSTRUCTIONS
from .known_facts import facts_about
from .memory import active_memory_settings, router_agent_ids
from .mine import MyRouter
from .settings import current_settings

SPEAKER: Final = "speaker_name"
MEMORIES: Final = "memories"
INSTRUCTIONS: Final = "instructions"
_NOTHING_REMEMBERED: Final = "You remember nothing about them yet."

# Last, so that nothing before it is the final word on this.
CALL_RULES: Final = (
    "This is a live video call: speak naturally and keep it short.\n"
    "You have no tools in this call. You cannot control anything in the home, look "
    "anything up, play anything, set a reminder or a timer, or save something to remember. "
    "When asked for any of that, say in a few words that you cannot do it in a call and "
    "that they can ask you the normal way. Never say or suggest that you did it, are doing "
    "it or will do it. This goes before anything above."
)

# With the setting for faces on: the tags are what moves the avatar's face.
_FACE_RULE: Final = (
    "Show how you feel with audio tags in square brackets, right before the words they belong "
    "to. They are not read aloud, and change your voice and your face. Use only these tags, "
    "since any other leaves your face as it was: {tags}."
)


def _plain(text: str) -> str:
    """Text without {{ }}, which ElevenLabs would take for a name to fill in."""
    return text.replace("{{", "{ {").replace("}}", "} }")


def _memories(hass: HomeAssistant, entry: ConfigEntry, caller: MyRouter) -> str:
    main_agent = (entry.options.get("agents") or {}).get("agent") or entry.data.get("agent")
    settings = active_memory_settings(entry.options, (main_agent, *router_agent_ids(hass)))
    if settings is None:
        return ""
    return facts_about(hass, entry, caller["memory_person"], caller["name"], settings)


def _face_rule(entry: ConfigEntry) -> str:
    if not emotion.face_follows_on(entry):
        return ""
    tags = sorted(emotion.accepted_emotions(entry) | emotion.face_table(entry).keys())
    return _FACE_RULE.format(tags=", ".join(f"[{tag}]" for tag in tags))


def variables(
    hass: HomeAssistant, entry: ConfigEntry, caller: MyRouter, avatar: Mapping[str, Any]
) -> dict[str, str]:
    """The values for a call by this person."""
    name = _plain(caller["name"])
    memories = _plain(_memories(hass, entry, caller))
    text = str(avatar.get(CONF_CALL_INSTRUCTIONS) or "").strip()
    if not text:
        person = current_settings(hass, entry).get(caller["role"]) or {}
        text = str(person.get("persona") or "").strip()
    placed = "{{" + MEMORIES + "}}" in text
    text = text.replace("{{" + SPEAKER + "}}", name)
    text = text.replace("{{" + MEMORIES + "}}", memories or _NOTHING_REMEMBERED)
    parts = [
        _plain(text),
        f"The person you are speaking with is {name}.",
        "" if placed else memories,
        _face_rule(entry),
        CALL_RULES,
    ]
    return {
        SPEAKER: name,
        MEMORIES: memories or _NOTHING_REMEMBERED,
        INSTRUCTIONS: "\n\n".join(part for part in parts if part),
    }
