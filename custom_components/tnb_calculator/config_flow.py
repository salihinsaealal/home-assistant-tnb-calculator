"""Config flow for TNB Calculator integration."""
import asyncio
import logging
from collections.abc import Mapping, Sequence
from typing import Any, Dict, List, Optional

import voluptuous as vol
from aiohttp import ClientError
from asyncio import TimeoutError

from homeassistant import config_entries
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult, section
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_registry import async_get as async_get_entity_registry
from homeassistant.util import dt as dt_util

from .const import (
    CALENDARIFIC_BASE_URL,
    CALENDARIFIC_HOLIDAYS_ENDPOINT,
    CONF_CALENDARIFIC_API_KEY,
    CONF_EXPORT_ENTITY,
    CONF_IMPORT_ENTITY,
    CONF_NEM,
    CONF_BILLING_START_DAY,
    CONF_CARDS,
    CONF_GRID_POWER,
    CONF_GRID_POWER_REVERSED,
    CONF_REPLACED_EXPORT,
    CONF_REPLACED_IMPORT,
    CONF_SOLAR_POWER,
    CONF_TNB_STATISTIC,
    CONF_WEATHER,
    DOMAIN,
)
from .cycle import configured_day
from .sensor import async_has_moved, storage_key
from .tnb_source import async_find

_LOGGER = logging.getLogger(__name__)

ALLOWED_DOMAINS = {"sensor", "utility_meter"}
ALLOWED_DEVICE_CLASSES = {"energy"}
ALLOWED_STATE_CLASSES = {"total", "total_increasing", "measurement"}
POWER_UNITS = {"W", "kW"}
TNB_FIND_TIMEOUT = 3  # seconds; Configure must open also when the recorder is busy


def _is_allowed_unit(unit: Optional[str]) -> bool:
    """Whether readings in this unit are converted to kWh correctly.

    A sensor without a unit is taken as kWh. Case matters, because Home Assistant
    also has mWh; only odd spellings of kWh are harmless.
    """
    return not unit or unit in ("Wh", "MWh") or unit.lower() == "kwh"


async def async_validate_energy_entity(
    hass,
    entity_id: str,
    *,
    allow_unknown_state: bool = False,
) -> Optional[str]:
    """Validate that the selected entity is a usable energy sensor.
    
    Supports two validation paths:
    1. Registry path (preferred): Entity has a unique_id and is in the entity registry.
       Full validation using registry metadata + state attributes.
    2. State-only path (fallback): Entity exists only in hass.states without a registry entry.
       Relaxed validation using state attributes only. Logs a one-time warning.
    
    This allows users with non-registry entities (e.g., template sensors without unique_id)
    to still use the integration.
    """

    if not entity_id:
        return "entity_not_found"

    registry = async_get_entity_registry(hass)
    entry = registry.async_get(entity_id)
    
    # Get state - required for both paths
    state = hass.states.get(entity_id)
    
    if entry is None:
        # Fallback: State-only validation for entities without registry entry
        if state is None:
            return "entity_not_found"
        
        # Extract domain from entity_id (e.g., "sensor.my_energy" -> "sensor")
        domain = entity_id.split(".")[0] if "." in entity_id else None
        if domain not in ALLOWED_DOMAINS:
            return "entity_invalid_domain"
        
        # Log one-time warning about state-only entity
        _LOGGER.warning(
            "Entity %s is not in the entity registry (no unique_id). "
            "Using relaxed validation based on state attributes only. "
            "This is supported but registry-based entities are preferred.",
            entity_id,
        )
        
        # Validate device_class from state attributes (relaxed: allow if missing)
        device_class = state.attributes.get("device_class")
        if device_class and device_class.lower() not in ALLOWED_DEVICE_CLASSES:
            return "entity_invalid_device_class"
        
        # Validate state_class from state attributes (relaxed: allow if missing)
        state_class = state.attributes.get("state_class")
        if state_class and state_class not in ALLOWED_STATE_CLASSES:
            return "entity_invalid_state_class"
        
        # Validate unit (required for energy calculation)
        if not _is_allowed_unit(state.attributes.get("unit_of_measurement")):
            return "entity_invalid_unit"
        
        # Validate state value
        if state.state in {STATE_UNKNOWN, STATE_UNAVAILABLE}:
            return None if allow_unknown_state else "entity_state_unavailable"
        
        try:
            float(state.state)
        except (TypeError, ValueError):
            return "entity_state_non_numeric"
        
        return None

    # Registry path: Full validation (existing behavior)
    if entry.domain not in ALLOWED_DOMAINS:
        return "entity_invalid_domain"

    if state is None:
        return "entity_state_missing"

    device_class = (entry.device_class or entry.original_device_class or state.attributes.get("device_class"))
    if device_class and device_class.lower() not in ALLOWED_DEVICE_CLASSES:
        return "entity_invalid_device_class"

    state_class = state.attributes.get("state_class")
    if not state_class and entry.capabilities:
        state_class = entry.capabilities.get("state_class")
    if not state_class:
        return "entity_missing_state_class"
    if state_class not in ALLOWED_STATE_CLASSES:
        return "entity_invalid_state_class"

    unit = state.attributes.get("unit_of_measurement") or entry.unit_of_measurement
    if not _is_allowed_unit(unit):
        return "entity_invalid_unit"

    if state.state in {STATE_UNKNOWN, STATE_UNAVAILABLE}:
        return None if allow_unknown_state else "entity_state_unavailable"

    try:
        float(state.state)
    except (TypeError, ValueError):
        return "entity_state_non_numeric"

    return None


