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
from .rates import MAX_THRESHOLD_KWH


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up TNB Calculator number entities."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    async_add_entities([TNBAfaThresholdNumber(coordinator, config_entry)])


class TNBAfaThresholdNumber(CoordinatorEntity, NumberEntity):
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
        # Home Assistant would otherwise put the entry's title in front when this
        # entity registers before the device has its name.
        self.entity_id = "number.tnb_calculator_afa_threshold"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.entry_id)},
            "name": DEFAULT_NAME,
        }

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
