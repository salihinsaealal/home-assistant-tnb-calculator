"""TNB Calculator integration for Home Assistant."""
import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.components.webhook import async_register, async_unregister
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from . import websocket
from .cards import async_register_cards, async_unregister_cards
from .const import (
    CONF_IMPORT_ENTITY,
    CONF_REPLACED_EXPORT,
    CONF_REPLACED_IMPORT,
    DOMAIN,
    WEBHOOK_ID,
)
from .entity import GROUP_OF, create_devices, solar_wanted
from .sensor import TNBDataCoordinator, refusal, threshold_issue_id

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.BUTTON,
    Platform.NUMBER,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Service schemas
SERVICE_COMPARE_BILL_SCHEMA = vol.Schema({
    vol.Required("actual_bill"): cv.positive_float,
    vol.Optional("month"): vol.All(vol.Coerce(int), vol.Range(min=1, max=12)),
    vol.Optional("year"): vol.All(vol.Coerce(int), vol.Range(min=2020, max=2030)),
})

SERVICE_RESET_STORAGE_SCHEMA = vol.Schema({
    vol.Required("confirm"): cv.string,
})

SERVICE_SET_IMPORT_ENERGY_VALUES_SCHEMA = vol.Schema({
    vol.Required("import_total"): cv.positive_float,
    vol.Optional("distribution", default="auto"): vol.In([
        "auto",
        "peak_only", 
        "offpeak_only", 
        "proportional", 
        "manual"
    ]),
    vol.Optional("import_peak"): cv.positive_float,
    vol.Optional("import_offpeak"): cv.positive_float,
})

SERVICE_SET_EXPORT_ENERGY_VALUES_SCHEMA = vol.Schema({
    vol.Required("export_total"): cv.positive_float,
})

SERVICE_ADJUST_IMPORT_ENERGY_VALUES_SCHEMA = vol.Schema({
    vol.Required("import_adjustment"): vol.Coerce(float),
    vol.Optional("distribution", default="auto"): vol.In([
        "auto",
        "peak_only", 
        "offpeak_only", 
        "proportional", 
        "manual"
    ]),
    vol.Optional("peak_adjustment"): vol.Coerce(float),
    vol.Optional("offpeak_adjustment"): vol.Coerce(float),
})

SERVICE_ADJUST_EXPORT_ENERGY_VALUES_SCHEMA = vol.Schema({
    vol.Required("export_adjustment"): vol.Coerce(float),
})

SERVICE_SET_AFA_RATE_SCHEMA = vol.Schema({
    vol.Required("afa_rate"): vol.All(
        vol.Coerce(float), 
        vol.Range(min=-1, max=1)
    ),
})

SERVICE_RESET_TARIFF_RATES_SCHEMA = vol.Schema({
    vol.Required("confirm"): cv.string,
})

SERVICE_FETCH_AFA_RATE_SCHEMA = vol.Schema({
    vol.Optional("api_url"): cv.url,
})

SERVICE_FETCH_ALL_RATES_SCHEMA = vol.Schema({
    vol.Optional("api_url"): cv.url,
})

SERVICE_CALIBRATE_NEM_BALANCE_SCHEMA = vol.Schema({
    vol.Required("nem_balance_kwh"): vol.All(
        vol.Coerce(float),
        vol.Range(min=0),
    ),
})

SERVICE_CALIBRATE_MONTHLY_COST_SCHEMA = vol.Schema({
    vol.Required("actual_cost"): vol.All(
        vol.Coerce(float),
        vol.Range(min=0),
    ),
    vol.Optional("month"): vol.All(vol.Coerce(int), vol.Range(min=1, max=12)),
    vol.Optional("year"): vol.All(vol.Coerce(int), vol.Range(min=2020, max=2030)),
})

SERVICE_SYNC_SCHEMA = vol.Schema({
    vol.Required("cycle"): vol.In(["current", "last"]),
    vol.Optional("billed_import"): vol.All(
        vol.Coerce(float), vol.Range(min=0, max=100000)
    ),
    vol.Optional("billed_export"): vol.All(
        vol.Coerce(float), vol.Range(min=0, max=100000)
    ),
    vol.Optional("mark"): cv.string,
    vol.Optional("entry_id"): cv.string,
})

