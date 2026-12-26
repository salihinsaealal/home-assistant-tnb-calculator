"""What the dashboard cards read. Read-only, and for anyone signed in, as sensors are."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_GRID_POWER,
    CONF_GRID_POWER_REVERSED,
    CONF_SOLAR_POWER,
    CONF_WEATHER,
    DOMAIN,
)
from .entity import GROUP_OF

WAITING = (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.SETUP_RETRY)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the command."""
    websocket_api.async_register_command(hass, ws_cards)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/cards"})
@callback
def ws_cards(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send every entry, also one that is not running, so a card can say so."""
    entries = hass.config_entries.async_entries(DOMAIN, include_ignore=False)
    connection.send_result(msg["id"], [_card(hass, entry) for entry in entries])


def _card(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return one entry. Nothing here may hold the API key or the AFA link."""
    state, data = "stopped", None
    if entry.state in WAITING:
        state = "waiting"
    elif entry.state is ConfigEntryState.LOADED:
        loaded = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        coordinator = loaded.get("coordinator")
        if coordinator and coordinator.data:
            state, data = "ok", coordinator.card_data()
        else:
            state = "waiting"
    # Without a value a setting is absent, and None after it was cleared.
    options = {**entry.data, **entry.options}
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "state": state,
        "entities": _entities(hass, entry),
        "settings": {
            CONF_GRID_POWER: options.get(CONF_GRID_POWER),
            CONF_GRID_POWER_REVERSED: bool(options.get(CONF_GRID_POWER_REVERSED)),
            CONF_SOLAR_POWER: options.get(CONF_SOLAR_POWER),
            CONF_WEATHER: options.get(CONF_WEATHER),
        },
        "data": data,
    }


def _entities(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, str]:
    """Return which entity holds what, whatever it is called now.

    A disabled entity has no state, so it is left out like one that does not exist.
    """
    found = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    entities = {
        item.unique_id.removeprefix(f"{entry.entry_id}_"): item.entity_id
        for item in found
        if not item.disabled
    }
    return {key: entity_id for key, entity_id in entities.items() if key in GROUP_OF}
