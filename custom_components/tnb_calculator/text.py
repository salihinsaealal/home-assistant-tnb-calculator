"""Text platform for TNB Calculator integration."""
import logging
from typing import Any

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DEFAULT_NAME,
    DOMAIN,
    AFA_AUTO_FETCH_API_URL,
)
from .entity import KeepsName, device_info, entity_id
from .sensor import _is_own_server

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up TNB Calculator text entities."""
    # Get coordinator from hass.data (stored by __init__.py)
    coordinator_data = hass.data[DOMAIN].get(config_entry.entry_id)
    if not coordinator_data or "coordinator" not in coordinator_data:
        _LOGGER.error("Could not find TNB Calculator coordinator for text setup")
        return
    
    coordinator = coordinator_data["coordinator"]
    
    # Create the AFA API URL text entity
    async_add_entities([
        TNBAFAApiUrlText(coordinator, config_entry),
    ])


class TNBAFAApiUrlText(KeepsName, CoordinatorEntity, TextEntity):
    """The user's link to an AFA rate, which is used instead of TNB's.

    It is fetched when it is saved, weekly, and by the fetch_afa_rate service
    without a URL. An empty field means TNB's own rate.
    """

    _attr_icon = "mdi:api"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = TextMode.TEXT
    _attr_native_max = 255
    _attr_native_min = 0

    def __init__(
        self,
        coordinator,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize the AFA API URL text entity."""
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._attr_name = f"{DEFAULT_NAME} AFA API URL"
        self._attr_unique_id = f"{config_entry.entry_id}_afa_api_url"
        self._attr_device_info = device_info(config_entry.entry_id, "afa_api_url")
        self.entity_id = entity_id("text", self._attr_name)

    @property
    def native_value(self) -> str:
        """Return the saved link."""
        link = self.coordinator._afa_link
        return link.url if link else ""

    async def async_set_value(self, value: str) -> None:
        """Save the link and use its rate, or remove it."""
        await self.coordinator.async_set_afa_link(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the link, and how its last fetch went."""
        link = self.coordinator._afa_link
        return {
            "current_url": link.url if link else "(not set)",
            "default_url": AFA_AUTO_FETCH_API_URL,
            # The default server's rate is never used: TNB's own file comes first.
            "effective_url": link.url if link and _is_own_server(link.url) else None,
            "note": (
                "The AFA rate from this link is used instead of TNB's, and fetched "
                "again every week. Leave empty to use TNB's rate."
            ),
            "problem": self.coordinator._afa_link_problem,
            "last_fetched": link.fetched_at if link else None,
        }