SERVICE_UNDO_SYNC_SCHEMA = vol.Schema({
    vol.Required("cycle"): vol.In(["current", "last"]),
    vol.Optional("entry_id"): cv.string,
})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what all entries share."""
    websocket.async_register(hass)
    await async_register_cards(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up TNB Calculator from a config entry."""
    _LOGGER.info("Setting up TNB Calculator integration")
    # Deleting the last entry removes the cards, and adding one must restore them.
    await async_register_cards(hass)

    try:
        # Merge data and options. Options win; None in the options means cleared.
        options = entry.options
        config = {**entry.data, **options}
        config["entry_id"] = entry.entry_id

        # Validate required entities exist before forwarding to platforms
        import_entity = config.get(CONF_IMPORT_ENTITY)
        if import_entity:
            state = hass.states.get(import_entity)
            if state is None:
                _LOGGER.warning("Import entity %s not found, will retry setup", import_entity)
                raise ConfigEntryNotReady(f"Import entity {import_entity} not available yet")

        # Initialize coordinator and perform first refresh before forwarding platforms
        coordinator = TNBDataCoordinator(hass, config)
        await coordinator.async_config_entry_first_refresh()

        saved = await coordinator.async_is_saved()
        # Nothing below waits. Before this, nothing listened for changes.
        changed = entry.options != options
        if saved:
            _finish_replacements(hass, entry, options)
        entry.async_on_unload(entry.add_update_listener(async_reload_entry))
        if changed:
            hass.config_entries.async_schedule_reload(entry.entry_id)

        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN][entry.entry_id] = {
            "coordinator": coordinator,
            "config": config,
        }

        # Before the platforms, so that each entity finds its device
        create_devices(hass, entry, {
            GROUP_OF[key]
            for key in coordinator.sensor_definitions
            if solar_wanted(hass, entry, key)
        })

        # Set up platforms
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        
        # Register services
        async def handle_compare_bill(call: ServiceCall) -> None:
            """Handle the compare_with_bill service call."""
            actual_bill = call.data["actual_bill"]
            month = call.data.get("month")
            year = call.data.get("year")
            
            # Find the coordinator for this entry
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for bill comparison")
                return
            
            coordinator = coordinator_data["coordinator"]
            
            # Get calculated cost
            calculated_cost = coordinator.data.get("total_cost_tou", 0.0)
            if calculated_cost == 0.0:
                calculated_cost = coordinator.data.get("total_cost_non_tou", 0.0)
            
            # Store actual bill amount for historical tracking
            coordinator.bring_up_to_date()
            if month is not None and year is not None:
                month_key = f"{year}-{month:02d}"
                if month_key in coordinator._historical_months:
                    coordinator._historical_months[month_key]["actual_cost"] = actual_bill
            else:
                # Store on current monthly data
                if hasattr(coordinator, "_monthly_data"):
                    coordinator._monthly_data["actual_cost"] = actual_bill
            await coordinator._save_monthly_data()
            
            # Calculate difference
            difference = calculated_cost - actual_bill
            percentage_diff = (difference / actual_bill * 100) if actual_bill > 0 else 0
            
            # Log the comparison
            _LOGGER.info(
                "Bill Comparison - Actual: MYR %.2f, Calculated: MYR %.2f, Difference: MYR %.2f (%.1f%%)",
                actual_bill, calculated_cost, difference, percentage_diff
            )
            
            # Create persistent notification
            await hass.services.async_call(
                "persistent_notification",
                "create",
                {
                    "title": "TNB Bill Comparison",
                    "message": f"""**Bill Comparison Results**

Actual Bill: MYR {actual_bill:.2f}
Calculated: MYR {calculated_cost:.2f}
Difference: MYR {difference:.2f} ({percentage_diff:+.1f}%)

{"✅ Calculation is accurate!" if abs(percentage_diff) < 5 else "⚠️ Significant difference detected"}

Monthly Import: {coordinator.data.get('import_energy', 0):.2f} kWh
Monthly Export: {coordinator.data.get('export_energy', 0):.2f} kWh
""",
                    "notification_id": "tnb_bill_comparison",
                },
            )
            await coordinator.async_refresh()
        
        # Register the service
        hass.services.async_register(
            DOMAIN,
            "compare_with_bill",
            handle_compare_bill,
            schema=SERVICE_COMPARE_BILL_SCHEMA,
        )

        async def handle_reset_storage(call: ServiceCall) -> None:
            """Handle clearing stored integration data."""
            confirmation = call.data.get("confirm", "").strip().upper()
            if confirmation != "RESET":
                raise HomeAssistantError("Confirmation string must be 'RESET'")

            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for reset_storage")
                return

            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_reset_storage()
            _LOGGER.info("TNB Calculator data reset requested via service")
            await coordinator.async_refresh()

        hass.services.async_register(
            DOMAIN,
            "reset_storage",
            handle_reset_storage,
            schema=SERVICE_RESET_STORAGE_SCHEMA,
        )
        
        async def handle_set_import_energy_values(call: ServiceCall) -> None:
            """Handle setting exact import energy values."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for set_import_energy_values")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_set_energy_values(call)
        
        hass.services.async_register(
            DOMAIN,
            "set_import_energy_values",
            handle_set_import_energy_values,
            schema=SERVICE_SET_IMPORT_ENERGY_VALUES_SCHEMA,
        )
        
        async def handle_adjust_import_energy_values(call: ServiceCall) -> None:
            """Handle adjusting import energy values with offsets."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for adjust_import_energy_values")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_adjust_import_energy_values(call)
        
        hass.services.async_register(
            DOMAIN,
            "adjust_import_energy_values",
            handle_adjust_import_energy_values,
            schema=SERVICE_ADJUST_IMPORT_ENERGY_VALUES_SCHEMA,
        )
        
        async def handle_set_export_energy_values(call: ServiceCall) -> None:
            """Handle setting exact export values."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for set_export_energy_values")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_set_export_values(call)
        
        hass.services.async_register(
            DOMAIN,
            "set_export_energy_values",
            handle_set_export_energy_values,
            schema=SERVICE_SET_EXPORT_ENERGY_VALUES_SCHEMA,
        )
        
        async def handle_adjust_export_energy_values(call: ServiceCall) -> None:
            """Handle adjusting export energy values."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for adjust_export_energy_values")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_adjust_export_energy_values(call)
        
        hass.services.async_register(
            DOMAIN,
            "adjust_export_energy_values",
            handle_adjust_export_energy_values,
            schema=SERVICE_ADJUST_EXPORT_ENERGY_VALUES_SCHEMA,
        )
        
        async def handle_set_afa_rate(call: ServiceCall) -> None:
            """Handle manual AFA rate setting."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for set_afa_rate")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            afa_rate = call.data.get("afa_rate")
            await coordinator.async_set_afa_rate(afa_rate=afa_rate)
        
        hass.services.async_register(
            DOMAIN,
            "set_afa_rate",
            handle_set_afa_rate,
            schema=SERVICE_SET_AFA_RATE_SCHEMA,
        )
        
        async def handle_reset_tariff_rates(call: ServiceCall) -> None:
            """Handle resetting tariff rates to defaults."""
            confirmation = call.data.get("confirm", "").strip().upper()
            if confirmation != "RESET":
                raise HomeAssistantError("Confirmation string must be 'RESET'")
            
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for reset_tariff_rates")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_reset_tariff_rates()
            _LOGGER.info("TNB Calculator tariff rates reset to defaults via service")
        
        hass.services.async_register(
            DOMAIN,
            "reset_tariff_rates",
            handle_reset_tariff_rates,
            schema=SERVICE_RESET_TARIFF_RATES_SCHEMA,
        )
        
        async def handle_fetch_afa_rate(call: ServiceCall) -> None:
            """Handle fetching AFA rate from /afa/simple API."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for fetch_afa_rate")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            api_url = call.data.get("api_url")
            success = await coordinator.async_fetch_afa_rate(api_url=api_url)
            
            if not success:
                raise HomeAssistantError("Failed to fetch AFA rate from API")
            
            _LOGGER.info("TNB Calculator AFA rate fetched from API via service")
        
        hass.services.async_register(
            DOMAIN,
            "fetch_afa_rate",
            handle_fetch_afa_rate,
            schema=SERVICE_FETCH_AFA_RATE_SCHEMA,
        )
        
        async def handle_fetch_all_rates(call: ServiceCall) -> None:
            """Handle fetching all tariff rates from /complete API."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for fetch_all_rates")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            api_url = call.data.get("api_url")
            success = await coordinator.async_fetch_all_rates(api_url=api_url)
            
            if not success:
                raise HomeAssistantError("Failed to fetch all rates from API")
            
            _LOGGER.info("TNB Calculator all tariff rates fetched from API via service")
        
        hass.services.async_register(
            DOMAIN,
            "fetch_all_rates",
            handle_fetch_all_rates,
            schema=SERVICE_FETCH_ALL_RATES_SCHEMA,
        )
        
        async def handle_calibrate_nem_balance(call: ServiceCall) -> None:
            """Handle setting the persistent NEM credit balance."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for calibrate_nem_balance")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            nem_balance = call.data["nem_balance_kwh"]
            await coordinator.async_calibrate_nem_balance(nem_balance)
            _LOGGER.info("NEM credit balance calibrated to %.4f kWh", nem_balance)
        
        hass.services.async_register(
            DOMAIN,
            "calibrate_nem_balance",
            handle_calibrate_nem_balance,
            schema=SERVICE_CALIBRATE_NEM_BALANCE_SCHEMA,
        )
        
        async def handle_calibrate_monthly_cost(call: ServiceCall) -> None:
            """Handle setting the actual cost for current or historical month."""
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for calibrate_monthly_cost")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            actual_cost = call.data["actual_cost"]
            month = call.data.get("month")
            year = call.data.get("year")
            coordinator.bring_up_to_date()
            
            if month is not None and year is not None:
                # Update a specific historical month
                month_key = f"{year}-{month:02d}"
                if month_key in coordinator._historical_months:
                    coordinator._historical_months[month_key]["actual_cost"] = actual_cost
                    _LOGGER.info("Calibrated historical month %s actual cost to MYR %.2f", month_key, actual_cost)
                else:
                    _LOGGER.warning("Historical month %s not found, cannot calibrate", month_key)
                    raise HomeAssistantError(f"No historical data for {month_key}. Available months: {list(coordinator._historical_months.keys())}")
            else:
                # Update current month — store as override on monthly_data
                if hasattr(coordinator, "_monthly_data"):
                    coordinator._monthly_data["actual_cost"] = actual_cost
                    _LOGGER.info("Calibrated current month actual cost to MYR %.2f", actual_cost)
            
            await coordinator._save_monthly_data()
            await coordinator.async_refresh()
        
        hass.services.async_register(
            DOMAIN,
            "calibrate_monthly_cost",
            handle_calibrate_monthly_cost,
            schema=SERVICE_CALIBRATE_MONTHLY_COST_SCHEMA,
        )
        
        async def handle_sync_with_tnb(call: ServiceCall) -> None:
            """Handle taking over TNB's usage by the hour."""
            # With several homes, the one that was set up last has the action.
            coordinator_data = hass.data[DOMAIN].get(call.data.get("entry_id", entry.entry_id))
            if not coordinator_data or "coordinator" not in coordinator_data:
                raise refusal("sync_stopped")
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_sync_with_tnb(
                call.data["cycle"],
                call.data.get("billed_import"),
                call.data.get("billed_export"),
                call.data.get("mark"),
            )
        
        hass.services.async_register(
            DOMAIN,
            "sync_with_tnb",
            handle_sync_with_tnb,
            schema=SERVICE_SYNC_SCHEMA,
        )
        
        async def handle_undo_sync(call: ServiceCall) -> None:
            """Handle going back to the meter's own usage."""
            # With several homes, the one that was set up last has the action.
            coordinator_data = hass.data[DOMAIN].get(call.data.get("entry_id", entry.entry_id))
            if not coordinator_data or "coordinator" not in coordinator_data:
                raise refusal("sync_stopped")
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            await coordinator.async_undo_sync(call.data["cycle"])
        
        hass.services.async_register(
            DOMAIN,
            "undo_sync",
            handle_undo_sync,
            schema=SERVICE_UNDO_SYNC_SCHEMA,
        )
        
        # Register webhook for tariff updates
        async def handle_tariff_webhook(hass: HomeAssistant, webhook_id: str, request) -> None:
            """Handle incoming webhook for tariff rate updates."""
            try:
                data = await request.json()
            except Exception as ex:
                _LOGGER.error("Invalid JSON in tariff webhook: %s", ex)
                return
            
            coordinator_data = hass.data[DOMAIN].get(entry.entry_id)
            if not coordinator_data or "coordinator" not in coordinator_data:
                _LOGGER.error("Could not find TNB Calculator coordinator for webhook")
                return
            
            coordinator: TNBDataCoordinator = coordinator_data["coordinator"]
            success = await coordinator.async_update_tariff_from_webhook(data)
            
            if success:
                _LOGGER.info("Tariff rates updated via webhook")
            else:
                _LOGGER.warning("Webhook tariff update failed - check payload format")
        
        # Generate unique webhook ID per entry
        webhook_id = f"{WEBHOOK_ID}_{entry.entry_id}"
        async_register(
            hass,
            DOMAIN,
            "TNB Calculator Tariff Webhook",
            webhook_id,
            handle_tariff_webhook,
        )
        
        # Store webhook ID for cleanup
        hass.data[DOMAIN][entry.entry_id]["webhook_id"] = webhook_id
        
        # Log webhook URL for user
        webhook_url = f"{hass.config.external_url or hass.config.internal_url}/api/webhook/{webhook_id}"
        _LOGGER.info("TNB Calculator tariff webhook registered: %s", webhook_url)

        coordinator.start_rate_checks(entry)
        coordinator.fill_hours_later(entry)
        coordinator.watch_tnb(entry)
        coordinator.correct_past_later(entry)
        return True

    except ConfigEntryNotReady:
        raise
    except Exception as ex:
        _LOGGER.error("Error setting up TNB Calculator: %s", ex, exc_info=True)
        raise ConfigEntryNotReady(f"Failed to set up TNB Calculator: {ex}") from ex


