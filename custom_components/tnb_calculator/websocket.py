"""What the dashboard cards read. Read-only, and for anyone signed in, as sensors are."""
from __future__ import annotations

import logging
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

_LOGGER = logging.getLogger(__name__)

_FAILED = f"{DOMAIN}_cards_failed"  # entries whose data could not be made, already logged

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
    # The first one is what a card shows by default, so not one that is disabled.
    entries.sort(key=lambda entry: entry.disabled_by is not None)
    connection.send_result(msg["id"], [_card(hass, entry) for entry in entries])


def _state(hass: HomeAssistant, entry: ConfigEntry) -> tuple[str, dict[str, Any] | None]:
    """Return an entry's state and data. One that fails must not take the others along."""
    if entry.state in WAITING:
        return "waiting", None
    if entry.state is not ConfigEntryState.LOADED:
        return "stopped", None
    loaded = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    coordinator = loaded.get("coordinator")
    if not coordinator or not coordinator.data:
        return "waiting", None
    failed: set[str] = hass.data.setdefault(_FAILED, set())
    try:
        data = coordinator.card_data()
    except Exception:  # noqa: BLE001
        if entry.entry_id not in failed:  # the cards ask again and again
            failed.add(entry.entry_id)
            _LOGGER.exception("Could not make the data of the dashboard cards for %s", entry.title)
        return "waiting", None
    failed.discard(entry.entry_id)
    return "ok", data


def _card(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return one entry. Nothing here may hold the API key or the AFA link."""
    state, data = _state(hass, entry)
    # Without a value a setting is absent, and None after it was cleared.
    options = {**entry.data, **entry.options}
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "state": state,
        "disabled": entry.disabled_by is not None,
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
