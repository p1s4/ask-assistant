"""Ask the assistant: ask a configured assistant (an Assist pipeline) a question and
speak the answer on the device that received the command, or on a speaker you pick."""
from __future__ import annotations

import asyncio
import logging
import re

import voluptuous as vol

from homeassistant.components import conversation
from homeassistant.components.assist_pipeline import async_get_pipeline
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import (
    ATTR_ASSISTANT,
    ATTR_QUESTION,
    ATTR_SPEAKER,
    DOMAIN,
    SERVICE_ASK,
)

_LOGGER = logging.getLogger(__name__)

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ASSISTANT): vol.Any(None, cv.string),
        vol.Required(ATTR_QUESTION): cv.string,
        vol.Optional(ATTR_SPEAKER): vol.Any(None, cv.entity_id),
    }
)

SPEAK_TIMEOUT = 120
STARTUP_POLLS = 6  # 3 s to see the speaker actually start

_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_MARKS = re.compile(r"[*_`#>]+")
_MD_BULLET = re.compile(r"^\s*(?:[-•–]|\d+[.)])\s+", re.MULTILINE)
_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\uFE0F\u200d]+"
)
_SENTENCE_END = re.compile(r"[.!?:;]$")


def _plain_text(text: str) -> str:
    """TTS reads the answer literally: drop markdown, turn lists into sentences."""
    text = _MD_LINK.sub(r"\1", text)
    text = _EMOJI.sub("", text)
    lines = []
    for line in text.splitlines():
        line = _MD_BULLET.sub("", line)
        line = _MD_MARKS.sub("", line).strip()
        if line:
            lines.append(line)
    out = ""
    for line in lines:
        if not out:
            out = line
        elif _SENTENCE_END.search(out):
            out += " " + line
        else:
            out += ". " + line
    out = re.sub(r"\s+", " ", out).strip()
    if out and not _SENTENCE_END.search(out):
        out += "."
    return out


def _find_requesting_satellite(hass: HomeAssistant) -> str | None:
    """The satellite handling the voice command right now (it is not idle), if any.

    No fallback to "the only satellite there is": the request may come from a phone,
    and answering there would speak in the wrong room.
    """
    for state in hass.states.async_all("assist_satellite"):
        if state.state not in ("idle", "unavailable", "unknown"):
            return state.entity_id
    return None


def _sibling_media_player(hass: HomeAssistant, satellite_id: str) -> str | None:
    """The media player of the same device as the satellite (fallback path)."""
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(satellite_id)
    if not entry or not entry.device_id:
        return None
    for ent in er.async_entries_for_device(ent_reg, entry.device_id):
        if ent.domain == "media_player":
            return ent.entity_id
    return None


def _conversation_language(hass: HomeAssistant, pipeline) -> str | None:
    """`conversation_language` can be "*" (any language): not a language to pass to the agent."""
    language = pipeline.conversation_language
    if not language or "*" in language:
        language = pipeline.language or hass.config.language
    return language


async def _wait_player_done(hass: HomeAssistant, player: str) -> None:
    """Wait until the speaker has finished talking, so the next actions run afterwards."""
    for _ in range(STARTUP_POLLS):
        state = hass.states.get(player)
        if state and state.state == "playing":
            break
        await asyncio.sleep(0.5)
    else:
        _LOGGER.debug("%s never reported playing: not waiting", player)
        return
    async with asyncio.timeout(SPEAK_TIMEOUT):
        while (state := hass.states.get(player)) and state.state in (
            "playing",
            "buffering",
        ):
            await asyncio.sleep(0.5)


async def _speak_on_player(hass, pipeline, player: str, text: str, context) -> None:
    tts_entity = pipeline.tts_engine
    if not tts_entity:
        ids = hass.states.async_entity_ids("tts")
        if not ids:
            raise HomeAssistantError("No text-to-speech engine available")
        tts_entity = ids[0]
    data = {
        "entity_id": tts_entity,
        "media_player_entity_id": player,
        "message": text,
        "cache": False,
    }
    language = pipeline.tts_language or pipeline.language
    if language:
        data["language"] = language
    if pipeline.tts_voice:
        data["options"] = {"voice": pipeline.tts_voice}
    await hass.services.async_call("tts", "speak", data, blocking=True, context=context)
    await _wait_player_done(hass, player)


async def _speak_on_satellite(hass, pipeline, satellite: str, text: str, context) -> None:
    try:
        async with asyncio.timeout(SPEAK_TIMEOUT):
            await hass.services.async_call(
                "assist_satellite",
                "announce",
                {"entity_id": satellite, "message": text, "preannounce": False},
                blocking=True,
                context=context,
            )
        return
    except (HomeAssistantError, TimeoutError) as err:
        _LOGGER.warning(
            "announce on %s failed (%s), trying the media player of the same device",
            satellite,
            err,
        )
    player = _sibling_media_player(hass, satellite)
    if not player:
        raise HomeAssistantError(f"Cannot speak on {satellite}")
    await _speak_on_player(hass, pipeline, player, text, context)


async def _handle_ask(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    question: str = call.data[ATTR_QUESTION]

    try:
        pipeline = async_get_pipeline(hass, call.data.get(ATTR_ASSISTANT) or None)
    except Exception as err:  # pipeline not found
        raise ServiceValidationError(f"Assistant not found: {err}") from err

    result = await conversation.async_converse(
        hass,
        text=question,
        conversation_id=None,
        context=call.context,
        language=_conversation_language(hass, pipeline),
        agent_id=pipeline.conversation_engine,
    )
    speech = (
        result.response.speech.get("plain", {}).get("speech", "")
        if result.response.speech
        else ""
    )
    if result.response.response_type.value == "error" or not speech:
        raise HomeAssistantError(f"The assistant gave no answer: {speech or 'empty'}")
    speech = _plain_text(speech)

    target = call.data.get(ATTR_SPEAKER)
    if not target:
        # Default: answer where the question came from. A satellite handling the command
        # is visible as a non-idle state; anything else (phone, web) has no speaker of
        # its own, so the text is only returned.
        target = _find_requesting_satellite(hass)
    if not target:
        return {"speech": speech, "spoken_on": None, "handled": False}

    if target.split(".")[0] == "assist_satellite":
        await _speak_on_satellite(hass, pipeline, target, speech, call.context)
    else:
        await _speak_on_player(hass, pipeline, target, speech, call.context)

    return {"speech": speech, "spoken_on": target, "handled": True}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.services.async_register(
        DOMAIN,
        SERVICE_ASK,
        _handle_ask,
        schema=SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.services.async_remove(DOMAIN, SERVICE_ASK)
    return True
