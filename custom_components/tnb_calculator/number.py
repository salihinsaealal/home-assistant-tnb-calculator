"""Number platform for TNB Calculator integration."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN
from .entity import KeepsName, device_info, entity_id
from .rates import MAX_AFA_RATE, MAX_THRESHOLD_KWH


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up TNB Calculator number entities."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    async_add_entities([
        TNBAfaThresholdNumber(coordinator, config_entry),
        TNBAfaRateNumber(coordinator, config_entry),
    ])


class TNBAfaThresholdNumber(KeepsName, CoordinatorEntity, NumberEntity):
    """The usage up to which AFA, the retail charge and service tax do not apply."""

    _attr_icon = "mdi:transmission-tower"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = MAX_THRESHOLD_KWH
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR

    def __init__(self, coordinator, config_entry: ConfigEntry) -> None:
        """Initialize the threshold entity."""
        super().__init__(coordinator)
        self._attr_name = f"{DEFAULT_NAME} AFA Threshold"
        self._attr_unique_id = f"{config_entry.entry_id}_afa_threshold"
        self.entity_id = entity_id("number", self._attr_name)
        self._attr_device_info = device_info(config_entry.entry_id, "afa_threshold")

    @property
    def native_value(self) -> float:
        """Return the threshold in force today."""
        return self.coordinator.current_threshold().value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return where the value comes from."""
        threshold = self.coordinator.current_threshold()
        return {
            "source": threshold.source,
            "confirmed": threshold.confirmed,
            "applies_from": threshold.applies_from.isoformat(),
            "automatic_value": threshold.automatic_value,
        }

    async def async_set_native_value(self, value: float) -> None:
        """Use the user's threshold from this month on."""
        await self.coordinator.async_set_afa_threshold(value)


class TNBAfaRateNumber(KeepsName, CoordinatorEntity, NumberEntity):
    """The AFA rate in force. Changing it makes it the user's own rate."""

    _attr_icon = "mdi:cash-edit"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = -MAX_AFA_RATE
    _attr_native_max_value = MAX_AFA_RATE
    _attr_native_step = 0.0001
    _attr_native_unit_of_measurement = "MYR/kWh"

    def __init__(self, coordinator, config_entry: ConfigEntry) -> None:
        """Initialize the AFA rate entity."""
        super().__init__(coordinator)
        self._attr_name = f"{DEFAULT_NAME} AFA Rate"
        self._attr_unique_id = f"{config_entry.entry_id}_afa_rate"
        self.entity_id = entity_id("number", self._attr_name)
        self._attr_device_info = device_info(config_entry.entry_id, "afa_rate")

    @property
    def native_value(self) -> float:
        """Return the rate in force today."""
        return self.coordinator.afa_details()["rate"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return where the rate comes from, so that a forgotten one can be noticed."""
        details = self.coordinator.afa_details()
        return {key: details[key] for key in ("source", "tnb_rate", "last_checked")}

    async def async_set_native_value(self, value: float) -> None:
        """Use this rate until the user removes it."""
        await self.coordinator.async_set_afa_rate(value)