def _is_power_sensor_usable(hass, entity_id: str) -> bool:
    """Whether the cards can read this sensor. An unknown unit is accepted."""
    state = hass.states.get(entity_id)
    unit = state and state.attributes.get("unit_of_measurement")
    if not unit:
        # An offline sensor has no attributes, but the registry may know its unit.
        entry = async_get_entity_registry(hass).async_get(entity_id)
        unit = entry and entry.unit_of_measurement
    return not unit or unit in POWER_UNITS


async def async_validate_calendarific_api_key(hass, api_key: str) -> Optional[str]:
    """Validate Calendarific API key and return error code if invalid."""

    session = async_get_clientsession(hass)
    params = {
        "api_key": api_key,
        "country": "MY",
        "year": 2024,
        "month": 1,
        "day": 1,
    }

    try:
        async with session.get(
            f"{CALENDARIFIC_BASE_URL}{CALENDARIFIC_HOLIDAYS_ENDPOINT}",
            params=params,
            timeout=10,
        ) as response:
            if response.status == 200:
                payload: Dict[str, Any] = await response.json()
                meta = payload.get("meta", {})
                code = meta.get("code", 200)
                if code == 200:
                    return None
                if code in (401, 403):
                    return "invalid_api_key"
                if code == 429:
                    return "api_key_rate_limited"
                _LOGGER.debug("Unexpected Calendarific meta response: %s", meta)
                return "api_key_http_error"

            if response.status in (401, 403):
                return "invalid_api_key"
            if response.status == 429:
                return "api_key_rate_limited"
            if 500 <= response.status < 600:
                return "api_key_server_error"

            _LOGGER.debug("Unexpected Calendarific status %s", response.status)
            return "api_key_http_error"

    except TimeoutError:
        return "api_key_timeout"
    except ClientError:
        return "api_key_cannot_connect"
    except Exception:  # pylint: disable=broad-except
        _LOGGER.exception("Unexpected error while validating Calendarific API key")
        return "api_key_unknown_error"


def _clean(source: Mapping[str, Any]) -> Dict[str, Any]:
    """Return the settings from a form or a config entry; None is an empty one."""
    # A form has the card settings in a section, a config entry has them flat.
    cards = source.get(CONF_CARDS, source)

    def text(key: str, values: Mapping[str, Any] = source) -> Optional[str]:
        return (values.get(key) or "").strip() or None

    return {
        CONF_IMPORT_ENTITY: text(CONF_IMPORT_ENTITY),
        CONF_EXPORT_ENTITY: text(CONF_EXPORT_ENTITY),
        CONF_NEM: bool(source.get(CONF_NEM, True)),
        CONF_CALENDARIFIC_API_KEY: text(CONF_CALENDARIFIC_API_KEY),
        CONF_BILLING_START_DAY: configured_day(source.get(CONF_BILLING_START_DAY)),
        CONF_TNB_STATISTIC: text(CONF_TNB_STATISTIC),
        CONF_GRID_POWER: text(CONF_GRID_POWER, cards),
        CONF_GRID_POWER_REVERSED: bool(cards.get(CONF_GRID_POWER_REVERSED)) or None,
        CONF_SOLAR_POWER: text(CONF_SOLAR_POWER, cards),
        CONF_WEATHER: text(CONF_WEATHER, cards),
    }


async def _async_find_errors(
    hass, new: Dict[str, Any], old: Dict[str, Any]
) -> Dict[str, str]:
    """Check the settings that differ from the old ones.

    The others are in use already. A meter that is offline, or was accepted by an
    earlier version, must not block a change of another field.
    """
    errors: Dict[str, str] = {}
    changed = {key for key in new if new[key] != old.get(key)}

    if CONF_IMPORT_ENTITY in changed:
        error = await async_validate_energy_entity(hass, new[CONF_IMPORT_ENTITY])
        if error:
            errors[CONF_IMPORT_ENTITY] = error

    if CONF_EXPORT_ENTITY in changed and new[CONF_EXPORT_ENTITY]:
        error = await async_validate_energy_entity(
            hass, new[CONF_EXPORT_ENTITY], allow_unknown_state=True
        )
        if error:
            errors[CONF_EXPORT_ENTITY] = error

    for key in (CONF_GRID_POWER, CONF_SOLAR_POWER):
        if key in changed and new[key] and not _is_power_sensor_usable(hass, new[key]):
            # Not on the field: the frontend shows no error inside a section.
            errors["base"] = "power_invalid_unit"

    if CONF_CALENDARIFIC_API_KEY in changed and new[CONF_CALENDARIFIC_API_KEY] and not errors:
        error = await async_validate_calendarific_api_key(hass, new[CONF_CALENDARIFIC_API_KEY])
        if error:
            errors["base"] = error

    return errors


def _find_other_user(hass, entry, import_entity: str) -> Optional[str]:
    """Return an error if another entry uses the storage file of this meter.

    Moving the data there would overwrite the data of that entry.
    """
    for other in hass.config_entries.async_entries(DOMAIN):
        used = {**other.data, **other.options}
        waiting = used.get(CONF_REPLACED_IMPORT) or {}
        for entity_id in (used.get(CONF_IMPORT_ENTITY), waiting.get("from")):
            if (
                other.entry_id != entry.entry_id
                and entity_id
                and storage_key(entity_id) == storage_key(import_entity)
            ):
                return "entity_in_use"
    return None


async def _async_tnb_choices(hass) -> List[str]:
    """Return MyTNB's statistics when there are several to choose from."""
    try:
        async with asyncio.timeout(TNB_FIND_TIMEOUT):
            found = await async_find(hass)
    except Exception as ex:  # pylint: disable=broad-except
        _LOGGER.debug("Cannot look for MyTNB's statistics: %r", ex)
        return []
    return found if len(found) > 1 else []


def _form_schema(
    values: Dict[str, Any], *, cards: bool = False, tnb: Sequence[str] = ()
) -> vol.Schema:
    """Return the form, filled in with these settings.

    Only Configure asks for the card settings, and for one of MyTNB's statistics
    (`tnb`) when there are several.

    A field that can be cleared has a suggested value. With a default, Home
    Assistant would put the old value back.
    """
    selector_meter = selector.EntitySelector(
        selector.EntitySelectorConfig(
            domain=["sensor", "utility_meter"],
            device_class=["energy"],
        )
    )
    selector_api = selector.TextSelector(
        selector.TextSelectorConfig(
            type=selector.TextSelectorType.PASSWORD,
        )
    )
    selector_billing_day = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=1,
            max=31,
            mode=selector.NumberSelectorMode.BOX,
        )
    )

    def optional(key: str) -> vol.Optional:
        value = values[key]
        return vol.Optional(key, description={"suggested_value": value} if value else None)

    schema = vol.Schema(
        {
            vol.Required(
                CONF_IMPORT_ENTITY, default=values[CONF_IMPORT_ENTITY] or vol.UNDEFINED
            ): selector_meter,
            optional(CONF_EXPORT_ENTITY): selector_meter,
            vol.Optional(CONF_NEM, default=values[CONF_NEM]): selector.BooleanSelector(),
            optional(CONF_CALENDARIFIC_API_KEY): selector_api,
            vol.Optional(
                CONF_BILLING_START_DAY, default=values[CONF_BILLING_START_DAY]
            ): selector_billing_day,
        }
    )
    if tnb:
        chosen = values[CONF_TNB_STATISTIC]
        # Not one that is gone, which the form would refuse.
        suggested = {"suggested_value": chosen} if chosen in tnb else None
        schema = schema.extend({
            vol.Optional(CONF_TNB_STATISTIC, description=suggested): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(tnb), mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        })
    if not cards:
        return schema

    selector_power = selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class="power")
    )
    card_fields = vol.Schema(
        {
            optional(CONF_GRID_POWER): selector_power,
            optional(CONF_GRID_POWER_REVERSED): selector.BooleanSelector(),
            optional(CONF_SOLAR_POWER): selector_power,
            optional(CONF_WEATHER): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
        }
    )
    # The frontend of 2024.12 does not look inside an optional section, so the
    # section has the values too. Not as a default, which would bring them back
    # when the section is left out.
    saved = {
        str(field): values[str(field)]
        for field in card_fields.schema
        if values[str(field)]
    }
    marker = vol.Optional(
        CONF_CARDS, description={"suggested_value": saved} if saved else None
    )
    # Open until something is chosen, or nobody finds the weather and the power sensors.
    return schema.extend({marker: section(card_fields, {"collapsed": bool(saved)})})


class TNBCalculatorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for TNB Calculator."""

    VERSION = 1

    async def async_step_user(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: Dict[str, str] = {}
        values = _clean(user_input or {})

        if user_input is not None:
            errors = await _async_find_errors(self.hass, values, {})
            if not errors:
                return self.async_create_entry(
                    title="TNB Calculator",
                    data={key: value for key, value in values.items() if value is not None},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_form_schema(values),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return TNBCalculatorOptionsFlow()


class TNBCalculatorOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for TNB Calculator."""

    # MyTNB's statistics in the form, which stay the same while it is open
    _tnb: Optional[List[str]] = None

    async def async_step_init(self, user_input=None):
        """Handle the initial step."""
        entry = self.config_entry
        errors: Dict[str, str] = {}
        old = values = _clean({**entry.data, **entry.options})
        if self._tnb is None:
            self._tnb = await _async_tnb_choices(self.hass)

        if user_input is not None:
            values = _clean(user_input)
            if not self._tnb:  # not asked, so not cleared either
                values[CONF_TNB_STATISTIC] = old[CONF_TNB_STATISTIC]
            errors = await _async_find_errors(self.hass, values, old)
            if values[CONF_IMPORT_ENTITY] != old[CONF_IMPORT_ENTITY] and not errors:
                error = _find_other_user(self.hass, entry, values[CONF_IMPORT_ENTITY])
                if error:
                    errors[CONF_IMPORT_ENTITY] = error
            if not errors:
                return self.async_create_entry(
                    title="", data=await self._async_new_options(old, values)
                )

        return self.async_show_form(
            step_id="init",
            data_schema=_form_schema(values, cards=True, tnb=self._tnb),
            errors=errors,
        )

    async def _async_new_options(
        self, old: Dict[str, Any], new: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Return the options with the changed settings, and a note of replaced meters.

        A cleared setting is stored as None, which overrides the setup data.
        """
        changes = {key: value for key, value in new.items() if value != old[key]}
        now = dt_util.utcnow().isoformat()

        # The meter whose file has the newest data. After an earlier replacement
        # that was never loaded, that is still the meter before it.
        source = old[CONF_IMPORT_ENTITY]
        waiting = self.config_entry.options.get(CONF_REPLACED_IMPORT)
        if (
            CONF_IMPORT_ENTITY in changes
            and waiting
            and not await async_has_moved(self.hass, source, waiting["at"])
        ):
            source = waiting["from"]

        options = {**self.config_entry.options, **changes}
        if CONF_IMPORT_ENTITY in changes:
            options.pop(CONF_REPLACED_IMPORT, None)
            if source and source != new[CONF_IMPORT_ENTITY]:
                options[CONF_REPLACED_IMPORT] = {"from": source, "at": now}
        if CONF_EXPORT_ENTITY in changes:
            options[CONF_REPLACED_EXPORT] = {"from": old[CONF_EXPORT_ENTITY], "at": now}
        return options