def _finish_replacements(
    hass: HomeAssistant, entry: ConfigEntry, used: Mapping[str, Any]
) -> None:
    """Remove the options that note a replaced meter, now that the file has the result.

    Otherwise a downgrade to 4.5.0, which drops "moved_at" from the file, and a
    later upgrade would move the old meter's data over newer data. `used` are the
    options of this setup: a replacement noted since then stays.
    """
    notes = (CONF_REPLACED_IMPORT, CONF_REPLACED_EXPORT)
    hass.config_entries.async_update_entry(
        entry,
        options={
            key: value
            for key, value in entry.options.items()
            if key not in notes or value != used.get(key)
        },
    )


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options change."""
    _LOGGER.info("Reloading TNB Calculator integration due to options change")
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove what an entry leaves behind: a dismissed notice, and with the last
    entry the cards resource.
    """
    ir.async_delete_issue(hass, DOMAIN, threshold_issue_id(entry.entry_id))
    if all(
        other.entry_id == entry.entry_id
        for other in hass.config_entries.async_entries(DOMAIN)
    ):
        await async_unregister_cards(hass)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.info("Unloading TNB Calculator integration")

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        entry_data = hass.data[DOMAIN].get(entry.entry_id, {})
        # First, because services and the webhook can still change something
        # until this ends. Nothing below waits.
        if "coordinator" in entry_data:
            await entry_data["coordinator"].async_stop()

        # Unregister webhook
        webhook_id = entry_data.get("webhook_id")
        if webhook_id:
            async_unregister(hass, webhook_id)
            _LOGGER.debug("Unregistered tariff webhook: %s", webhook_id)
        
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok
