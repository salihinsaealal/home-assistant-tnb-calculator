"""What the dashboard cards read. Read-only, and for anyone signed in, as sensors are."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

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

if TYPE_CHECKING:
    from .sensor import TNBDataCoordinator

_LOGGER = logging.getLogger(__name__)

_FAILED = f"{DOMAIN}_cards_failed"  # entries whose data could not be made, already logged
_CHECK_FAILED = f"{DOMAIN}_check_failed"  # the same for the comparison with TNB

KWH = vol.All(vol.Coerce(float), vol.Range(min=0, max=100000))
WAITING = (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.SETUP_RETRY)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, ws_cards)
    websocket_api.async_register_command(hass, ws_check)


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


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/check",
        vol.Required("entry_id"): str,
        # The figures of the last month's bill that someone types in the card
        vol.Optional("billed_import"): KWH,
        vol.Optional("billed_export"): KWH,
    }
)
@callback
def ws_check(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send the comparison of one entry's meter with TNB, or None without MyTNB.

    With figures of a bill, "typed" is what a sync with them would do.
    """
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Entry not found")
        return
    coordinator = _coordinator(hass, entry)
    if coordinator is None:
        connection.send_error(msg["id"], "not_ready", "TNB Calculator is not running")
        return
    failed: set[str] = hass.data.setdefault(_CHECK_FAILED, set())
    try:
        data = coordinator.check_data()
        billed = msg.get("billed_import"), msg.get("billed_export")
        if data and billed != (None, None):
            data["typed"] = coordinator.preview_sync("last", *billed)
    except Exception:  # noqa: BLE001
        if entry.entry_id not in failed:
            failed.add(entry.entry_id)
            _LOGGER.exception("Could not compare the meter with TNB for %s", entry.title)
        connection.send_error(
            msg["id"], websocket_api.ERR_UNKNOWN_ERROR, "Could not compare the meter with TNB"
        )
        return
    failed.discard(entry.entry_id)
    connection.send_result(msg["id"], data)


def _coordinator(hass: HomeAssistant, entry: ConfigEntry) -> TNBDataCoordinator | None:
    """Return the coordinator of a running entry, once it has data."""
    if entry.state is not ConfigEntryState.LOADED:
        return None
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get("coordinator")
    return coordinator if coordinator and coordinator.data else None


def _state(hass: HomeAssistant, entry: ConfigEntry) -> tuple[str, dict[str, Any] | None]:
    """Return an entry's state and data. One that fails must not take the others along."""
    if entry.state in WAITING:
        return "waiting", None
    if entry.state is not ConfigEntryState.LOADED:
        return "stopped", None
    coordinator = _coordinator(hass, entry)
    if coordinator is None:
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
