"""The devices the entities are grouped into."""
from __future__ import annotations

from inspect import get_annotations, signature

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.util import slugify

from .const import CONF_EXPORT_ENTITY, CONF_VERSION, DEFAULT_NAME, DOMAIN

# PARENT is the device every entity was on up to 4.5.1. It keeps its identifier.
PARENT, BILL, ENERGY, TODAY, SOLAR, RATES = "", "bill", "energy", "today", "solar", "rates"
GROUP_NAMES = {
    BILL: "Bill",
    ENERGY: "Energy",
    TODAY: "Today",
    SOLAR: "Solar",
    RATES: "Rates & AFA",
}

# Every entity key (unique_id without "{entry_id}_") and its group
GROUP_OF: dict[str, str] = {
    "day_status": PARENT,
    "period_status": PARENT,
    "peak_period": PARENT,
    "holiday_today": PARENT,
    "high_usage_alert": PARENT,
    "storage_health": PARENT,
    "cached_holidays_count": PARENT,
    "last_update": PARENT,
    "integration_uptime": PARENT,
    "validation_status": PARENT,
    "configuration_scenario": PARENT,
    "spike_detected": PARENT,
    "accept_spike_reading": PARENT,
    "billing_start_day": PARENT,
    "billing_start_day_status": PARENT,
    "monthly_bill": BILL,
    "total_cost_tou": BILL,
    "total_cost_non_tou": BILL,
    "peak_cost": BILL,
    "off_peak_cost": BILL,
    "charge_generation_peak": BILL,
    "charge_generation_offpeak": BILL,
    "charge_afa": BILL,
    "charge_capacity": BILL,
    "charge_network": BILL,
    "charge_retailing": BILL,
    "charge_ict": BILL,
    "charge_service_tax": BILL,
    "charge_kwtbb": BILL,
    "rebate_insentif": BILL,
    "predicted_monthly_cost": BILL,
    "predicted_monthly_kwh": BILL,
    "predicted_from_trend": BILL,
    "predicted_from_history": BILL,
    "prediction_confidence": BILL,
    "prediction_method": BILL,
    "daily_average_cost": BILL,
    "days_remaining": BILL,
    "import_energy": ENERGY,
    "import_peak_energy": ENERGY,
    "import_offpeak_energy": ENERGY,
    "net_energy": ENERGY,
    "daily_average_kwh": ENERGY,
    "tier_status": ENERGY,
    "today_import_kwh": TODAY,
    "today_net_kwh": TODAY,
    "today_cost_tou": TODAY,
    "today_cost_non_tou": TODAY,
    "today_import_peak_kwh": TODAY,
    "today_import_offpeak_kwh": TODAY,
    "export_energy": SOLAR,
    "today_export_kwh": SOLAR,
    "nem_excess_kwh": SOLAR,
    "rebate_nem_peak": SOLAR,
    "rebate_nem_offpeak": SOLAR,
    "rebate_nem_capacity": SOLAR,
    "rebate_nem_network": SOLAR,
    "rate_nem_peak": SOLAR,
    "rate_nem_offpeak": SOLAR,
    "rate_import": RATES,
    "rate_capacity": RATES,
    "rate_network": RATES,
    "rate_ict": RATES,
    "rate_generation_peak": RATES,
    "rate_generation_offpeak": RATES,
    "rate_afa": RATES,
    "tariff_source": RATES,
    "tariff_last_updated": RATES,
    "afa_optimization_savings": RATES,
    "afa_weird_zone": RATES,
    "afa_value_zone": RATES,
    "afa_explanation": RATES,
    "ideal_import_kwh": RATES,
    "ideal_import_kwh_tou": RATES,
    "ideal_import_kwh_non_tou": RATES,
    "savings_if_ideal_kwh": RATES,
    "afa_threshold": RATES,
    "afa_rate": RATES,
    "use_tnb_afa_rate": RATES,
    "afa_api_url": RATES,
    "auto_fetch_tariffs": RATES,
}


