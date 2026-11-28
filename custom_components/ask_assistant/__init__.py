"""Chiedi all'assistente: fa una domanda a un assistente (pipeline) già configurato
e pronuncia la risposta dove è stata richiesta o su una cassa a scelta."""
from __future__ import annotations

import asyncio
import logging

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
STARTUP_POLLS = 6  # 3 s per vedere la cassa partire


def _find_requesting_satellite(hass: HomeAssistant) -> str | None:
    """Satellite che sta gestendo il comando vocale (non idle); se ce n'è uno solo, quello."""
    satellites = hass.states.async_all("assist_satellite")
    for state in satellites:
        if state.state not in ("idle", "unavailable", "unknown"):
            return state.entity_id
    if len(satellites) == 1:
        return satellites[0].entity_id
    return None


def _sibling_media_player(hass: HomeAssistant, satellite_id: str) -> str | None:
    """Media player dello stesso dispositivo del satellite (fallback)."""
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(satellite_id)
    if not entry or not entry.device_id:
        return None
    for ent in er.async_entries_for_device(ent_reg, entry.device_id):
        if ent.domain == "media_player":
            return ent.entity_id
    return None


def _conversation_language(hass: HomeAssistant, pipeline) -> str | None:
    """`conversation_language` può valere "*" (qualunque lingua): non è una lingua da passare all'agente."""
    language = pipeline.conversation_language
    if not language or "*" in language:
        language = pipeline.language or hass.config.language
    return language


async def _wait_player_done(hass: HomeAssistant, player: str) -> None:
    """Aspetta che la cassa finisca di parlare, così i blocchi successivi partono dopo."""
    for _ in range(STARTUP_POLLS):
        state = hass.states.get(player)
        if state and state.state == "playing":
            break
        await asyncio.sleep(0.5)
    else:
        _LOGGER.debug("%s non è mai passato a playing: non aspetto", player)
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
            raise HomeAssistantError("Nessun motore TTS disponibile")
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
            "announce su %s non riuscito (%s), provo la cassa dello stesso dispositivo",
            satellite,
            err,
        )
    player = _sibling_media_player(hass, satellite)
    if not player:
        raise HomeAssistantError(f"Impossibile parlare su {satellite}")
    await _speak_on_player(hass, pipeline, player, text, context)


async def _handle_ask(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    question: str = call.data[ATTR_QUESTION]

    try:
        pipeline = await async_get_pipeline(hass, call.data.get(ATTR_ASSISTANT) or None)
    except Exception as err:  # pipeline non trovata
        raise ServiceValidationError(f"Assistente non trovato: {err}") from err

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
        raise HomeAssistantError(f"L'assistente non ha dato una risposta: {speech or 'vuota'}")

    target = call.data.get(ATTR_SPEAKER)
    if not target:
        target = _find_requesting_satellite(hass)
    if not target:
        _LOGGER.warning(
            "Nessun dispositivo dove rispondere: scegli una cassa nel campo 'Dove rispondere'"
        )
        return {"speech": speech, "spoken_on": None}

    if target.split(".")[0] == "assist_satellite":
        await _speak_on_satellite(hass, pipeline, target, speech, call.context)
    else:
        await _speak_on_player(hass, pipeline, target, speech, call.context)

    return {"speech": speech, "spoken_on": target}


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
