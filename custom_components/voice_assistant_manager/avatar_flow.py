# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Add avatar and Reconfigure dialogs of an assistant."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigSubentry,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .avatar import (
    CONF_AVATAR_ID,
    CONF_CALL_AGENT,
    CONF_CALL_INSTRUCTIONS,
    CONF_ELEVENLABS_KEY,
    CONF_ELEVENLABS_MODEL,
    CONF_ELEVENLABS_VOICE,
    CONF_ENABLED,
    CONF_ENGINE,
    CONF_URL,
    normalize_url,
)
from .const import DOMAIN
from .elevenlabs import DEFAULT_MODEL

CONF_NAME = "name"
# A LiveTalking avatar id, as satellites accept it (avatar_devices.py).
_AVATAR_ID = re.compile(r"^[A-Za-z0-9_-]{0,64}$")
# What ElevenLabs voice, agent and model ids and API keys look like, loosely: no spaces or
# slashes.
_VOICE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MODEL = re.compile(r"^[a-z0-9_]{1,64}$")
# ElevenLabs reads all of it before every answer.
MAX_INSTRUCTIONS = 10_000
_KEY = re.compile(r"^[\x21-\x7e]{8,200}$")


def _is_avatar(hass: HomeAssistant, entity_id: str) -> bool:
    registry_entry = er.async_get(hass).async_get(entity_id)
    return registry_entry is not None and registry_entry.platform == DOMAIN


def _elevenlabs(
    values: Mapping[str, Any], previous: Mapping[str, Any], errors: dict[str, str]
) -> dict[str, str]:
    """The ElevenLabs part of an avatar's data: empty without a voice or an agent.

    A key left empty keeps the one saved before, so the key never has to go to the page.
    """
    voice = str(values.get(CONF_ELEVENLABS_VOICE) or "").strip()
    typed = str(values.get(CONF_ELEVENLABS_KEY) or "").strip()
    model = str(values.get(CONF_ELEVENLABS_MODEL) or "").strip() or DEFAULT_MODEL
    agent = str(values.get(CONF_CALL_AGENT) or "").strip()
    if not voice and not agent:
        if typed:
            errors[CONF_ELEVENLABS_VOICE] = "elevenlabs_voice_missing"
        return {}
    if agent and not _VOICE.match(agent):
        errors[CONF_CALL_AGENT] = "invalid_call_agent"
    instructions = str(values.get(CONF_CALL_INSTRUCTIONS) or "").strip()
    if len(instructions) > MAX_INSTRUCTIONS:
        errors[CONF_CALL_INSTRUCTIONS] = "call_instructions_too_long"
    if voice and not _VOICE.match(voice):
        errors[CONF_ELEVENLABS_VOICE] = "invalid_elevenlabs_voice"
    if voice and not _MODEL.match(model):
        errors[CONF_ELEVENLABS_MODEL] = "invalid_elevenlabs_model"
    key = typed or str(previous.get(CONF_ELEVENLABS_KEY) or "")
    if not key:
        errors[CONF_ELEVENLABS_KEY] = "elevenlabs_key_missing"
    elif not _KEY.match(key):
        errors[CONF_ELEVENLABS_KEY] = "invalid_elevenlabs_key"
    data = {CONF_ELEVENLABS_KEY: key}
    if voice:
        data |= {CONF_ELEVENLABS_VOICE: voice, CONF_ELEVENLABS_MODEL: model}
    if agent:
        data |= {CONF_CALL_AGENT: agent, CONF_CALL_INSTRUCTIONS: instructions}
    return data


def validate_avatar(
    hass: HomeAssistant,
    values: Mapping[str, Any],
    assistant_title: str,
    previous: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any], dict[str, str]]:
    """(name, subentry data, errors) for an avatar as typed in the dialog or on the page.

    The errors map a field to a key of config_subentries.avatar.error; empty when it can
    be saved. An empty name becomes "<assistant> avatar". `previous` is the avatar's
    data before, when it is changed.
    """
    errors: dict[str, str] = {}
    url = normalize_url(str(values.get(CONF_URL) or ""))
    engine = str(values.get(CONF_ENGINE) or "")
    if url is None:
        errors[CONF_URL] = "invalid_url"
    if _is_avatar(hass, engine):
        errors[CONF_ENGINE] = "engine_is_avatar"
    elif hass.states.get(engine) is None:
        errors[CONF_ENGINE] = "engine_missing"
    avatar_id = str(values.get(CONF_AVATAR_ID) or "").strip()
    if not _AVATAR_ID.match(avatar_id):
        errors[CONF_AVATAR_ID] = "invalid_avatar_id"
    title = str(values.get(CONF_NAME) or "").strip() or f"{assistant_title} avatar"
    data = {
        CONF_ENGINE: engine,
        CONF_URL: url,
        CONF_ENABLED: bool(values.get(CONF_ENABLED, True)),
        CONF_AVATAR_ID: avatar_id,
        **_elevenlabs(values, previous or {}, errors),
    }
    return title, data, errors


def _schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME): selector.TextSelector(),
            vol.Required(CONF_ENGINE): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="tts")
            ),
            vol.Required(CONF_URL): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
            ),
            vol.Optional(CONF_AVATAR_ID, default=""): selector.TextSelector(),
            vol.Required(CONF_ENABLED, default=True): selector.BooleanSelector(),
            vol.Optional(CONF_ELEVENLABS_VOICE, default=""): selector.TextSelector(),
            vol.Optional(CONF_ELEVENLABS_MODEL, default=""): selector.TextSelector(),
            vol.Optional(CONF_ELEVENLABS_KEY, default=""): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Optional(CONF_CALL_AGENT, default=""): selector.TextSelector(),
            vol.Optional(CONF_CALL_INSTRUCTIONS, default=""): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        }
    )


class AvatarSubentryFlow(ConfigSubentryFlow):
    """One avatar of an assistant: its name, engine, LiveTalking address and switch."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._async_step("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._async_step("reconfigure", user_input)

    async def _async_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        editing: ConfigSubentry | None = (
            self._get_reconfigure_subentry() if self.source == SOURCE_RECONFIGURE else None
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            title, data, errors = validate_avatar(
                self.hass, user_input, entry.title, editing.data if editing else None
            )
            if not errors:
                if editing is not None:
                    return self.async_update_and_abort(entry, editing, title=title, data=data)
                return self.async_create_entry(title=title, data=data)

        if user_input is not None:
            suggested = user_input
        elif editing is not None:
            suggested = {CONF_NAME: editing.title, **editing.data}
        else:
            suggested = {CONF_NAME: f"{entry.title} avatar", CONF_ENABLED: True}
        # The key is never shown again: left empty, the saved one is kept.
        suggested = {k: v for k, v in suggested.items() if k != CONF_ELEVENLABS_KEY}
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(_schema(), suggested),
            errors=errors,
        )