def device_info(entry_id: str, key: str) -> DeviceInfo:
    """Return the device of the entity with this key.

    create_devices() links the groups to the parent.
    """
    group = GROUP_OF[key]
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_{group}" if group else entry_id)},
        name=f"{DEFAULT_NAME} {GROUP_NAMES[group]}" if group else DEFAULT_NAME,
        manufacturer="Cikgu Saleh",
        model="TNB Calculator",
        sw_version=CONF_VERSION,
    )


def entity_id(platform: str, name: str) -> str:
    """Return the ID that a new entity asks for.

    Left to itself, Home Assistant may put the device's name in front of it.
    An entity that is registered already keeps the ID it has.
    """
    return f"{platform}.{slugify(name)}"


# The private value of Home Assistant's Entity that KeepsName overrides
NAME_CACHE_SHAPE = "tuple[str | None, str | None] | None"


def has_name_cache(cls: type) -> bool:
    """Return whether the class declares the name cache in the shape known here.

    Any other shape, or one that cannot be read, is left alone: a wrong value
    there would break every state write, while long names break nothing.
    """
    try:
        try:
            # Python 3.14: as text, so that no annotation has to be evaluated
            from annotationlib import Format, get_annotations as read_as_text
        except ImportError:
            annotations = get_annotations(cls)
        else:
            annotations = read_as_text(cls, format=Format.STRING)
        return str(annotations.get("_cached_friendly_name")) == NAME_CACHE_SHAPE
    except Exception:  # whatever goes wrong, leave the names to Home Assistant
        return False


class KeepsName:
    """Keep the shown name of an entity in a group as it was on the one device.

    Newer Home Assistant puts the device's name in front of a name that does not
    start with it: "TNB Calculator Bill TNB Calculator Monthly Bill". It has no
    public way to stop that, so this fills the cache it takes the name from.
    Older versions have no such cache, and then this class does nothing.
    """

    if has_name_cache(Entity):

        @property
        def _cached_friendly_name(self) -> tuple[str, str] | None:
            """Return (name, shown name), or None to let Home Assistant decide."""
            entry = self.registry_entry
            # The parent's name leads every entity name, and a user's own name wins.
            if self.device_info["name"] == DEFAULT_NAME or (entry and entry.name):
                return None
            return (self.name, self.name)

        @_cached_friendly_name.setter
        def _cached_friendly_name(self, value: tuple[str, str] | None) -> None:
            """Ignore what Home Assistant worked out."""


def solar_wanted(hass: HomeAssistant, entry: ConfigEntry, key: str) -> bool:
    """Return whether to add this entity.

    A home without an export sensor gets no solar entities, but keeps the ones
    it already has. All of those are sensors.
    """
    if GROUP_OF[key] != SOLAR:
        return True
    # An export sensor cleared in Configure is None in the options.
    if {**entry.data, **entry.options}.get(CONF_EXPORT_ENTITY):
        return True
    unique_id = f"{entry.entry_id}_{key}"
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id) is not None


def create_devices(hass: HomeAssistant, entry: ConfigEntry, groups: set[str]) -> None:
    """Create the parent device and then those of the groups.

    A new one takes the parent's area. Later the area is the user's to change.
    """
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, **device_info(entry.entry_id, "day_status")
    )
    # Home Assistant 2024.12 only links by identifier; newer ones deprecate that.
    if "via_device_id" in signature(registry.async_get_or_create).parameters:
        link = {"via_device_id": parent.id}
    else:
        link = {"via_device": (DOMAIN, entry.entry_id)}
    known = {
        identifier
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
        for identifier in device.identifiers
    }
    for group in GROUP_NAMES:
        if group not in groups:
            continue
        # Any key of the group gives the same device.
        key = next(key for key, of in GROUP_OF.items() if of == group)
        info = device_info(entry.entry_id, key)
        device = registry.async_get_or_create(
            config_entry_id=entry.entry_id, **info, **link
        )
        if parent.area_id and not info["identifiers"] & known:
            registry.async_update_device(device.id, area_id=parent.area_id)
