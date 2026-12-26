"""Sensor platform for TNB Calculator integration."""
import asyncio
import copy
import json
import logging
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlsplit

import aiohttp
import voluptuous as vol

from homeassistant.components.sensor import PLATFORM_SCHEMA, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_NAME,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    issue_registry as ir,
)
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from .const import (
    CALENDARIFIC_BASE_URL,
    CALENDARIFIC_HOLIDAYS_ENDPOINT,
    CONF_CALENDARIFIC_API_KEY,
    CONF_COUNTRY,
    CONF_EXPORT_ENTITY,
    CONF_IMPORT_ENTITY,
    CONF_REPLACED_EXPORT,
    CONF_REPLACED_IMPORT,
    CONF_SOLAR_POWER,
    CONF_YEAR,
    CONF_BILLING_START_DAY,
    DEFAULT_NAME,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    BASE_SENSOR_TYPES,
    TOU_SENSOR_TYPES,
    # Tariff constants
    TARIFF_SOURCE_DEFAULT,
    TARIFF_SOURCE_MANUAL,
    TARIFF_SOURCE_API,
    TARIFF_SOURCE_WEBHOOK,
    CONF_TARIFF_API_URL,
    TARIFF_API_TIMEOUT,
    # Auto-fetch constants
    AUTO_FETCH_API_URL,
    AFA_AUTO_FETCH_API_URL,
    AUTO_FETCH_ENABLED_KEY,
    TNB_RATES_URL,
)
from .cycle import Cycle, configured_day, from_450, new_cycle, next_cycle, with_day
from .entity import KeepsName, device_info, entity_id, solar_wanted
from .rates import (
    BUILT_IN,
    MAX_AFA_RATE,
    MAX_THRESHOLD_KWH,
    AfaLink,
    Published,
    Threshold,
    UserAfa,
    UserThreshold,
    afa_for,
    last_day_of_threshold,
    merge,
    parse_complete,
    parse_rates_js,
    threshold_for,
)
from .readings import (
    MeterState,
    Pending,
    Span,
    allocate,
    migrate,
    resolve,
    step,
    to_kwh,
)
from .tariff import Bill, MonthRule, Rates, RuleFor, calculate_bill

_LOGGER = logging.getLogger(__name__)

PEAK_DAYS = {0, 1, 2, 3, 4}  # Monday to Friday
PEAK_START = time(14, 0)  # 2PM
PEAK_END = time(22, 0)    # 10PM
NEAR_LIMIT_KWH = 50  # the High Usage Alert starts this far below the threshold
NEW_YEARS_DAY = "New Year's Day"

# Storage constants
STORAGE_VERSION = 1
STORAGE_KEY = "tnb_calculator_monthly_data"

HOLIDAY_RETRY_DELAY = timedelta(hours=1)
RATE_RETRY_DELAY = timedelta(hours=1)  # of the weekly fetches
AFA_LINK_MAX_AGE = timedelta(days=7)

# The daily check of TNB's rates
RATE_CHECK_INTERVAL = timedelta(hours=1)  # does nothing until the last success is old
RATE_CHECK_MAX_AGE = timedelta(hours=24)
RATE_CHECK_TIMEOUT = 15  # seconds, for each of the two sources
RATE_CHECK_MAX_BYTES = 100 * 1024  # TNB's file has 15 KB

METERS = ("import", "export")
# A restart or a short drop is not worth a warning on the cards.
SHORT_SILENCE = timedelta(minutes=15)
USAGE_KEYS = ("total_kwh", "peak_kwh", "offpeak_kwh", "export_kwh")  # in a history entry
# (peak, off-peak) kWh by meter and local day
Shares = Dict[str, Dict[date, Tuple[float, float]]]
# After a longer time than this the clock is probably wrong, so the cycles
# in between are skipped instead of closed one by one.
MAX_CATCH_UP = timedelta(days=366)
HISTORY_MONTHS = 12
# The parts of the tariff overrides that the user's own AFA rate or the link's hides
# in the file. The link's rate also hides "afa_url".
COVERED_KEYS = ("afa_rate", "source", "last_updated")

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_IMPORT_ENTITY): cv.entity_id,
        vol.Optional(CONF_EXPORT_ENTITY): cv.entity_id,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_CALENDARIFIC_API_KEY): cv.string,
        vol.Optional(CONF_COUNTRY, default="MY"): cv.string,
        vol.Optional(CONF_YEAR): cv.positive_int,
    }
)


def _is_number(value: Any) -> bool:
    """Whether a value from JSON can be calculated with."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _is_usage(entry: Any) -> bool:
    """Whether the kWh of a history entry can be calculated with."""
    return isinstance(entry, dict) and all(
        _is_number(entry.get(key, 0.0)) for key in USAGE_KEYS
    )


def storage_key(import_entity: str) -> str:
    """Return the key of the storage file that belongs to an import meter."""
    storage_id = import_entity.replace(".", "_").replace("sensor_", "")
    return f"{STORAGE_KEY}_{storage_id}"


def _failed_recently(failed_at: Optional[datetime]) -> bool:
    """Whether a weekly fetch has to wait before it tries again."""
    return failed_at is not None and (
        timedelta(0) <= dt_util.now() - failed_at < RATE_RETRY_DELAY
    )


def _is_own_server(url: Any) -> bool:
    """Whether a rate from there counts. The default server only repeats TNB's."""
    try:
        host = urlsplit(url or "").hostname
    except (ValueError, TypeError, AttributeError):  # not a URL
        return False
    return host not in (None, urlsplit(AUTO_FETCH_API_URL).hostname)


def _object(data: Any, key: str) -> Dict[str, Any]:
    """Return an object inside stored data, or an empty one if it is damaged."""
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


async def async_has_moved(hass: HomeAssistant, import_entity: str, at: str) -> bool:
    """Whether the data of the replaced meter is in this meter's file already."""
    data = await Store(hass, STORAGE_VERSION, storage_key(import_entity)).async_load()
    return _object(data, "ext").get("moved_at") == at


def _moved_storage(old: Any, own: Any, import_entity: str, at: str) -> Dict[str, Any]:
    """Return the storage of a new import meter that takes over from the old one.

    Everything comes from the old meter's file, except the meter's baseline. The
    new meter's own file, if it has one, adds the months that the old one lacks.
    """
    data = dict(old or own or {})
    history = {**_object(own, "historical_months"), **_object(old, "historical_months")}
    data["historical_months"] = {
        key: history[key] for key in sorted(history)[-HISTORY_MONTHS:]
    }
    data["monthly_data"] = {
        key: value
        for key, value in _object(data, "monthly_data").items()
        if key != "import_last"
    }
    ext = _object(data, "ext")
    data["ext"] = {
        **ext,
        # Without a baseline: the next reading becomes it and counts nothing.
        "meters": {
            **_object(ext, "meters"), "import": MeterState(import_entity).to_dict()
        },
        "silent": {
            key: since
            for key, since in _object(ext, "silent").items()
            if key != "import"
        },
        "moved_at": at,
    }
    return data


def _log_dropped_jump(prefix: str, meter: Optional[MeterState]) -> None:
    """Log the energy that goes with an old meter, because nobody can count it any more."""
    if meter and meter.pending:
        _LOGGER.warning(
            "The jump of %.3f kWh on the old %s meter was not answered before the "
            "meter was replaced or removed, so it is not counted",
            meter.pending.kwh, prefix,
        )


def threshold_issue_id(entry_id: Optional[str]) -> str:
    """Return the ID of the notice that the threshold is not confirmed."""
    return f"threshold_unconfirmed_{entry_id}"


def _check_tariffs(tariffs: Any) -> None:
    """Raise ValueError unless the cost calculation can use these tariffs.

    Everything is optional, but what is there must have the right type.
    """
    def section(parent: Any, key: str, name: str) -> Dict[str, Any]:
        value = parent.get(key, {})
        if not isinstance(value, dict):
            raise ValueError(f"{name} is not an object")
        return value

    def numbers(parent: Any, keys: Tuple[str, ...], name: str) -> None:
        if not isinstance(parent, dict):
            raise ValueError(f"{name} is not an object")
        for key in keys:
            if key in parent and not _is_number(parent[key]):
                raise ValueError(f"{name}.{key} is not a number")

    if not isinstance(tariffs, dict):
        raise ValueError("tariffs is not an object")
    for model, rates in (
        ("non_tou", ("generation",)),
        ("tou", ("generation_peak", "generation_offpeak")),
    ):
        values = section(tariffs, model, model)
        numbers(values, ("threshold_kwh",), model)
        for tier in ("tier1", "tier2"):
            name = f"{model}.{tier}"
            numbers(section(values, tier, name), rates, name)
    numbers(
        section(tariffs, "shared", "shared"),
        ("capacity", "network", "retailing"),
        "shared",
    )
    ict_tiers = tariffs.get("ict_tiers", [])
    if not isinstance(ict_tiers, list):
        raise ValueError("ict_tiers is not a list")
    for tier in ict_tiers:
        numbers(tier, ("min_kwh", "max_kwh", "rate_rm"), "ict_tiers")


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the TNB Calculator sensors."""
    coordinator: TNBDataCoordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]

    sensors = [
        TNBSensor(
            coordinator,
            sensor_type,
            sensor_config["name"],
            sensor_config.get("unit"),
            sensor_config.get("device_class"),
            sensor_config.get("state_class"),
            sensor_config.get("entity_category"),
            config_entry.entry_id,
        )
        for sensor_type, sensor_config in coordinator.sensor_definitions.items()
        if solar_wanted(hass, config_entry, sensor_type)
    ]
    
    # Add billing start day helper entities
    billing_day_number = TNBBillingStartDayNumber(
        coordinator,
        config_entry,
    )
    sensors.append(billing_day_number)

    billing_day_status = TNBBillingStartDayStatusSensor(
        coordinator,
        config_entry,
    )
    sensors.append(billing_day_status)

    async_add_entities(sensors)
    
    # If auto-fetch was enabled before restart, re-fetch from API
    # (unless the first update has just tried that)
    if coordinator.auto_fetch_enabled and not coordinator.rate_fetch_waiting():
        _LOGGER.info("Auto-fetch was enabled - refreshing tariffs from API")
        await coordinator.async_toggle_auto_fetch(enabled=True)


class TNBDataCoordinator(DataUpdateCoordinator):
    """TNB Calculator data coordinator."""

    def __init__(self, hass: HomeAssistant, config: Dict[str, Any]) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_UPDATE_INTERVAL),
        )
        self.config = config
        self._import_entity = config.get(CONF_IMPORT_ENTITY)
        self._export_entity = config.get(CONF_EXPORT_ENTITY)
        self._api_key = config.get(CONF_CALENDARIFIC_API_KEY)
        self._country = config.get(CONF_COUNTRY, "MY")
        self._year = config.get(CONF_YEAR, dt_util.now().year)
        self._billing_start_day = configured_day(config.get(CONF_BILLING_START_DAY))

        self._tou_enabled = bool(self._api_key)
        self.sensor_definitions = dict(BASE_SENSOR_TYPES)
        if self._tou_enabled:
            self.sensor_definitions.update(TOU_SENSOR_TYPES)

        self._state: Dict[str, Any] = {}
        self._last_update: Optional[datetime] = None
        
        # Tariff API configuration (optional)
        self._tariff_api_url = config.get(CONF_TARIFF_API_URL)
        
        # Setup persistent storage with stable identifier
        # Use import entity as stable key so data survives delete/re-add
        if self._import_entity:
            key = storage_key(self._import_entity)
        else:
            _LOGGER.warning("No import entity configured, using default storage")
            key = f"{STORAGE_KEY}_default"
        
        self._store = Store(hass, STORAGE_VERSION, key)
        self._entry_id = config.get('entry_id')
        _LOGGER.debug("Using storage key: %s", key)
        self._monthly_data_loaded = False
        self._holiday_data_loaded = False
        self._historical_months: Dict[str, Dict[str, float]] = {}
        self._last_calculated_cost = 0.0
        self._daily_data: Dict[str, Any] = {}
        self._daily_data_loaded = False
        self._integration_start_time = dt_util.now()
        self._last_successful_update = None
        self._validation_errors: list[str] = []
        self._last_validation_status: str = "OK"
        self._nem_credit_balance_kwh: float = 0.0  # Persistent NEM excess rolling balance
        
        # Fetched rates and the webhook's. The user's own AFA rate is not here
        # but in _user_afa: the source "manual" is only in the file, for 4.5.x.
        self._tariff_overrides: Dict[str, Any] = {
            "afa_rate": None,           # None = the rate of each month
            "source": TARIFF_SOURCE_DEFAULT,
            "last_updated": None,
        }
        
        # Auto-fetch tariffs state (experimental feature)
        self._auto_fetch_enabled: bool = False
        self._auto_fetch_last_error: Optional[str] = None

        # Data that 4.5.0 does not know, stored under "ext"
        self._cycle: Cycle = new_cycle(dt_util.now().date(), self._billing_start_day)
        # A meter is missing until its first reading.
        self._meters: Dict[str, MeterState] = {}
        # The meters that gave no reading at the last check, with the time of the
        # last one (None if there was none). Not used for bills, only to say so.
        self._silent: Dict[str, Optional[str]] = {}
        # When each meter last gave a reading, since the start
        self._read_at: Dict[str, datetime] = {}
        # The silent meters that had a reading before the start, while that is so
        # short ago that they may only be starting too. Stored, because the next
        # start can come before that time is over.
        self._starting: set[str] = set()
        # The cycle that closed last, which late energy can still change:
        # Cycle.to_dict() with "key" (its history entry), "nem_added" (its share
        # of the NEM balance), "nem_locked" (the user has set the balance since),
        # "tou" (it was billed on the ToU tariff), and the "user_threshold" and
        # "afa_override" it was billed with, or null.
        self._closed: Optional[Dict[str, Any]] = None
        self._published: Published = BUILT_IN
        self._published_at: Optional[str] = None
        self._user_threshold: Optional[UserThreshold] = None
        self._user_afa: Optional[UserAfa] = None
        # Which replacements of the import and export meter are done (their "at")
        self._moved_at: Optional[str] = None
        self._export_replaced_at: Optional[str] = None
        # The link in the text field, with its rate
        self._afa_link: Optional[AfaLink] = None
        # Why its last fetch failed, and when; not stored
        self._afa_link_problem: Optional[str] = None
        self._afa_link_failed_at: Optional[datetime] = None
        # Where the API rate in the overrides was fetched from. "api_url" cannot
        # tell: it is the URL that was named last, also by saving a link.
        self._afa_url: Optional[str] = None

        # The names of the dates in the holiday cache, by ISO date. A file from
        # 4.5.x has none until the next daily fetch.
        self._holiday_names: Dict[str, str] = {}

        self._saved_data: Optional[Dict[str, Any]] = None  # what the file holds
        self._save_lock = asyncio.Lock()  # held while the file is written
        self._stopped = False  # the entry was unloaded
        self._holiday_fetch_failed_at: Optional[datetime] = None
        self._rate_fetch_failed_at: Optional[datetime] = None  # the weekly one
        # Why each source of TNB's rates was last not usable, by URL
        self._rate_problems: Dict[str, str] = {}

    async def _load_entry_id_data(self) -> Any:
        """Return the data that an old version stored under the entry's ID, if any."""
        if not self._entry_id:
            return None
        old_store = Store(self.hass, STORAGE_VERSION, f"{STORAGE_KEY}_{self._entry_id}")
        old_data = await old_store.async_load()
        if old_data and "monthly_data" not in old_data and "month" in old_data and "year" in old_data:
            # Old format - monthly data was stored directly
            _LOGGER.info("Converting old storage format to new format")
            return {
                "monthly_data": old_data,
                "holiday_cache": {},
                "last_holiday_fetch": None,
            }
        return old_data

    async def _take_over_storage(
        self, own_data: Any, old_entity: str, at: str
    ) -> Dict[str, Any]:
        """Move everything from the replaced import meter's file to this meter's.

        One write of the whole file, so a stop leaves either no change or all of
        it. The old file is only read.
        """
        old_store = Store(self.hass, STORAGE_VERSION, storage_key(old_entity))
        old_data = await old_store.async_load() or await self._load_entry_id_data()
        data = _moved_storage(old_data, own_data, self._import_entity, at)
        await self._store.async_save(data)
        _LOGGER.info(
            "The import meter %s was replaced by %s: totals, history and settings are kept",
            old_entity, self._import_entity,
        )
        meters = _object(_object(old_data or own_data, "ext"), "meters")
        try:
            _log_dropped_jump("import", MeterState.from_dict(meters.get("import")))
        except ValueError:  # none stored, or damaged
            pass
        return data

    async def async_is_saved(self) -> bool:
        """Whether the file really holds the data; a failed write is only logged."""
        store = Store(self.hass, STORAGE_VERSION, self._store.key)
        return await store.async_load() == self._saved_data

    async def _load_monthly_data(self, force_reload: bool = False) -> None:
        """Load monthly data from storage."""
        if self._monthly_data_loaded and not force_reload:
            return
            
        stored_data = await self._store.async_load()
        self._saved_data = copy.deepcopy(stored_data)
        
        replaced = self.config.get(CONF_REPLACED_IMPORT)
        if replaced and _object(stored_data, "ext").get("moved_at") != replaced["at"]:
            stored_data = await self._take_over_storage(
                stored_data, replaced["from"], replaced["at"]
            )
        elif not stored_data:
            # Try migration from old entry_id-based storage if new storage is empty
            stored_data = await self._load_entry_id_data()
            if stored_data:
                _LOGGER.info("Successfully migrated data from old storage. Saving to new location.")
                await self._store.async_save(stored_data)
        
        if stored_data:
            _LOGGER.debug("Loaded monthly data from storage: %s", stored_data)
            monthly_data = stored_data.get("monthly_data", {})
            
            # Only load monthly_data if it has required keys
            if monthly_data and "month" in monthly_data and "year" in monthly_data:
                # Migration: Add billing_start_day if missing
                if "billing_start_day" not in monthly_data:
                    monthly_data["billing_start_day"] = 1
                    _LOGGER.info("Migrated monthly_data: added billing_start_day=1")
                
                # Migration: Add billing_month and billing_year if missing
                if "billing_month" not in monthly_data or "billing_year" not in monthly_data:
                    # Use calendar month/year as billing period for existing data
                    monthly_data["billing_month"] = monthly_data["month"]
                    monthly_data["billing_year"] = monthly_data["year"]
                    _LOGGER.info("Migrated monthly_data: added billing_month=%d, billing_year=%d",
                                monthly_data["billing_month"], monthly_data["billing_year"])
                
                # Migration: Add spike detection fields if missing (v4.4.9+)
                now_ts = dt_util.now().isoformat()
                monthly_data.setdefault("import_last_ts", now_ts)
                monthly_data.setdefault("export_last_ts", now_ts)
                monthly_data.setdefault("import_consecutive_rejections", 0)
                monthly_data.setdefault("export_consecutive_rejections", 0)
                monthly_data.setdefault("import_spike_blocked", False)
                monthly_data.setdefault("export_spike_blocked", False)
                monthly_data.setdefault("import_spike_blocked_value", 0.0)
                monthly_data.setdefault("export_spike_blocked_value", 0.0)
                
                # Migration: Add calibration structure if missing
                if "calibration" not in monthly_data:
                    monthly_data["calibration"] = {
                        "import_baseline": 0.0,
                        "peak_baseline": 0.0,
                        "offpeak_baseline": 0.0,
                        "export_baseline": 0.0,
                        "last_calibrated": None,
                        "distribution_method": None,
                    }
                    _LOGGER.info("Migrated monthly_data: added calibration structure")
                
                self._monthly_data = monthly_data
            else:
                _LOGGER.debug("No valid monthly data in storage, will create new bucket")
            
            # Load holiday cache from storage
            if not self._holiday_data_loaded:
                raw_cache = stored_data.get("holiday_cache", {})
                self._holiday_cache = self._recent_holidays(raw_cache, dt_util.now().year)
                pruned = len(raw_cache) - len(self._holiday_cache)
                if pruned > 0:
                    _LOGGER.info("Pruned %d stale holiday entries from earlier years", pruned)
                self._last_holiday_fetch = stored_data.get("last_holiday_fetch")
                self._holiday_data_loaded = True
                _LOGGER.debug("Loaded %d holidays from storage, last fetch: %s", 
                             len(self._holiday_cache), self._last_holiday_fetch)
            
            # Load historical data
            self._historical_months = stored_data.get("historical_months", {})
            if not isinstance(self._historical_months, dict):
                _LOGGER.warning("Ignoring stored history that is not an object")
                self._historical_months = {}
            
            # Load persistent NEM credit balance
            self._nem_credit_balance_kwh = stored_data.get("nem_credit_balance_kwh", 0.0)
            
            # Migration: Add billing_start_day to historical months
            migrated_count = 0
            for month_key, month_data in self._historical_months.items():
                if isinstance(month_data, dict) and "billing_start_day" not in month_data:
                    month_data["billing_start_day"] = 1
                    migrated_count += 1
            
            if migrated_count > 0:
                _LOGGER.info("Migrated %d historical months with billing_start_day=1", migrated_count)
            
            _LOGGER.debug("Loaded %d months of historical data", len(self._historical_months))
            
            # Load daily data
            self._daily_data = stored_data.get("daily_data", {})
            if self._daily_data and "date" in self._daily_data:
                _LOGGER.debug("Loaded daily data for %s", self._daily_data["date"])
            self._daily_data_loaded = True
            
            # Load tariff overrides
            stored_tariff = stored_data.get("tariff_overrides", {})
            if stored_tariff:
                self._tariff_overrides = {
                    "afa_rate": stored_tariff.get("afa_rate"),
                    "tariffs": stored_tariff.get("tariffs"),
                    "source": stored_tariff.get("source", TARIFF_SOURCE_DEFAULT),
                    "last_updated": stored_tariff.get("last_updated"),
                    "effective_date": stored_tariff.get("effective_date"),
                    "api_url": stored_tariff.get("api_url"),
                }
                if self._tariff_overrides["tariffs"] is not None:
                    try:
                        _check_tariffs(self._tariff_overrides["tariffs"])
                    except (ValueError, OverflowError) as ex:
                        _LOGGER.warning("Ignoring stored tariffs that cannot be used: %s", ex)
                        self._tariff_overrides["tariffs"] = None
                if self._tariff_overrides.get("afa_rate") is not None:
                    _LOGGER.debug("Loaded tariff override - AFA rate: %s (source: %s)", 
                                 self._tariff_overrides["afa_rate"],
                                 self._tariff_overrides["source"])
            
            # Load auto-fetch state
            self._auto_fetch_enabled = stored_data.get(AUTO_FETCH_ENABLED_KEY, False)
            if self._auto_fetch_enabled:
                _LOGGER.info("Auto-fetch tariffs is enabled - will fetch from API on startup")

            self._load_ext(stored_data.get("ext"))
        else:
            self._holiday_cache = {}
            self._last_holiday_fetch = None
            self._historical_months = {}
            self._daily_data = {}
            self._daily_data_loaded = True
            # tariff_overrides already initialized in __init__ with defaults

        replaced = self.config.get(CONF_REPLACED_EXPORT)
        if replaced and self._export_replaced_at != replaced["at"]:
            self._forget_meter("export")
            self._export_replaced_at = replaced["at"]
        self._monthly_data_loaded = True

    def _forget_meter(self, prefix: str) -> None:
        """Drop a meter's baseline and pending jump, so its next reading counts nothing."""
        _log_dropped_jump(prefix, self._meters.pop(prefix, None))
        self._forget_silence(prefix)
        getattr(self, "_monthly_data", {}).pop(f"{prefix}_last", None)

    def _forget_silence(self, prefix: str) -> None:
        """Forget when a meter was read, because it reads now or is another one."""
        self._silent.pop(prefix, None)
        self._read_at.pop(prefix, None)
        self._starting.discard(prefix)

    def _load_ext(self, ext: Any) -> None:
        """Load the data that 4.5.0 does not know.

        4.5.0 drops "ext" when it saves, so a missing one means that the 4.5.0
        fields are newer and are migrated again. A damaged part is treated the
        same way, or gets its default; it never stops the setup.
        """
        if not isinstance(ext, dict):
            ext = {}

        def read(name: str, data: Any, parse: Callable[[Any], Any], default: Any) -> Any:
            if data is None:
                return default
            try:
                return parse(data)
            except Exception as ex:  # damaged data must not stop the setup
                _LOGGER.warning("Ignoring damaged stored data (%s): %s", name, ex)
                return default

        def mapping(data: Any) -> Dict[str, Any]:
            if not isinstance(data, dict):
                raise ValueError(f"expected an object, got {type(data).__name__}")
            return data

        def timestamp(data: Any) -> str:
            datetime.fromisoformat(data)
            return data

        def text(data: Any) -> str:
            if not isinstance(data, str):
                raise ValueError(f"expected text, got {type(data).__name__}")
            return data

        def names(data: Any) -> Dict[str, str]:
            return {day: text(name) for day, name in mapping(data).items()}

        def silent(data: Any) -> Dict[str, Optional[str]]:
            meters = {key: mapping(data)[key] for key in METERS if key in mapping(data)}
            for since in meters.values():
                if since is not None and datetime.fromisoformat(since).tzinfo is None:
                    raise ValueError("a time without a zone")
            return meters

        def afa_rate(data: Any) -> float:
            if not _is_number(data) or not -1 <= data <= 1:
                raise ValueError("not a rate")
            return data

        def covered_afa(data: Any) -> Dict[str, Any]:
            covered = {key: data[key] for key in COVERED_KEYS}
            if covered["afa_rate"] is not None:
                afa_rate(covered["afa_rate"])
            if covered["last_updated"] is not None:
                timestamp(covered["last_updated"])
            if covered["source"] not in (
                TARIFF_SOURCE_DEFAULT, TARIFF_SOURCE_API, TARIFF_SOURCE_WEBHOOK
            ):
                raise ValueError("unknown source")
            if "afa_url" in data:
                url = data["afa_url"]
                covered["afa_url"] = None if url is None else text(url)
            return covered

        def closed_cycle(data: Any) -> Dict[str, Any]:
            Cycle.from_dict(data)
            if (
                not isinstance(data["key"], str)
                or not _is_number(data["nem_added"])
                or not isinstance(data["nem_locked"], bool)
                or not isinstance(data.get("tou", False), bool)
            ):
                raise ValueError("unusable values")
            data = dict(data)
            for name, parse in (
                ("user_threshold", UserThreshold.from_dict),
                ("afa_override", afa_rate),
            ):
                try:
                    if data.get(name) is not None:
                        parse(data[name])
                except Exception as ex:  # the present setting is used instead
                    _LOGGER.warning(
                        "Ignoring damaged stored data (%s of the closed cycle): %s", name, ex
                    )
                    del data[name]
            return data

        cycle = read("cycle", ext.get("cycle"), Cycle.from_dict, None)
        if cycle is None:
            cycle = read(
                "billing period",
                getattr(self, "_monthly_data", None),
                from_450,
                new_cycle(dt_util.now().date(), self._billing_start_day),
            )
        self._cycle = cycle

        meters = read("meters", ext.get("meters"), mapping, {})
        self._meters = {}
        for prefix in METERS:
            meter = read(f"{prefix} meter", meters.get(prefix), MeterState.from_dict, None)
            if meter is not None:
                self._meters[prefix] = meter

        stored_silence = read("silent meters", ext.get("silent"), silent, None)
        self._silent = stored_silence or {}
        if "starting" not in ext:
            # 5.0.1 also stored when a meter last moved, which is not its last reading.
            self._silent = dict.fromkeys(self._silent)
        self._starting = {
            prefix for prefix in read("starting meters", ext.get("starting"), list, [])
            if prefix in METERS and prefix in self._silent
        }

        self._closed = read("closed cycle", ext.get("closed"), closed_cycle, None)
        # Merged, or old stored rates would hide newer built-in ones.
        self._published = read(
            "published rates",
            ext.get("published"),
            lambda data: merge(
                BUILT_IN, Published.from_dict(data), keep_later_period=True
            ),
            BUILT_IN,
        )
        self._published_at = read("published_at", ext.get("published_at"), timestamp, None)
        self._user_threshold = read(
            "threshold", ext.get("user_threshold"), UserThreshold.from_dict, None
        )
        self._moved_at = read("moved_at", ext.get("moved_at"), timestamp, None)
        self._export_replaced_at = read(
            "export_replaced_at", ext.get("export_replaced_at"), timestamp, None
        )

        self._holiday_names = self._recent_holidays(
            read("holiday names", ext.get("holiday_names"), names, {}),
            dt_util.now().year,
        )

        afa_url = ext.get("afa_url")
        if "afa_url" not in ext and self._tariff_overrides.get("source") == TARIFF_SOURCE_API:
            afa_url = self._tariff_overrides.get("api_url")
        self._afa_url = read("AFA rate URL", afa_url, text, None)

        self._user_afa = read(
            "own AFA rate", ext.get("user_afa"), UserAfa.from_dict, None
        )
        stored = self._tariff_overrides
        # Of the link's rate, for 4.5.x, see _storage_data()
        is_copy = (
            stored.get("source") == TARIFF_SOURCE_API
            and "afa_link" in ext
            and ext.get("covered_afa") is not None
        )
        is_manual = stored.get("source") == TARIFF_SOURCE_MANUAL
        if is_copy:
            self._afa_url = None
        if is_copy or is_manual:
            if is_manual and self._user_afa is None and stored.get("afa_rate") is not None:
                # Set in 4.5.x, or set here and then saved by 4.5.x
                at = read(
                    "time of the manual AFA rate",
                    stored.get("last_updated"),
                    timestamp,
                    dt_util.now().isoformat(),
                )
                self._user_afa = read(
                    "manual AFA rate",
                    {"rate": stored["afa_rate"], "at": at},
                    UserAfa.from_dict,
                    None,
                )
            covered = read(
                "rate below the own one or the link's",
                ext.get("covered_afa"),
                covered_afa,
                {**self._no_afa_rate(), "last_updated": None},
            )
            self._afa_url = covered.pop("afa_url", self._afa_url)
            self._tariff_overrides = {**stored, **covered}
        if "api_url" in ext:  # the file can have the link's instead
            self._tariff_overrides["api_url"] = read(
                "URL named last", ext["api_url"], text, None
            )

        # Last, because the rate that an own one covers can be the link's.
        if "afa_link" in ext:
            self._afa_link = read("AFA link", ext["afa_link"], AfaLink.from_dict, None)
            return
        # The text field of 4.5.x, which also showed the URL of the last fetch
        stored = self._tariff_overrides
        url = stored.get("api_url")
        if not _is_own_server(url) or urlsplit(url).path.rstrip("/").endswith("/complete"):
            return
        link = {"url": url}
        fetched = stored.get("source") == TARIFF_SOURCE_API and self._afa_url == url
        if fetched:
            link["rate"] = read(
                "rate of the AFA link", stored.get("afa_rate"), afa_rate, None
            )
        if link.get("rate") is not None:  # without one, the link is fetched at once
            link["fetched_at"] = read(
                "time of the AFA link's rate", stored.get("last_updated"), timestamp, None
            )
        self._afa_link = read("AFA link of 4.5.x", link, AfaLink.from_dict, None)
        if fetched and self._afa_link:
            self._drop_fetched_afa()

    def _no_afa_rate(self) -> Dict[str, Any]:
        """Return what the tariff overrides hold when they have no AFA rate."""
        source = TARIFF_SOURCE_API if self._auto_fetch_enabled else TARIFF_SOURCE_DEFAULT
        return {"afa_rate": None, "source": source}

    def _drop_fetched_afa(self) -> None:
        """Remove a rate that the service fetched from the user's own server."""
        if self._tariff_overrides.get("source") == TARIFF_SOURCE_API and _is_own_server(
            self._afa_url
        ):
            self._tariff_overrides = {**self._tariff_overrides, **self._no_afa_rate()}
            self._afa_url = None

    def _storage_data(self) -> Dict[str, Any]:
        """Return a copy of everything that is stored.

        4.5.0 must still be able to read the file: its keys keep their meaning,
        and all newer data goes under "ext".
        """
        overrides, covered, afa_url = self._tariff_overrides, None, self._afa_url
        if self._uses_afa_link():
            # 4.5.x finds the link's rate here, as one that it fetched itself.
            covered = {
                **{key: overrides.get(key) for key in COVERED_KEYS}, "afa_url": afa_url,
            }
            afa_url = self._afa_link.url
            overrides = {
                **overrides,
                "afa_rate": self._afa_link.rate,
                "source": TARIFF_SOURCE_API,
                "last_updated": self._afa_link.fetched_at,
            }
        elif self._user_afa:
            # 4.5.x finds the user's own rate here. What it covers goes to "ext".
            covered = {key: overrides.get(key) for key in COVERED_KEYS}
            overrides = {
                **overrides,
                "afa_rate": self._user_afa.rate,
                "source": TARIFF_SOURCE_MANUAL,
                "last_updated": self._user_afa.at,
            }
        # The text field of 4.5.x, where the next upgrade finds the link. A rate from
        # a called URL needs that URL there: 4.5.x fetches from it again.
        if self._afa_link and not (
            self._has_called_rate() and overrides.get("source") == TARIFF_SOURCE_API
        ):
            overrides = {**overrides, "api_url": self._afa_link.url}
        return copy.deepcopy({
            "monthly_data": self._monthly_data,
            "holiday_cache": getattr(self, "_holiday_cache", {}),
            "last_holiday_fetch": getattr(self, "_last_holiday_fetch", None),
            "historical_months": self._historical_months,
            "daily_data": self._daily_data,
            "tariff_overrides": overrides,
            AUTO_FETCH_ENABLED_KEY: self._auto_fetch_enabled,
            "nem_credit_balance_kwh": self._nem_credit_balance_kwh,
            "ext": {
                "cycle": self._cycle.to_dict(),
                "meters": {
                    prefix: meter.to_dict() for prefix, meter in self._meters.items()
                },
                "silent": self._silent,
                "starting": sorted(self._starting),
                "closed": self._closed,
                # Not stored until TNB's rates were fetched, or a stored copy
                # would hide the newer built-in rates of a later release.
                "published": (
                    None if self._published == BUILT_IN else self._published.to_dict()
                ),
                "published_at": self._published_at,
                "user_threshold": (
                    self._user_threshold.to_dict() if self._user_threshold else None
                ),
                "user_afa": self._user_afa.to_dict() if self._user_afa else None,
                "covered_afa": covered,
                # Also without a link, or "api_url" would be taken over again.
                "afa_link": self._afa_link.to_dict() if self._afa_link else None,
                "moved_at": self._moved_at,
                "export_replaced_at": self._export_replaced_at,
                "afa_url": afa_url,
                "api_url": self._tariff_overrides.get("api_url"),
                "holiday_names": self._holiday_names,
            },
        })

    async def _save_monthly_data(self, only_changes: bool = False) -> None:
        """Save all data to storage; with only_changes, not if the file has it already."""
        async with self._save_lock:
            # After an unload the file belongs to the next coordinator.
            if self._stopped or not hasattr(self, "_monthly_data"):
                return
            if only_changes and self._storage_data() == self._saved_data:
                return
            await self._write_storage()

    async def _write_storage(self) -> None:
        """Write the file. The caller holds the save lock."""
        storage_data = self._storage_data()
        await self._store.async_save(storage_data)
        self._saved_data = storage_data
        _LOGGER.debug("Saved data to storage: monthly + daily + %d holidays + %d historical months",
                     len(storage_data["holiday_cache"]),
                     len(storage_data["historical_months"]))

    async def async_reset_storage(self) -> None:
        """Clear stored data and reset runtime counters."""
        _LOGGER.info("Resetting TNB Calculator storage and runtime buffers")

        now = dt_util.now()

        # Reset caches and counters
        self._holiday_cache = {}
        self._holiday_names = {}
        self._holiday_data_loaded = True
        self._last_holiday_fetch = None
        self._historical_months = {}
        self._cycle = new_cycle(now.date(), self._billing_start_day)
        self._closed = None
        # Without a baseline: the next reading becomes it and counts nothing.
        self._meters = {
            prefix: MeterState(entity_id)
            for prefix, entity_id in self._meter_entities().items()
        }
        self._monthly_data = self._create_month_bucket(now)
        self._monthly_data_loaded = True
        self._daily_data = self._create_day_bucket(now)
        self._daily_data_loaded = True
        self._last_calculated_cost = 0.0
        self._validation_errors = []
        self._last_validation_status = "OK"
        self._nem_credit_balance_kwh = 0.0

        # Overwritten, not removed first: without a file, a stop here would bring
        # back the data of a replaced meter.
        await self._save_monthly_data()

    async def _async_update_data(self) -> Dict[str, Any]:
        """Fetch data from Home Assistant entities and calculate TNB costs."""
        try:
            self._validation_errors = []
            now = dt_util.now()
            
            # Update configuration in case options changed via reconfigure
            self._import_entity = self.config.get(CONF_IMPORT_ENTITY, self._import_entity)
            self._export_entity = self.config.get(CONF_EXPORT_ENTITY, self._export_entity)
            self._api_key = self.config.get(CONF_CALENDARIFIC_API_KEY)
            self._billing_start_day = configured_day(self.config.get(CONF_BILLING_START_DAY))
            self._tou_enabled = bool(self._api_key)

            # Load stored data (only the first update reads the file)
            await self._load_monthly_data()
            if self._billing_start_day != self._cycle.configured_day:
                self._cycle = with_day(self._cycle, self._billing_start_day, now.date())

            # Fetch holidays daily. First, because new rates below close a
            # finished cycle, which needs them to divide its last energy.
            if self._tou_enabled:
                await self._fetch_holidays_if_needed(now)
            if self._stopped:
                # Unloaded during the fetch above. The next load counts the energy.
                return self.data or {}

            if self._afa_link_is_due(now):
                await self._fetch_afa_link(refresh=False)
                if self._stopped:
                    return self.data or {}

            # If AFA source is API (simple endpoint) and full auto-fetch is disabled,
            # refresh AFA-only rate from /afa/simple at most once per week.
            # Not when the user has named the link since: that is fetched above,
            # and its rate takes this one's place.
            if (
                not self._auto_fetch_enabled
                and self._tariff_overrides.get("source") == TARIFF_SOURCE_API
                and not self._link_was_named_last()
            ):
                last_updated_str = self._tariff_overrides.get("last_updated")
                afa_should_refresh = False
                if not last_updated_str:
                    afa_should_refresh = True
                else:
                    try:
                        last_updated_dt = dt_util.parse_datetime(last_updated_str)
                        if last_updated_dt is None:
                            afa_should_refresh = True
                        else:
                            if now - last_updated_dt >= timedelta(days=7):
                                afa_should_refresh = True
                    except Exception:  # pragma: no cover - defensive
                        afa_should_refresh = True

                if afa_should_refresh and not self.rate_fetch_waiting():
                    # Priority: configured URL > last-used URL > hardcoded fallback
                    base_url = self._tariff_api_url or self._tariff_overrides.get("api_url")
                    if base_url:
                        # Normalise to AFA simple endpoint: strip known paths, then append /afa/simple
                        # Handles both .../afa/simple and .../complete sources.
                        base = (
                            base_url
                            .replace("/afa/simple", "")
                            .replace("/complete", "")
                            .rstrip("/")
                        )
                        afa_api_url = f"{base}/afa/simple"
                    else:
                        afa_api_url = AFA_AUTO_FETCH_API_URL

                    _LOGGER.info(
                        "AFA rate source is API and value is stale or missing - "
                        "refreshing from %s (weekly interval)",
                        afa_api_url
                    )
                    success = await self.async_fetch_afa_rate(
                        api_url=afa_api_url, refresh=False
                    )
                    self._rate_fetch_failed_at = None if success else dt_util.now()
                    if not success:
                        _LOGGER.warning(
                            "Weekly AFA auto-fetch refresh failed - keeping existing AFA rate"
                        )

            # If auto-fetch is enabled, refresh full tariffs from /complete at most once per week
            if self._auto_fetch_enabled:
                last_updated_str = self._tariff_overrides.get("last_updated")
                should_refresh = False
                if not last_updated_str:
                    should_refresh = True
                else:
                    try:
                        last_updated_dt = dt_util.parse_datetime(last_updated_str)
                        if last_updated_dt is None:
                            should_refresh = True
                        else:
                            # Refresh if more than 7 days have passed since last update
                            if now - last_updated_dt >= timedelta(days=7):
                                should_refresh = True
                    except Exception:  # pragma: no cover - defensive
                        should_refresh = True

                if should_refresh and not self.rate_fetch_waiting():
                    _LOGGER.info(
                        "Auto-fetch is enabled and tariffs are stale or missing - "
                        "refreshing from API (weekly interval)"
                    )
                    success = await self.async_toggle_auto_fetch(
                        enabled=True, refresh=False
                    )
                    self._rate_fetch_failed_at = None if success else dt_util.now()
                    if not success:
                        _LOGGER.warning(
                            "Weekly auto-fetch refresh failed - keeping existing tariffs"
                        )

            is_holiday = False
            if self._stopped:
                return self.data or {}
            now = dt_util.now()  # the fetches above can take a while
            if self._tou_enabled:
                is_holiday = await self._is_holiday(now)

            # Notes a missing or unavailable import meter in the validation status.
            self._get_entity_state(self._import_entity, "Import entity", is_optional=False)

            # Nothing below waits until the data is saved, so a service call
            # cannot save a new baseline without the energy that belongs to it.
            self._take_readings(now)
            self._update_notices()
            await self._save_monthly_data(only_changes=True)

            self._state["timestamp"] = now

            # Get monthly totals
            monthly_import = self._round_usage(self._monthly_data["import_total"])
            monthly_export = self._monthly_data["export_total"]
            monthly_peak = self._monthly_data["import_peak"]
            monthly_offpeak = self._monthly_data["import_offpeak"]

            # Determine day status (Weekday/Weekend/Holiday)
            if is_holiday:
                day_status = "Holiday"
            elif now.weekday() >= 5:  # Saturday=5, Sunday=6
                day_status = "Weekend"
            else:
                day_status = "Weekday"
            
            # Determine period status (Peak/Off-Peak with reason)
            is_peak = self._is_peak_period(now, is_holiday)
            if is_peak:
                period_status = "Peak"
            else:
                # Show reason for off-peak
                if is_holiday:
                    period_status = "Off-Peak (Holiday)"
                elif now.weekday() >= 5:
                    period_status = "Off-Peak (Weekend)"
                else:
                    # Weekday but outside peak hours (before 2PM or after 10PM)
                    period_status = "Off-Peak"

            current_billing_day = self._cycle.active_day
            pending_billing_day = self._billing_start_day if self._billing_start_day != current_billing_day else None

            result: Dict[str, Any] = {
                "import_energy": self._round_energy(monthly_import),
                "export_energy": self._round_energy(monthly_export),
                "net_energy": self._round_energy(monthly_import - monthly_export),
                "day_status": day_status,
                "period_status": period_status,
                "last_update": now.isoformat(),
                "current_month": now.strftime("%Y-%m"),
                "billing_start_day": current_billing_day,
                "billing_start_day_active": current_billing_day,
                "billing_start_day_configured": self._billing_start_day,
                "billing_start_day_pending": pending_billing_day,
                "monthly_reset_day": current_billing_day,  # Deprecated, kept for compatibility
                "is_holiday": is_holiday,
            }

            # Always calculate non-ToU costs
            non_tou_costs = self._calculate_non_tou_costs(monthly_import, monthly_export)
            result["total_cost_non_tou"] = non_tou_costs["total_cost"]
            
            # Track NEM excess from both calculation paths
            nem_excess_kwh_current = 0.0
            
            # Calculate ToU costs if enabled
            if self._tou_enabled:
                result["import_peak_energy"] = self._round_energy(monthly_peak)
                result["import_offpeak_energy"] = self._round_energy(monthly_offpeak)
                tou_costs = self._calculate_tou_costs(
                    monthly_peak,
                    monthly_offpeak,
                    monthly_export,
                )
                result["total_cost_tou"] = tou_costs["total_cost"]
                nem_excess_kwh_current = tou_costs.get("nem_excess_kwh", 0.0)
                # Add detailed ToU breakdown
                result.update(tou_costs)
            else:
                # ToU not enabled - set to None (shows as "unavailable")
                result["total_cost_tou"] = None
                nem_excess_kwh_current = non_tou_costs.get("nem_excess_kwh", 0.0)
                # Add non-ToU breakdown for peak/off-peak cost sensors
                result["peak_cost"] = non_tou_costs.get("peak_cost", 0.0)
                result["off_peak_cost"] = non_tou_costs.get("off_peak_cost", 0.0)

            # NEM excess: current month excess + persistent balance from prior months
            persistent_nem_balance = getattr(self, "_nem_credit_balance_kwh", 0.0)
            result["nem_excess_kwh"] = round(nem_excess_kwh_current + persistent_nem_balance, 4)

            # Store last calculated cost for historical tracking
            self._last_calculated_cost = result.get("total_cost_tou" if self._tou_enabled else "total_cost_non_tou", 0.0)
            
            # Monthly bill sensor: state = current month cost, attributes = historical months
            result["monthly_bill"] = self._last_calculated_cost
            
            # Calculate predictions
            prediction_data = self._calculate_predictions(now, monthly_import, monthly_peak, monthly_offpeak, monthly_export)
            result.update(prediction_data)
            
            # Calculate optimization sensors (AFA sweet spot analysis)
            optimization_data = self._calculate_optimization_data()
            result["ideal_import_kwh"] = optimization_data["ideal_import_kwh"]
            result["ideal_import_kwh_tou"] = optimization_data["ideal_import_kwh_tou"]
            result["ideal_import_kwh_non_tou"] = optimization_data["ideal_import_kwh_non_tou"]
            result["savings_if_ideal_kwh"] = optimization_data["savings_if_ideal_kwh"]
            result["afa_optimization_savings"] = optimization_data["afa_optimization_savings"]
            result["afa_weird_zone"] = "on" if optimization_data["afa_weird_zone"] else "off"
            result["afa_value_zone"] = "on" if optimization_data["afa_value_zone"] else "off"
            # For afa_explanation, keep state as short zone label (normal/weird/value/stay_put/above_threshold)
            # and expose full human-readable explanation via attributes.
            result["afa_explanation"] = optimization_data["optimization_zone"]
            # Store full optimization data for sensor attributes
            result["_optimization_data"] = optimization_data
            
            # Add daily usage sensors
            daily_import = self._daily_data.get("import_total", 0.0)
            daily_export = self._daily_data.get("export_total", 0.0)
            daily_peak = self._daily_data.get("import_peak", 0.0)
            daily_offpeak = self._daily_data.get("import_offpeak", 0.0)
            
            result["today_import_kwh"] = self._round_energy(daily_import)
            result["today_export_kwh"] = self._round_energy(daily_export)
            result["today_net_kwh"] = self._round_energy(daily_import - daily_export)
            result["today_import_peak_kwh"] = self._round_energy(daily_peak)
            result["today_import_offpeak_kwh"] = self._round_energy(daily_offpeak)
            
            # Calculate today's costs
            daily_non_tou_costs = self._calculate_non_tou_costs(daily_import, daily_export)
            result["today_cost_non_tou"] = daily_non_tou_costs["total_cost"]
            
            if self._tou_enabled:
                daily_tou_costs = self._calculate_tou_costs(daily_peak, daily_offpeak, daily_export)
                result["today_cost_tou"] = daily_tou_costs["total_cost"]
            else:
                # ToU not enabled - set to None (shows as "unavailable")
                result["today_cost_tou"] = None
            
            # Binary sensors for automations
            result["peak_period"] = "on" if self._is_peak_period(now, is_holiday) else "off"
            result["holiday_today"] = "on" if is_holiday else "off"
            
            threshold = self.current_threshold().value
            result["high_usage_alert"] = (
                "on" if monthly_import >= threshold - NEAR_LIMIT_KWH else "off"
            )
            
            # Tier status (energy costs more above tier_kwh, normally 1500)
            tier_kwh = self._rates().tier_kwh
            if threshold and monthly_import <= threshold:
                tier_status = f"Below {threshold:g} kWh"
            elif monthly_import <= tier_kwh:
                tier_status = f"{threshold:g}-{tier_kwh:g} kWh"
            else:
                tier_status = f"Above {max(threshold, tier_kwh):g} kWh"
            result["tier_status"] = tier_status
            
            # Configuration scenario sensor
            scenario_data = self._determine_configuration_scenario()
            result["configuration_scenario"] = scenario_data["state"]
            result["configuration_scenario_details"] = scenario_data["attributes"]
            
            # Diagnostic sensors
            result["storage_health"] = self._check_storage_health()
            result["cached_holidays_count"] = sum(
                date_str.startswith(f"{now.year}-") for date_str in self._holiday_cache
            )
            holidays_by_year: Dict[str, list[str]] = {}
            for date_str in sorted(self._holiday_cache.keys()):
                year = date_str[:4]
                holidays_by_year.setdefault(year, []).append(date_str)
            result["cached_holidays"] = holidays_by_year
            result["cached_holidays_last_fetch"] = self._last_holiday_fetch
            result["last_update"] = now.isoformat()
            
            # Calculate uptime in hours
            uptime_delta = now - self._integration_start_time
            uptime_hours = uptime_delta.total_seconds() / 3600
            result["integration_uptime"] = round(uptime_hours, 2)
            result["validation_status"] = (
                "; ".join(self._validation_errors) if self._validation_errors else "OK"
            )
            self._last_validation_status = result["validation_status"]

            # Mark successful update
            self._last_successful_update = now

            # Spike detection status (for button entity and sensor attributes)
            pending = {meter: self.pending_jump(meter) for meter in METERS}
            for meter, jump in pending.items():
                result[f"{meter}_spike_blocked"] = jump is not None
                result[f"{meter}_spike_blocked_value"] = jump.to_value if jump else 0.0
                result[f"{meter}_consecutive_rejections"] = jump.checks if jump else 0
            result["spike_detected"] = "on" if any(pending.values()) else "off"

            return result

        except Exception as ex:
            raise UpdateFailed(f"Error updating TNB data: {ex}") from ex

    def card_data(self) -> Dict[str, Any]:
        """Return what the dashboard cards cannot learn from entity states.

        Everything is as of the last update, so that it agrees with the sensors.
        It changes nothing. Any signed-in user can read it: no API key, and not
        the AFA link's URL or problem. Call it only when there is data.
        """
        updated = self._last_successful_update
        cycle, month = self._cycle, self._monthly_data
        # At midnight the cycle can be over before the next update closes it.
        day = min(max(updated.date(), cycle.start), cycle.end)
        usage = self._round_usage(month["import_total"])
        exported = month["export_total"]
        has_export = bool(self._export_entity)
        meters = self._meter_entities()

        if self._tou_enabled:
            billed = self._round_usage(month["import_peak"] + month["import_offpeak"])
            peak_kwh = month["import_peak"]
        else:
            billed, peak_kwh = usage, None
        bill, rates, _ = self._calculate_costs(
            billed, exported, peak_kwh, cycle, day, None
        )

        tier = 1 if billed > rates.tier_kwh else 0
        is_peak, free_day, holiday = False, None, None
        peak_rate, offpeak_rate, rate_now = None, None, rates.general[tier]
        if self._tou_enabled:
            is_holiday = self._is_holiday_date(updated.date())
            is_peak = self._is_peak_period(updated, is_holiday)
            if is_holiday:
                free_day, holiday = "holiday", self._holiday_name(updated.date())
            elif updated.weekday() not in PEAK_DAYS:
                free_day = "weekend"
            peak_rate, offpeak_rate = rates.tou_peak[tier], rates.tou_offpeak[tier]
            rate_now = peak_rate if is_peak else offpeak_rate

        limit = threshold_for(day, self._published, self._user_threshold)
        until = last_day_of_threshold(day, self._published, self._user_threshold)
        over = usage > limit.value
        nem_balance = bill.nem_excess_kwh + self._nem_credit_balance_kwh
        return {
            "updated": updated.isoformat(),
            "meters": {
                prefix: self._meter_health(prefix) if prefix in meters else None
                for prefix in METERS
            },
            "tou": self._tou_enabled,
            "export": has_export,
            "solar": has_export or bool(self.config.get(CONF_SOLAR_POWER)),
            "usage": usage,
            "cycle": {"start": cycle.start.isoformat(), "end": cycle.end.isoformat()},
            "limit": {
                "value": limit.value,
                "until": until.isoformat() if until else None,
                "confirmed": limit.confirmed,
                "source": limit.source,
            },
            "over": over,
            "near": not over and usage >= limit.value - NEAR_LIMIT_KWH,
            "extra": self._round_currency(bill.afa + bill.retail + bill.service_tax),
            # Whether they are all paid in money. The solar credit can cover AFA and
            # the retail charge, but never the taxes.
            "extra_paid": not bill.nem_applied or bill.afa + bill.retail <= (
                bill.total - bill.service_tax - bill.kwtbb + 0.01 + 1e-9
            ),
            "bill": {
                "energy": self._round_currency(bill.peak + bill.offpeak),
                "capacity_network": self._round_currency(bill.capacity + bill.network),
                "incentive": bill.ict,
                "solar_credit": bill.nem_applied,
                "kwtbb": bill.kwtbb,
                "afa": bill.afa,
                "retail": bill.retail,
                "service_tax": bill.service_tax,
                "total": bill.total,
            },
            "afa": self.afa_details(day),
            "rates": {"now": rate_now, "peak": peak_rate, "offpeak": offpeak_rate},
            "peak_now": is_peak,
            "free_day": free_day,
            "holiday": holiday,
            "nem": {
                "balance": round(nem_balance, 4),
                "exported": self._round_energy(exported),
            } if has_export else None,
            "history": self._card_history(),
        }

    def _card_history(self) -> List[Dict[str, Any]]:
        """Return the past bills, newest first. What an entry lacks is None.

        Entries that 4.5.0 made have no dates.
        """
        def number(entry: Dict[str, Any], key: str, digits: int) -> Optional[float]:
            value = entry.get(key)
            return round(value, digits) if _is_number(value) else None

        history = sorted(self._historical_months.items(), reverse=True)
        return [
            {
                "key": key,
                "start": entry.get("start"),
                "end": entry.get("end"),
                "kwh": number(entry, "total_kwh", 3),
                "export_kwh": number(entry, "export_kwh", 3),
                "cost": number(entry, "total_cost", 2),
                "actual_cost": number(entry, "actual_cost", 2),
            }
            for key, entry in history
            if isinstance(entry, dict)
        ][:HISTORY_MONTHS]

    def _add_validation_error(self, source: str, message: str) -> None:
        """Record a validation error for diagnostics and logging."""
        full_message = f"{source}: {message}"
        if full_message not in self._validation_errors:
            self._validation_errors.append(full_message)
            _LOGGER.warning("Validation warning - %s", full_message)
    
    def _determine_configuration_scenario(self) -> Dict[str, Any]:
        """Determine current configuration scenario and return state with attributes."""
        has_import = bool(self._import_entity)
        has_export = bool(self._export_entity)
        has_api = bool(self._api_key)
        # Check ToU status dynamically in case API key was added after init
        tou_enabled = bool(self._api_key)
        
        # Determine state
        if has_export and tou_enabled:
            state = "Import + Export (ToU)"
            description = "Full configuration with import, export tracking, and Time of Use calculations. Peak/off-peak splitting active with holiday detection."
        elif has_export and not tou_enabled:
            state = "Import + Export (Non-ToU)"
            description = "Import and export tracking without Time of Use. Costs calculated using flat tariff. No peak/off-peak splitting."
        elif not has_export and tou_enabled:
            state = "Import Only (ToU)"
            description = "Import-only configuration with Time of Use. Peak/off-peak splitting active with holiday detection. Export energy not tracked."
        else:
            state = "Import Only (Non-ToU)"
            description = "Import-only configuration without Time of Use. Costs calculated using flat tariff. Export energy not tracked."
        
        # Build attributes
        attributes = {
            "has_import": has_import,
            "has_export": has_export,
            "has_api_key": has_api,
            "tou_enabled": tou_enabled,
            "cost_calculation_mode": "ToU" if tou_enabled else "Non-ToU",
            "export_tracking": "Enabled" if has_export else "Disabled",
            "description": description,
        }
        
        return {"state": state, "attributes": attributes}
    
    async def async_set_energy_values(self, call) -> None:
        """Service to set exact energy values with distribution options."""
        # Ensure monthly data is loaded
        await self._load_monthly_data()
        
        if not hasattr(self, "_monthly_data") or not self._monthly_data:
            _LOGGER.error("Monthly data not available. Cannot set energy values.")
            raise ValueError("Monthly data not initialized. Please wait for integration to fully load.")
        
        self.bring_up_to_date()
        import_total = call.data["import_total"]
        distribution = call.data.get("distribution", "proportional")
        
        # Get current values
        current_import = self._monthly_data.get("import_total", 0)
        current_peak = self._monthly_data.get("import_peak", 0)
        current_offpeak = self._monthly_data.get("import_offpeak", 0)
        
        # Calculate difference
        import_diff = import_total - current_import
        
        # Distribute based on option
        if distribution == "proportional":
            # Maintain current ratio
            if current_import > 0:
                peak_ratio = current_peak / current_import
            else:
                peak_ratio = 0.6  # Default 60% peak
            
            new_peak = import_total * peak_ratio
            new_offpeak = import_total * (1 - peak_ratio)
        
        elif distribution == "peak_only":
            # Add difference to peak only
            new_peak = current_peak + import_diff
            new_offpeak = current_offpeak
        
        elif distribution == "offpeak_only":
            # Add difference to off-peak only
            new_peak = current_peak
            new_offpeak = current_offpeak + import_diff
        
        elif distribution == "auto":
            # Auto-detect based on current time
            now = dt_util.now()
            is_holiday = await self._is_holiday(now)
            is_peak = self._is_peak_period(now, is_holiday)
            
            if is_peak:
                # Currently peak time - assume adjustment is peak-related
                new_peak = current_peak + import_diff
                new_offpeak = current_offpeak
                _LOGGER.info("Auto-distribution: Applied to peak (current time is peak period)")
            else:
                # Currently off-peak - assume adjustment is off-peak-related
                new_peak = current_peak
                new_offpeak = current_offpeak + import_diff
                _LOGGER.info("Auto-distribution: Applied to off-peak (current time is off-peak period)")
        
        elif distribution == "manual":
            # User provides exact values
            new_peak = call.data.get("import_peak")
            new_offpeak = call.data.get("import_offpeak")
            
            if new_peak is None or new_offpeak is None:
                raise ValueError("import_peak and import_offpeak required when distribution='manual'")
            
            # Validate sum
            if abs((new_peak + new_offpeak) - import_total) > 0.01:
                raise ValueError(f"Peak ({new_peak}) + Off-peak ({new_offpeak}) must equal Import Total ({import_total})")
        
        else:
            raise ValueError(f"Invalid distribution option: {distribution}")
        
        # Validate non-negative
        if new_peak < 0 or new_offpeak < 0:
            raise ValueError("Peak and off-peak values cannot be negative")
        
        # Get sensor readings for baseline calculation
        sensor_import = self._get_entity_state(self._import_entity, "Import", is_optional=False)
        
        # Calculate baselines (offset from sensor)
        import_baseline = import_total - sensor_import
        peak_baseline = new_peak - current_peak
        offpeak_baseline = new_offpeak - current_offpeak
        
        # Store calibration
        if "calibration" not in self._monthly_data:
            self._monthly_data["calibration"] = {}
        
        self._monthly_data["calibration"]["import_baseline"] = import_baseline
        self._monthly_data["calibration"]["peak_baseline"] = peak_baseline
        self._monthly_data["calibration"]["offpeak_baseline"] = offpeak_baseline
        self._monthly_data["calibration"]["last_calibrated"] = dt_util.now().isoformat()
        self._monthly_data["calibration"]["distribution_method"] = distribution
        
        # Update values
        self._monthly_data["import_total"] = import_total
        self._monthly_data["import_peak"] = new_peak
        self._monthly_data["import_offpeak"] = new_offpeak
        
        # Log calibration
        _LOGGER.info(
            "Energy calibration applied: Import %.2f kWh (Peak: %.2f, Off-peak: %.2f) using '%s' distribution",
            import_total, new_peak, new_offpeak, distribution
        )
        
        # Save and trigger immediate refresh
        await self._save_monthly_data()
        await self.async_refresh()
    
    async def async_adjust_import_energy_values(self, call) -> None:
        """Service to apply offset adjustments to import values with distribution options."""
        # Ensure monthly data is loaded
        await self._load_monthly_data()
        
        if not hasattr(self, "_monthly_data") or not self._monthly_data:
            _LOGGER.error("Monthly data not available. Cannot adjust import energy values.")
            raise ValueError("Monthly data not initialized. Please wait for integration to fully load.")
        
        self.bring_up_to_date()
        import_adj = call.data["import_adjustment"]
        distribution = call.data.get("distribution", "proportional")
        
        # Get current values
        current_import = self._monthly_data.get("import_total", 0)
        current_peak = self._monthly_data.get("import_peak", 0)
        current_offpeak = self._monthly_data.get("import_offpeak", 0)
        
        # Distribute adjustment based on option
        if distribution == "proportional":
            # Maintain current ratio
            if current_import > 0:
                peak_ratio = current_peak / current_import
            else:
                peak_ratio = 0.6
            
            peak_adj = import_adj * peak_ratio
            offpeak_adj = import_adj * (1 - peak_ratio)
        
        elif distribution == "peak_only":
            peak_adj = import_adj
            offpeak_adj = 0
        
        elif distribution == "offpeak_only":
            peak_adj = 0
            offpeak_adj = import_adj
        
        elif distribution == "auto":
            now = dt_util.now()
            is_holiday = await self._is_holiday(now)
            is_peak = self._is_peak_period(now, is_holiday)
            
            if is_peak:
                peak_adj = import_adj
                offpeak_adj = 0
                _LOGGER.info("Auto-distribution: Applied to peak (current time is peak period)")
            else:
                peak_adj = 0
                offpeak_adj = import_adj
                _LOGGER.info("Auto-distribution: Applied to off-peak (current time is off-peak period)")
        
        elif distribution == "manual":
            peak_adj = call.data.get("peak_adjustment")
            offpeak_adj = call.data.get("offpeak_adjustment")
            
            if peak_adj is None or offpeak_adj is None:
                raise ValueError("peak_adjustment and offpeak_adjustment required when distribution='manual'")
            
            # Validate sum equals import_adj
            if abs((peak_adj + offpeak_adj) - import_adj) > 0.01:
                raise ValueError(f"Peak ({peak_adj}) + Off-peak ({offpeak_adj}) must equal Import Adjustment ({import_adj})")
        
        else:
            raise ValueError(f"Invalid distribution option: {distribution}")
        
        # Apply adjustments
        self._monthly_data["import_total"] += import_adj
        self._monthly_data["import_peak"] += peak_adj
        self._monthly_data["import_offpeak"] += offpeak_adj
        
        # Update calibration
        if "calibration" not in self._monthly_data:
            self._monthly_data["calibration"] = {}
        
        self._monthly_data["calibration"]["import_baseline"] = self._monthly_data["calibration"].get("import_baseline", 0) + import_adj
        self._monthly_data["calibration"]["peak_baseline"] = self._monthly_data["calibration"].get("peak_baseline", 0) + peak_adj
        self._monthly_data["calibration"]["offpeak_baseline"] = self._monthly_data["calibration"].get("offpeak_baseline", 0) + offpeak_adj
        self._monthly_data["calibration"]["last_calibrated"] = dt_util.now().isoformat()
        
        # Log adjustment
        _LOGGER.info(
            "Import adjustment applied: Import %+.2f kWh (Peak: %+.2f, Off-peak: %+.2f) using '%s' distribution",
            import_adj, peak_adj, offpeak_adj, distribution
        )
        
        # Save and trigger immediate refresh
        await self._save_monthly_data()
        await self.async_refresh()
    
    async def async_adjust_export_energy_values(self, call) -> None:
        """Service to apply offset adjustment to export value."""
        # Ensure monthly data is loaded
        await self._load_monthly_data()
        
        if not hasattr(self, "_monthly_data") or not self._monthly_data:
            _LOGGER.error("Monthly data not available. Cannot adjust export energy values.")
            raise ValueError("Monthly data not initialized. Please wait for integration to fully load.")
        
        self.bring_up_to_date()
        export_adj = call.data["export_adjustment"]
        
        # Apply adjustment
        self._monthly_data["export_total"] += export_adj
        
        # Update calibration
        if "calibration" not in self._monthly_data:
            self._monthly_data["calibration"] = {}
        
        self._monthly_data["calibration"]["export_baseline"] = self._monthly_data["calibration"].get("export_baseline", 0) + export_adj
        self._monthly_data["calibration"]["last_calibrated"] = dt_util.now().isoformat()
        
        # Log adjustment
        _LOGGER.info(
            "Export adjustment applied: Export %+.2f kWh",
            export_adj
        )
        
        # Save and trigger immediate refresh
        await self._save_monthly_data()
        await self.async_refresh()
    
    async def async_set_export_values(self, call) -> None:
        """Service to set exact export energy value."""
        # Ensure monthly data is loaded
        await self._load_monthly_data()
        
        if not hasattr(self, "_monthly_data") or not self._monthly_data:
            _LOGGER.error("Monthly data not available. Cannot set export values.")
            raise ValueError("Monthly data not initialized. Please wait for integration to fully load.")
        
        self.bring_up_to_date()
        export_total = call.data["export_total"]
        
        # Get sensor reading for baseline calculation
        sensor_export = self._get_entity_state(self._export_entity, "Export", is_optional=True)
        
        # Calculate baseline (offset from sensor)
        export_baseline = export_total - sensor_export
        
        # Store calibration
        if "calibration" not in self._monthly_data:
            self._monthly_data["calibration"] = {}
        
        self._monthly_data["calibration"]["export_baseline"] = export_baseline
        self._monthly_data["calibration"]["last_calibrated"] = dt_util.now().isoformat()
        
        # Update value
        self._monthly_data["export_total"] = export_total
        
        # Log calibration
        _LOGGER.info(
            "Export calibration applied: Export %.2f kWh",
            export_total
        )
        
        # Save and trigger immediate refresh
        await self._save_monthly_data()
        await self.async_refresh()

    async def async_set_afa_rate(self, afa_rate: float) -> None:
        """Use the user's own AFA rate, for the whole running cycle and later ones.

        Only async_clear_user_afa() and async_reset_tariff_rates() remove it.
        """
        try:
            own = UserAfa.from_dict({"rate": afa_rate, "at": dt_util.now().isoformat()})
        except ValueError as ex:
            raise ServiceValidationError(
                f"The AFA rate must be a number from -{MAX_AFA_RATE:g} to {MAX_AFA_RATE:g} RM/kWh"
            ) from ex
        self.bring_up_to_date()
        self._user_afa = own
        _LOGGER.info("Own AFA rate set to %.4f MYR/kWh", own.rate)
        await self._save_monthly_data()
        await self.async_refresh()

    async def async_clear_user_afa(self) -> None:
        """Remove the user's own AFA rate, so that the next one in the order applies."""
        self.bring_up_to_date()
        self._user_afa = None
        _LOGGER.info("Own AFA rate removed")
        await self._save_monthly_data()
        await self.async_refresh()

    async def async_reset_tariff_rates(self) -> None:
        """Reset ALL tariff rates to the defaults.
        
        Clears all overrides (AFA, tariffs, etc.) and reverts to:
        - AFA: TNB's rate of each month, without the user's own rate or link
        - AFA threshold: TNB's, without the user's own value
        - ToU rates: 0.2852/0.2443/0.3852/0.3443
        - Non-ToU: 0.2703/0.3703
        - Capacity: 0.0455
        - Network: 0.1285
        - Retailing: 10.00
        - ICT: hardcoded tiers
        """
        self.bring_up_to_date()
        self._tariff_overrides = {
            "afa_rate": None,  # Will use the rate of each month
            "tariffs": None,   # Will use hardcoded values
            "source": TARIFF_SOURCE_DEFAULT,
            "last_updated": dt_util.now().isoformat(),
            "effective_date": None,
            "api_url": None,
        }
        self._afa_url = None
        self._use_afa_link(None)
        self._user_afa = None
        self._user_threshold = None
        
        _LOGGER.info("All tariff rates reset to hardcoded defaults")
        
        await self._save_monthly_data()
        await self.async_refresh()

    async def async_fetch_afa_rate(
        self, api_url: Optional[str] = None, refresh: bool = True
    ) -> bool:
        """Fetch AFA rate from /afa/simple API endpoint.
        
        Expected API response format:
        {
            "afa_rate": 0.0891,
            "afa_rate_raw": -0.0891,
            "effective_date": "2025-11-01",
            "last_scraped": "2025-11-29T10:00:00"
        }
        
        Args:
            api_url: Override URL (uses the user's link, or else the configured URL,
                if not provided)
            refresh: False when called from an update, which cannot start another one
            
        Returns:
            True if fetch was successful, False otherwise
        """
        link = self._afa_link
        url = api_url or (link.url if link else self._tariff_api_url)
        
        if not url:
            _LOGGER.warning("No tariff API URL configured")
            return False
        
        if link and url == link.url:
            self._tariff_overrides["api_url"] = url
            return await self._fetch_afa_link(refresh)
        
        try:
            afa_rate, effective_date = await self._download_afa(url)
        except ValueError:  # logged already
            return False
        if self._stopped:
            return False
        
        self.bring_up_to_date()
        self._tariff_overrides = {
            **self._tariff_overrides,
            "afa_rate": afa_rate,
            "source": TARIFF_SOURCE_API,
            "last_updated": dt_util.now().isoformat(),
            "api_url": url,
        }
        if effective_date is not None:
            self._tariff_overrides["effective_date"] = effective_date
        self._afa_url = url
        await self._save_monthly_data()
        if refresh:
            await self.async_refresh()
        return True

    async def _fetch_json(self, url: str) -> Any:
        """Return the JSON reply of a URL, or raise ValueError with the reason.

        The reason is for the user and the log, and never holds the URL: it can
        contain a password.
        """
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(url, timeout=TARIFF_API_TIMEOUT) as response:
                if response.status == 200:
                    return await response.json()
                problem = f"HTTP status {response.status}"
        except asyncio.TimeoutError:
            problem = f"no answer within {TARIFF_API_TIMEOUT} seconds"
        except aiohttp.ClientConnectionError as ex:  # names the host at most
            problem = str(ex) or type(ex).__name__
        except (aiohttp.ContentTypeError, json.JSONDecodeError, UnicodeDecodeError):
            problem = "the reply is not JSON"
        except Exception as ex:  # the text of others can hold the URL
            problem = type(ex).__name__
        raise ValueError(problem)

    async def _download_afa(self, url: str) -> Tuple[float, Optional[str]]:
        """Return the AFA rate at a URL and its effective date, if the reply has one.

        Without a usable rate, log why and raise ValueError with the reason, which
        never holds the URL.
        """
        try:
            data = await self._fetch_json(url)
            afa_rate = data.get("afa_rate") if isinstance(data, dict) else None
            if afa_rate is None:
                raise ValueError("the reply has no afa_rate")
            if not _is_number(afa_rate) or not -1 <= afa_rate <= 1:
                raise ValueError(f"{afa_rate!r:.50} is not a rate from -1 to 1")
        except ValueError as ex:
            _LOGGER.error("Failed to fetch AFA rate from API: %s", ex)
            raise
        _LOGGER.info("AFA rate fetched from API - AFA: %.4f MYR/kWh (url: %s)", afa_rate, url)
        return afa_rate, data.get("effective_date")

    async def async_set_afa_link(self, url: str) -> None:
        """Save the user's link to an AFA rate and fetch from it; "" removes it.

        Until a new link answers, the rate stays as it was.
        """
        url, old, link = url.strip(), self._afa_link, None
        if url:
            try:
                link = AfaLink.from_dict({"url": url})
            except ValueError as ex:
                raise ServiceValidationError(
                    "The AFA link must be a web address that starts with http:// or https://"
                ) from ex
            if old and old.url == url:
                link = old
            elif old and _is_own_server(old.url):
                link = replace(link, rate=old.rate)
        self.bring_up_to_date()
        self._use_afa_link(link)
        self._tariff_overrides["api_url"] = url or None  # the text field of 4.5.x
        if not link:
            self._drop_fetched_afa()
        _LOGGER.info("AFA link set to: %s", url or "(none)")
        await self._save_monthly_data()
        if link and self._afa_link == link:
            await self._fetch_afa_link()
        else:
            await self.async_refresh()

    def _use_afa_link(self, link: Optional[AfaLink]) -> None:
        """Replace the link, and forget how the last fetch went."""
        self._afa_link = link
        self._afa_link_problem = self._afa_link_failed_at = None

    def _link_was_named_last(self) -> bool:
        """Whether the user named the link after any other URL."""
        link = self._afa_link
        return link is not None and self._tariff_overrides.get("api_url") == link.url

    def _afa_link_is_due(self, now: datetime) -> bool:
        """Whether to fetch from the link: weekly, and an hour after a failure."""
        if self._afa_link is None or _failed_recently(self._afa_link_failed_at):
            return False
        if self._afa_link.fetched_at is None:
            return True
        last = dt_util.as_utc(datetime.fromisoformat(self._afa_link.fetched_at))
        return not timedelta(0) <= now - last < AFA_LINK_MAX_AGE

    async def _fetch_afa_link(self, refresh: bool = True) -> bool:
        """Fetch the rate of the user's link. If that fails, the old rate stays."""
        url = self._afa_link.url
        rate, problem = None, None
        try:
            rate, _ = await self._download_afa(url)
        except ValueError as ex:
            problem = str(ex)
        if self._stopped or self._afa_link is None or self._afa_link.url != url:
            return False
        if problem:
            self._afa_link_problem = problem
            self._afa_link_failed_at = dt_util.now()
        else:
            self.bring_up_to_date()
            self._use_afa_link(AfaLink(url, rate, dt_util.now().isoformat()))
            if self._link_was_named_last():
                self._drop_fetched_afa()
            await self._save_monthly_data()
        if refresh:
            await self.async_refresh()
        return not problem

    async def async_fetch_all_rates(
        self, api_url: Optional[str] = None, refresh: bool = True
    ) -> bool:
        """Fetch all tariff rates from /complete API endpoint.
        
        Expected API response format:
        {
            "last_scraped": "2025-11-29T11:31:36",
            "current_rate": {
                "afa_rate": 0.0891,
                "effective_date": "2025-11-01"
            },
            "tariffs": {
                "non_tou": {
                    "tier1": {"generation": 0.2703},
                    "tier2": {"generation": 0.3703},
                    "threshold_kwh": 600
                },
                "tou": {
                    "tier1": {"generation_peak": 0.2852, "generation_offpeak": 0.2443},
                    "tier2": {"generation_peak": 0.3852, "generation_offpeak": 0.3443},
                    "threshold_kwh": 1500
                },
                "shared": {
                    "capacity": 0.0455,
                    "network": 0.1285,
                    "retailing": 10.0
                },
                "ict_tiers": [...]
            }
        }
        
        Args:
            api_url: Override URL (uses configured URL with /complete path if not provided)
            refresh: False when called from an update, which cannot start another one
            
        Returns:
            True if fetch was successful, False otherwise
        """
        # If no URL provided, try to construct from configured base URL
        if api_url:
            url = api_url
        elif self._tariff_api_url:
            # Replace /afa/simple with /complete if present, or append /complete
            base_url = self._tariff_api_url.replace("/afa/simple", "").rstrip("/")
            url = f"{base_url}/complete"
        else:
            _LOGGER.warning("No tariff API URL configured")
            return False
        
        # No line of the log holds the URL: it can contain a password.
        try:
            data = await self._fetch_json(url)
            if not isinstance(data, dict):
                raise ValueError("the reply is not an object")

            # Extract and validate current_rate for AFA
            current_rate = data.get("current_rate", {})
            afa_rate = current_rate.get("afa_rate")
            if afa_rate is None:
                _LOGGER.error("Complete API response missing 'current_rate.afa_rate'")
                return False
            
            if not _is_number(afa_rate) or not (-1 <= afa_rate <= 1):
                _LOGGER.error("Invalid AFA rate from API: %s (must be -1 to 1)", afa_rate)
                return False
            
            # Extract tariffs (optional: without them only the AFA rate changes)
            tariffs = data.get("tariffs")
            if tariffs is not None:
                _check_tariffs(tariffs)
            
            # Applied at the end, so a reply that fails here changes nothing
            overrides = {
                **self._tariff_overrides,
                "afa_rate": afa_rate,
                "source": TARIFF_SOURCE_API,
                "last_updated": dt_util.now().isoformat(),
                "api_url": url,
            }
            if current_rate.get("effective_date"):
                overrides["effective_date"] = current_rate["effective_date"]
            
            # Store full tariff data for future use
            if tariffs:
                overrides["tariffs"] = tariffs
                
                # Log what was fetched
                non_tou = tariffs.get("non_tou", {})
                tou = tariffs.get("tou", {})
                shared = tariffs.get("shared", {})
                ict_count = len(tariffs.get("ict_tiers", []))
                
                _LOGGER.info(
                    "All rates fetched from API - AFA: %.4f, "
                    "Non-ToU: tier1=%.4f/tier2=%.4f, "
                    "ToU: peak=%.4f-%.4f/offpeak=%.4f-%.4f, "
                    "Shared: cap=%.4f/net=%.4f/ret=%.2f, "
                    "ICT: %d tiers",
                    afa_rate,
                    non_tou.get("tier1", {}).get("generation", 0),
                    non_tou.get("tier2", {}).get("generation", 0),
                    tou.get("tier1", {}).get("generation_peak", 0),
                    tou.get("tier2", {}).get("generation_peak", 0),
                    tou.get("tier1", {}).get("generation_offpeak", 0),
                    tou.get("tier2", {}).get("generation_offpeak", 0),
                    shared.get("capacity", 0),
                    shared.get("network", 0),
                    shared.get("retailing", 0),
                    ict_count,
                )
            else:
                _LOGGER.info(
                    "AFA rate fetched from complete API - AFA: %.4f MYR/kWh",
                    afa_rate,
                )
            
            self.bring_up_to_date()
            self._tariff_overrides = overrides
            self._afa_url = url
            await self._save_monthly_data()
            if refresh:
                await self.async_refresh()
            return True

        except Exception as ex:
            _LOGGER.error("Failed to fetch all rates from API: %s", ex)
            return False

    async def async_toggle_auto_fetch(self, enabled: bool, refresh: bool = True) -> bool:
        """Toggle auto-fetch tariffs feature.
        
        When enabled: Fetches all rates from AUTO_FETCH_API_URL and uses API data.
        When disabled: Removes the fetched rates and a webhook's or called URL's AFA
        rate. The user's own AFA rate and link stay; without them, TNB's applies.
        
        Args:
            enabled: True to use the API's rates, False for the built-in ones
            refresh: False when called from an update, which cannot start another one
            
        Returns:
            True if operation was successful, False otherwise
        """
        if enabled:
            # Fetch all rates from the hardcoded API URL
            _LOGGER.info("Auto-fetch enabled - fetching tariffs from %s", AUTO_FETCH_API_URL)
            self._auto_fetch_last_error = None
            
            success = await self.async_fetch_all_rates(
                api_url=AUTO_FETCH_API_URL, refresh=refresh
            )
            
            if success:
                self._auto_fetch_enabled = True
                _LOGGER.info(
                    "Auto-fetch tariffs enabled successfully - using live TNB rates from API"
                )
                await self._save_monthly_data()
                return True
            else:
                self._auto_fetch_last_error = "Failed to fetch rates from API"
                _LOGGER.error(
                    "Auto-fetch failed - keeping current rates. Error: %s",
                    self._auto_fetch_last_error
                )
                return False
        else:
            # Disable auto-fetch and reset ALL tariff overrides
            _LOGGER.info("Auto-fetch disabled - removing the fetched rates")
            
            self.bring_up_to_date()
            self._auto_fetch_enabled = False
            self._auto_fetch_last_error = None
            
            # Reset ALL tariff overrides. The user's own AFA rate and link are not.
            self._tariff_overrides = {
                "afa_rate": None,       # Will use the rate of each month
                "tariffs": None,        # Will use hardcoded values
                "source": TARIFF_SOURCE_DEFAULT,
                "last_updated": dt_util.now().isoformat(),
                "effective_date": None,
                "api_url": None,
            }
            self._afa_url = None
            
            _LOGGER.info(
                "Tariffs are the built-in ones again. The AFA rate now is %.4f MYR/kWh (source: %s)",
                self.rule_for(dt_util.now().date()).afa_rate, self.afa_source(),
            )
            
            await self._save_monthly_data()
            await self.async_refresh()
            return True

    @property
    def auto_fetch_enabled(self) -> bool:
        """Return whether auto-fetch is enabled."""
        return self._auto_fetch_enabled

    @property
    def auto_fetch_last_error(self) -> Optional[str]:
        """Return the last auto-fetch error message, if any."""
        return self._auto_fetch_last_error

    async def async_update_tariff_from_webhook(self, data: Dict[str, Any]) -> bool:
        """Update tariff rates from webhook payload.
        
        Expected webhook payload format:
        {
            "afa_rate": -0.0499,
            "effective_date": "2025-01-01"  // optional
        }
        
        Args:
            data: Webhook payload dictionary
            
        Returns:
            True if update was successful, False otherwise
        """
        afa_rate = data.get("afa_rate")
        
        if afa_rate is None:
            _LOGGER.error("Webhook payload missing 'afa_rate' field")
            return False
        
        # Validate type and range
        try:
            afa_rate = float(afa_rate)
        except (ValueError, TypeError):
            _LOGGER.error("Invalid AFA rate from webhook: %s (not a number)", afa_rate)
            return False
        
        if not (-1 <= afa_rate <= 1):
            _LOGGER.error("Invalid AFA rate from webhook: %s (must be -1 to 1)", afa_rate)
            return False
        
        # Update tariff overrides
        self.bring_up_to_date()
        self._tariff_overrides["afa_rate"] = afa_rate
        self._tariff_overrides["source"] = TARIFF_SOURCE_WEBHOOK
        self._afa_url = None
        self._tariff_overrides["last_updated"] = dt_util.now().isoformat()
        
        if "effective_date" in data:
            self._tariff_overrides["effective_date"] = data["effective_date"]
        
        _LOGGER.info(
            "Tariff rates updated from webhook - AFA: %.4f RM/kWh",
            afa_rate
        )
        
        await self._save_monthly_data()
        await self.async_refresh()
        return True

    def _get_entity_state(self, entity_id: Optional[str], source: str, is_optional: bool = False) -> float:
        """Get numeric state from entity, return 0.0 if unavailable.
        
        Args:
            entity_id: Entity ID to read
            source: Source name for logging (e.g., "Import entity", "Export entity")
            is_optional: If True, don't log validation errors for missing/unconfigured entities
                        (still return 0.0 gracefully). Errors are still recorded for diagnostics.
        """
        if not entity_id:
            if not is_optional:
                self._add_validation_error(source, "entity not configured")
            return 0.0

        state = self.hass.states.get(entity_id)
        if state is None:
            if not is_optional:
                self._add_validation_error(source, f"entity '{entity_id}' not found")
            return 0.0

        if state.state in ["unknown", "unavailable"]:
            if not is_optional:
                self._add_validation_error(source, f"entity '{entity_id}' state is {state.state}")
            return 0.0

        try:
            return float(state.state)
        except (ValueError, TypeError):
            if not is_optional:
                self._add_validation_error(source, f"entity '{entity_id}' reported non-numeric state '{state.state}'")
            return 0.0

    def _meter_entities(self) -> Dict[str, str]:
        """Return the configured source sensors by meter."""
        entities = {"import": self._import_entity, "export": self._export_entity}
        return {prefix: entity_id for prefix, entity_id in entities.items() if entity_id}

    # =========================================================================
    # METER READINGS, DAYS AND BILLING CYCLES
    #
    # Nothing here waits, so new baselines and the energy that belongs to them
    # are always saved together.
    # =========================================================================

    def bring_up_to_date(self) -> None:
        """Count up to now, and close a finished cycle, before the user changes a value.

        Otherwise a change between the end of a cycle and the next update would
        go to the old cycle. After an unload the next coordinator does it.
        """
        if not self._stopped:
            self._take_readings(dt_util.now())

    @contextmanager
    def _all_or_nothing(self) -> Iterator[None]:
        """Undo every change if booking energy fails, so that the next update counts it."""
        names = (
            "_meters", "_monthly_data", "_daily_data", "_historical_months",
            "_cycle", "_closed", "_nem_credit_balance_kwh", "_user_threshold",
            "_silent", "_read_at", "_starting",
        )
        before = {
            name: copy.deepcopy(getattr(self, name)) for name in names if hasattr(self, name)
        }
        try:
            yield
        except Exception:
            for name in names:
                if name in before:
                    setattr(self, name, before[name])
                elif hasattr(self, name):
                    delattr(self, name)
            raise

    def _take_readings(self, now: datetime, only_moved: bool = False) -> None:
        """Read each meter, and add its new energy to the days and cycles it was used in.

        With only_moved, a meter keeps its state unless its baseline moves, so a
        reading that only repeats a jump or a reset does not count as one of the
        checks, minutes apart, that confirm it. When the baseline moves, the new
        state is kept, and the reading does count as one of those checks.
        """
        with self._all_or_nothing():
            self._count_readings(now, only_moved)

    def _count_readings(self, now: datetime, only_moved: bool) -> None:
        entities = self._meter_entities()
        for prefix in METERS:
            if prefix not in entities:
                # What it measures until it is added again is not counted.
                self._forget_meter(prefix)
        before = dict(self._meters)
        shares: Shares = {}
        units: Dict[str, Optional[str]] = {}
        for prefix, entity_id in entities.items():
            meter = self._meters.get(prefix)
            if meter is not None and meter.entity_id != entity_id:
                _LOGGER.info("The %s meter is now %s: starting from its next reading", prefix, entity_id)
                meter = self._meters[prefix] = MeterState(entity_id)
                getattr(self, "_monthly_data", {}).pop(f"{prefix}_last", None)
                self._forget_silence(prefix)

            source = self.hass.states.get(entity_id)
            unit = source.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if source else None
            reading = to_kwh(source.state, unit) if source else None
            if reading is None:
                self._note_silence(prefix, before, now)
                continue
            self._forget_silence(prefix)
            self._read_at[prefix] = now
            if meter is None:
                # The 4.5.0 fields can only be judged once the meter reports its unit.
                # One without a unit is taken as kWh, as 4.5.0 did.
                month = getattr(self, "_monthly_data", {})
                meter = migrate(month, prefix, entity_id, unit or "kWh")
            after, spans = step(meter, reading, now)
            if only_moved and after.last == meter.last:
                continue
            self._meters[prefix] = after
            shares[prefix] = self._share_out(spans)
            units[prefix] = unit
            self._log_reading(prefix, meter, after)

        self._add_usage(now, shares)

        for prefix, unit in units.items():
            self._write_450_baseline(prefix, unit)
        self._write_450_spike_fields()
        if self._meters != before:
            # 4.5.0 splits the next energy of the day from here.
            self._daily_data["last_update_ts"] = now.isoformat()

    def _note_silence(
        self, prefix: str, meters: Dict[str, MeterState], now: datetime
    ) -> None:
        """Remember since when a meter gives no reading. `meters` are those before this check.

        Only a reading of this run has a known time. The file has when a meter
        last moved, but it can have given the same reading for days after that.
        """
        if prefix in self._silent:
            if now - self._integration_start_time >= SHORT_SILENCE:
                self._starting.discard(prefix)
            return
        last = self._read_at.get(prefix)
        if last is None:  # none since the start
            month = getattr(self, "_monthly_data", {})
            entity_id = self._meter_entities()[prefix]
            meter = meters.get(prefix) or migrate(month, prefix, entity_id, "kWh")
            if meter.last is not None:
                self._starting.add(prefix)
        self._silent[prefix] = dt_util.as_local(last).isoformat() if last else None

    def _meter_health(self, prefix: str) -> Dict[str, Any]:
        """Return whether a meter gives readings, as of the last update, and its last one."""
        if prefix not in self._silent:
            read_at = self._read_at.get(prefix)
            return {"ok": True, "since": read_at.isoformat() if read_at else None}
        since = self._silent[prefix]
        known = [datetime.fromisoformat(since)] if since else []
        if prefix in self._starting:
            known.append(self._integration_start_time)
        return {
            "ok": any(self._last_successful_update - at < SHORT_SILENCE for at in known),
            "since": since,
        }

    def _log_reading(self, prefix: str, old: MeterState, new: MeterState) -> None:
        """Log a jump or a reset when it is first seen."""
        if new.pending and (old.pending is None or new.pending.kwh != old.pending.kwh):
            _LOGGER.warning(
                "The %s meter jumped from %.3f to %.3f kWh. %.3f kWh is set aside; "
                "later usage is counted as normal",
                prefix, new.pending.from_value, new.pending.to_value, new.pending.kwh,
            )
        if new.reset and (old.reset is None or new.reset.at != old.reset.at):
            _LOGGER.info(
                "The %s meter was reset from %.3f to %.3f kWh",
                prefix, new.reset.old_last, new.reset.level,
            )

    def _share_out(self, spans: List[Span]) -> Dict[date, Tuple[float, float]]:
        """Return the (peak, off-peak) kWh of each local day."""
        days: Dict[date, Tuple[float, float]] = {}
        for span in spans:
            # A stored time can be from before a change of the time zone.
            local = Span(span.kwh, dt_util.as_local(span.start), dt_util.as_local(span.end))
            for day, (peak, offpeak) in allocate(local, self._is_holiday_date).items():
                old = days.get(day, (0.0, 0.0))
                days[day] = (old[0] + peak, old[1] + offpeak)
        return days

    def _add_usage(self, now: datetime, shares: Shares) -> None:
        """Add energy to its days and cycles; first move on to today's day and cycle."""
        today = now.date()
        if self._day_changed(now):
            self._daily_data = self._create_day_bucket(now)
        self._add_energy(
            self._daily_data,
            {prefix: days[today] for prefix, days in shares.items() if today in days},
        )

        has_data = hasattr(self, "_monthly_data")
        # A day before the start can be a changed time zone. Anything earlier
        # means the clock was wrong when the cycle started.
        too_early = today < self._cycle.start - timedelta(days=1)
        if not has_data:
            # The cycle's totals are lost, so there is nothing to archive.
            if too_early or today > self._cycle.end:
                self._cycle = new_cycle(today, self._billing_start_day)
            self._monthly_data = self._create_month_bucket(now)
        elif too_early:
            self._close_cycle()
            self._closed = None  # it lies in the future
            self._cycle = new_cycle(today, self._billing_start_day)
            self._monthly_data = self._create_month_bucket(now, self._monthly_data)

        was_running = True
        while today > self._cycle.end:
            self._book(shares, self._cycle.end)
            self._close_cycle(keep_empty=was_running)
            was_running = False
            if today - self._cycle.end > MAX_CATCH_UP:
                self._cycle = new_cycle(today, self._cycle.configured_day)
            else:
                self._cycle = next_cycle(self._cycle)
            self._monthly_data = self._create_month_bucket(now, self._monthly_data)
        self._book(shares, date.max)

    def _book(self, shares: Shares, until: date) -> None:
        """Move the shares up to a day into the current cycle, or an older one.

        Only the cycle that has just closed can still change. It takes the
        shares of all days before the current cycle.
        """
        if self._closed and not _is_usage(
            self._historical_months.get(self._closed["key"], {})
        ):
            _LOGGER.warning(
                "The history entry %s is damaged, so late energy goes to the current cycle",
                self._closed["key"],
            )
            self._closed = None
        older: Dict[str, Tuple[float, float]] = {}
        current: Dict[str, Tuple[float, float]] = {}
        for prefix, days in shares.items():
            for day in [day for day in days if day <= until]:
                target = older if self._closed and day < self._cycle.start else current
                peak, offpeak = days.pop(day)
                old = target.get(prefix, (0.0, 0.0))
                target[prefix] = (old[0] + peak, old[1] + offpeak)
        if older:
            self._amend_closed_cycle(older)
        self._add_energy(self._monthly_data, current)

    def _add_energy(self, totals: Dict[str, Any], energy: Dict[str, Tuple[float, float]]) -> None:
        """Add (peak, off-peak) kWh by meter to the month or day totals."""
        for prefix, (peak, offpeak) in energy.items():
            amounts = {f"{prefix}_total": peak + offpeak}
            if prefix == "import" and self._tou_enabled:
                amounts |= {"import_peak": peak, "import_offpeak": offpeak}
            for key, kwh in amounts.items():
                totals[key] = totals.get(key, 0.0) + kwh

    def _is_split(self, usage: Dict[str, Any]) -> bool:
        """Whether a cycle's import is all divided into peak and off-peak.

        It is not when ToU was off during the cycle, or part of it.
        """
        if not self._tou_enabled:
            return False
        split = usage["peak_kwh"] + usage["offpeak_kwh"]
        return usage["total_kwh"] < 0.05 or abs(usage["total_kwh"] - split) < 0.05

    def _history_entry(
        self,
        cycle: Cycle,
        usage: Dict[str, float],
        tou: bool,
        actual_cost: Optional[float],
        rule_for: Optional[RuleFor] = None,
    ) -> Dict[str, Any]:
        """Bill a whole cycle and return its history entry."""
        if tou:
            costs = self._calculate_tou_costs(
                usage["peak_kwh"], usage["offpeak_kwh"], usage["export_kwh"],
                cycle=cycle, as_of=cycle.end, rule_for=rule_for,
            )
        else:
            costs = self._calculate_non_tou_costs(
                usage["total_kwh"], usage["export_kwh"],
                cycle=cycle, as_of=cycle.end, rule_for=rule_for,
            )
        return {
            **usage,
            "total_cost": costs["total_cost"],
            "nem_excess_kwh": costs["nem_excess_kwh"],
            "actual_cost": actual_cost,
            "billing_start_day": cycle.active_day,
            "start": cycle.start.isoformat(),
            "end": cycle.end.isoformat(),
        }

    def _history_key(self, cycle: Cycle) -> str:
        """Return the key of a cycle's own history entry, or else a free one.

        Two cycles can start in one month after the billing day is changed. The
        same cycle can close twice if the clock was wrong in between.
        """
        start = cycle.start.isoformat()
        key, number = start[:7], 1
        while key in self._historical_months:
            entry = self._historical_months[key]
            if (
                _is_usage(entry)
                and _is_number(entry.get("nem_excess_kwh"))
                and (entry.get("start"), entry.get("end")) == (start, cycle.end.isoformat())
            ):
                break
            key = start if number == 1 else f"{start}-{number}"
            number += 1
        return key

    def _close_cycle(self, keep_empty: bool = True) -> None:
        """Archive the current cycle and carry its NEM excess over."""
        cycle, month = self._cycle, self._monthly_data
        key = self._history_key(cycle)
        old = self._historical_months.get(key, {})  # part of this cycle, if any
        usage = {
            "total_kwh": month.get("import_total", 0.0) + old.get("total_kwh", 0.0),
            "peak_kwh": month.get("import_peak", 0.0) + old.get("peak_kwh", 0.0),
            "offpeak_kwh": month.get("import_offpeak", 0.0) + old.get("offpeak_kwh", 0.0),
            "export_kwh": month.get("export_total", 0.0) + old.get("export_kwh", 0.0),
        }
        actual_cost = month.get("actual_cost")
        if actual_cost is None:
            actual_cost = old.get("actual_cost")
        tou = self._is_split(usage)
        entry = self._history_entry(cycle, usage, tou, actual_cost)
        excess = entry["nem_excess_kwh"]
        self._nem_credit_balance_kwh = max(
            0.0, self._nem_credit_balance_kwh + excess - old.get("nem_excess_kwh", 0.0)
        )
        self._closed = {
            **cycle.to_dict(),
            "key": key,
            "nem_added": excess,
            "nem_locked": False,
            "tou": tou,
            "user_threshold": None,
            "afa_override": self._afa_override(),
        }
        if self._user_threshold:
            # The closed cycle has its own copy from here on.
            self._user_threshold = self._user_threshold.needed_from(cycle.start)
            self._closed["user_threshold"] = self._user_threshold.to_dict()
        # A cycle that passed while Home Assistant was off, without any usage
        # found, is not stored: empty months would push real ones out.
        if keep_empty or entry["total_kwh"] or entry["export_kwh"]:
            self._store_history(key, entry)
        _LOGGER.info(
            "Closed the billing cycle %s to %s: %.2f kWh, RM %.2f, %.4f kWh NEM excess",
            cycle.start, cycle.end, entry["total_kwh"], entry["total_cost"], excess,
        )

    def _amend_closed_cycle(self, energy: Dict[str, Tuple[float, float]]) -> None:
        """Add late energy to the cycle that has just closed, and bill it again."""
        closed = self._closed
        cycle = Cycle.from_dict(closed)
        old = self._historical_months.get(closed["key"], {})
        usage = {key: old.get(key, 0.0) for key in USAGE_KEYS}
        # The tariff it closed on, also if the user has changed it since.
        tou = closed.get("tou", self._is_split(usage))
        peak, offpeak = energy.get("import", (0.0, 0.0))
        usage["total_kwh"] += peak + offpeak
        if tou:
            usage["peak_kwh"] += peak
            usage["offpeak_kwh"] += offpeak
        usage["export_kwh"] += sum(energy.get("export", (0.0, 0.0)))

        entry = {
            **old,
            **self._history_entry(
                cycle, usage, tou, old.get("actual_cost"), self._closed_rule()
            ),
        }
        self._store_history(closed["key"], entry)
        excess = entry["nem_excess_kwh"]
        if not closed["nem_locked"]:
            self._nem_credit_balance_kwh = max(
                0.0, self._nem_credit_balance_kwh + excess - closed["nem_added"]
            )
        self._closed = {**closed, "nem_added": excess, "tou": tou}
        _LOGGER.info(
            "Added late energy to the billing cycle %s to %s: now %.2f kWh, RM %.2f",
            cycle.start, cycle.end, entry["total_kwh"], entry["total_cost"],
        )

    def _store_history(self, key: str, entry: Dict[str, Any]) -> None:
        """Store a history entry and keep the last 12."""
        self._historical_months[key] = entry
        for old_key in sorted(self._historical_months)[:-HISTORY_MONTHS]:
            del self._historical_months[old_key]

    async def async_calibrate_nem_balance(self, balance_kwh: float) -> None:
        """Set the NEM balance. Late energy of the closed cycle no longer changes it."""
        self.bring_up_to_date()
        self._nem_credit_balance_kwh = balance_kwh
        if self._closed:
            self._closed = {**self._closed, "nem_locked": True}
        await self._save_monthly_data()
        await self.async_refresh()

    def _write_450_baseline(self, prefix: str, unit: Optional[str]) -> None:
        """Store a meter's baseline as 4.5.0 does, in the meter's own unit."""
        meter = self._meters[prefix]
        factor = {"Wh": 1000, "MWh": 0.001}.get(unit, 1)
        self._monthly_data[f"{prefix}_last"] = meter.last * factor
        self._monthly_data[f"{prefix}_last_ts"] = meter.moved_at.isoformat()

    def _write_450_spike_fields(self) -> None:
        """Store pending jumps in the 4.5.0 fields. 4.5.0 clears them at its next reading."""
        for prefix in METERS:
            pending = self.pending_jump(prefix)
            self._monthly_data |= {
                f"{prefix}_spike_blocked": pending is not None,
                f"{prefix}_spike_blocked_value": pending.to_value if pending else 0.0,
                f"{prefix}_consecutive_rejections": pending.checks if pending else 0,
            }

    def _create_month_bucket(
        self, now: datetime, previous: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Create the totals of the current billing cycle.

        The 4.5.0 meter fields move on from the previous bucket. A meter without
        a reading so far has no "*_last"; 4.5.0 then starts from its next one.
        """
        bucket = {
            # The start of the cycle: 4.5.0 names the history entry after it.
            "month": self._cycle.start.month,
            "year": self._cycle.start.year,
            "billing_month": self._cycle.start.month,
            "billing_year": self._cycle.start.year,
            "billing_start_day": self._cycle.active_day,
            "import_total": 0.0,
            "export_total": 0.0,
            "import_peak": 0.0,
            "import_offpeak": 0.0,
            "calibration": {
                "import_baseline": 0.0,
                "peak_baseline": 0.0,
                "offpeak_baseline": 0.0,
                "export_baseline": 0.0,
                "last_calibrated": None,
                "distribution_method": None,
            },
        }
        previous = previous or {}
        for prefix in METERS:
            if f"{prefix}_last" in previous:
                bucket[f"{prefix}_last"] = previous[f"{prefix}_last"]
            bucket |= {
                f"{prefix}_last_ts": previous.get(f"{prefix}_last_ts", now.isoformat()),
                f"{prefix}_spike_blocked": False,
                f"{prefix}_spike_blocked_value": 0.0,
                f"{prefix}_consecutive_rejections": 0,
            }
        return bucket

    def _day_changed(self, now: datetime) -> bool:
        """Whether the daily totals are missing or of another day."""
        return self._daily_data.get("date") != now.date().isoformat()

    def _create_day_bucket(self, now: datetime) -> Dict[str, Any]:
        """Create new daily data bucket."""
        return {
            "date": now.date().isoformat(),
            "import_total": 0.0,
            "export_total": 0.0,
            "import_peak": 0.0,
            "import_offpeak": 0.0,
            "last_update_ts": now.isoformat(),  # only 4.5.0 reads it
        }

    # =========================================================================
    # PENDING JUMPS
    # =========================================================================

    def pending_jump(self, meter: str) -> Optional[Pending]:
        """Return the impossible jump of a configured meter that waits for an answer."""
        state = self._meters.get(meter)
        if state is None or state.entity_id != self._meter_entities().get(meter):
            return None
        return state.pending

    def jump_placeholders(self, meter: str, pending: Pending) -> Dict[str, str]:
        """Return the values in the text of the repair notice."""
        return {
            "meter": f"{meter.capitalize()} meter",
            "kwh": f"{pending.kwh:.1f}",
            "before": f"{pending.from_value:.1f}",
            "after": f"{pending.to_value:.1f}",
            "time": f"{dt_util.as_local(pending.end):%d %b %Y, %H:%M}",
        }

    def _update_notices(self) -> None:
        """Make the repair notices match the pending jumps and the threshold."""
        if self._stopped:
            return
        for meter in METERS:
            issue_id = f"pending_jump_{self._entry_id}_{meter}"
            pending = self.pending_jump(meter)
            if pending is None or not pending.confirmed:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
                continue
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                data={"entry_id": self._entry_id, "meter": meter},
                is_fixable=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key="pending_jump",
                translation_placeholders=self.jump_placeholders(meter, pending),
            )

        issue_id = threshold_issue_id(self._entry_id)
        if self.current_threshold().confirmed:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        else:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="threshold_unconfirmed",
            )

    async def async_stop(self) -> None:
        """Count and save up to now, then end the work of this coordinator.

        The next one can have another meter, and never sees what the old meter
        has reported since the last update. Waiting for the save lock also waits
        for a save that is running. No error here stops the unload.
        """
        async with self._save_lock:
            try:
                # The next coordinator takes a reading at once, too.
                self._take_readings(dt_util.now(), only_moved=True)
            except Exception:
                _LOGGER.exception("The last reading before the unload failed")
            try:
                # Always once, because Home Assistant only logs a failed write.
                await self._write_storage()
                # A service call can change something while the file is written.
                while self._storage_data() != self._saved_data:
                    await self._write_storage()
            except Exception:
                _LOGGER.exception("The last save before the unload failed")
            # Nothing waits between the last comparison and this.
            self._stop()

    def _stop(self) -> None:
        """Do nothing more, and remove the repair notices.

        An update or service call that still runs saves nothing more, because
        the next coordinator may already use the file. The repair notices go,
        because nothing could answer or update them. One that the user dismissed
        is hidden already, and stays so that a reload does not show it again.
        """
        self._stopped = True
        for meter in METERS:
            ir.async_delete_issue(
                self.hass, DOMAIN, f"pending_jump_{self._entry_id}_{meter}"
            )
        issue_id = threshold_issue_id(self._entry_id)
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, issue_id)
        if issue is not None and issue.dismissed_version is None:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _resolve_pending(self, meter: str, count: bool) -> bool:
        """Count or ignore a pending jump. Return False when there is none."""
        pending = self.pending_jump(meter)
        if pending is None:
            return False
        with self._all_or_nothing():
            self._meters[meter], span = resolve(self._meters[meter], count)
            self._add_usage(
                dt_util.now(), {meter: self._share_out([span] if span else [])}
            )
            self._write_450_spike_fields()
        self._update_notices()
        _LOGGER.info(
            "The jump of %.3f kWh on the %s meter was %s",
            pending.kwh, meter, "counted" if count else "ignored",
        )
        return True

    async def async_resolve_pending(self, meter: str, count: bool) -> None:
        """Answer the repair notice of a meter: count the jump, or ignore it."""
        if self._resolve_pending(meter, count):
            await self._save_monthly_data()
            await self.async_refresh()

    async def accept_spike_reading(self) -> None:
        """Ignore every pending jump. The Accept Spike Reading button calls this."""
        if any([self._resolve_pending(meter, count=False) for meter in METERS]):
            await self._save_monthly_data()
            # Note: caller (button.py async_press) refreshes the coordinator.
        else:
            _LOGGER.info("accept_spike_reading: there is no jump to ignore.")

    # =========================================================================
    # RATES AND THRESHOLD
    # =========================================================================

    def _afa_in_force(self) -> Tuple[Optional[float], str, Optional[str]]:
        """Return the AFA rate that wins over TNB's, its source, and its time.

        That is the user's own rate, or else one from the webhook or a URL given to
        the service, or else the saved link's. Without any, the rate is None, and
        the source and time are those of TNB's rates.
        """
        if self._user_afa:
            return self._user_afa.rate, "manual", self._user_afa.at
        if self._has_called_rate():
            is_api = self._tariff_overrides.get("source") == TARIFF_SOURCE_API
            return (
                self._tariff_overrides["afa_rate"],
                "link" if is_api else "webhook",
                self._tariff_overrides.get("last_updated"),
            )
        if self._uses_afa_link():
            return self._afa_link.rate, "link", self._afa_link.fetched_at
        return None, "tnb" if self._published_at else "built_in", self._published_at

    def _has_called_rate(self) -> bool:
        """Whether there is a rate from the webhook or a URL given to the service."""
        return _is_number(self._tariff_overrides.get("afa_rate")) and (
            self._tariff_overrides.get("source") != TARIFF_SOURCE_API
            or _is_own_server(self._afa_url)
        )

    def _uses_afa_link(self) -> bool:
        """Whether the saved link's rate is the one in force."""
        link = self._afa_link
        return (
            link is not None
            and link.rate is not None
            and _is_own_server(link.url)
            and not self._user_afa
            and not self._has_called_rate()
        )

    def _afa_override(self) -> Optional[float]:
        """Return the AFA rate that wins over TNB's, if there is one."""
        return self._afa_in_force()[0]

    def afa_source(self) -> str:
        """Return where the AFA rate in force comes from."""
        return self._afa_in_force()[1]

    def afa_details(self, day: Optional[date] = None) -> Dict[str, Any]:
        """Return the AFA rate of a day, normally today, and what tells whether it is old."""
        day = day or dt_util.now().date()
        _, source, last_checked = self._afa_in_force()
        return {
            "rate": self.rule_for(day).afa_rate,
            "source": source,
            "tnb_rate": afa_for(day, self._published),
            "last_checked": last_checked,
        }

    def tariff_source(self) -> str:
        """Return the source of the tariffs, or of the user's AFA rate or link."""
        source = self.afa_source()
        if source == "manual":
            return TARIFF_SOURCE_MANUAL
        if source == "link":
            return TARIFF_SOURCE_API
        return self._tariff_overrides.get("source", TARIFF_SOURCE_DEFAULT)

    def _tariff_last_updated(self) -> Optional[str]:
        """Return the time that belongs to tariff_source()."""
        _, source, last_checked = self._afa_in_force()
        if source in ("manual", "link"):
            return last_checked
        return self._tariff_overrides.get("last_updated")

    def rule_for(self, day: date) -> MonthRule:
        """Return the threshold and AFA rate of a day's month."""
        return self._rule(day, self._user_threshold, self._afa_override())

    def _rule(
        self, day: date, user: Optional[UserThreshold], afa_override: Optional[float]
    ) -> MonthRule:
        """Return a month's rule: the user's settings, or else TNB's values."""
        afa_rate = afa_for(day, self._published) if afa_override is None else afa_override
        return MonthRule(threshold_for(day, self._published, user).value, afa_rate)

    def _closed_rule(self) -> RuleFor:
        """Return the rule of the closed cycle, with the user's settings of that time.

        Data stored before they were kept uses the present ones.
        """
        user, afa_override = self._user_threshold, self._afa_override()
        if "user_threshold" in self._closed:
            stored = self._closed["user_threshold"]
            user = UserThreshold.from_dict(stored) if stored else None
        if "afa_override" in self._closed:
            afa_override = self._closed["afa_override"]
        return lambda day: self._rule(day, user, afa_override)

    def current_threshold(self) -> Threshold:
        """Return the threshold in force today."""
        return threshold_for(dt_util.now().date(), self._published, self._user_threshold)

    async def async_set_afa_threshold(self, value: float) -> None:
        """Use the user's threshold, from the first day of this month on.

        Earlier months of the running cycle keep theirs. With 0, AFA, the retail
        charge and service tax apply to any usage.
        """
        if not 0 <= value <= MAX_THRESHOLD_KWH or value != int(value):
            raise ServiceValidationError(
                "The AFA threshold must be a whole number "
                f"from 0 to {MAX_THRESHOLD_KWH} kWh"
            )
        self.bring_up_to_date()
        month = dt_util.now().date().replace(day=1)
        if self._user_threshold is None:
            self._user_threshold = UserThreshold(int(value), month)
        else:
            start = Cycle.from_dict(self._closed).start if self._closed else self._cycle.start
            self._user_threshold = self._user_threshold.then(int(value), month).needed_from(start)
        _LOGGER.info("AFA threshold set to %g kWh", value)
        await self._save_monthly_data()
        await self.async_refresh()

    def rate_fetch_waiting(self) -> bool:
        """Whether the weekly fetch failed less than an hour ago."""
        return _failed_recently(self._rate_fetch_failed_at)

    @callback
    def start_rate_checks(self, entry: ConfigEntry) -> None:
        """Check TNB's rates in the background, now and every hour, until the unload."""
        @callback
        def check(_now: Optional[datetime] = None) -> None:
            entry.async_create_background_task(
                self.hass, self.async_check_tnb_rates(), f"{DOMAIN} rate check"
            )

        entry.async_on_unload(
            async_track_time_interval(
                self.hass, check, RATE_CHECK_INTERVAL, cancel_on_shutdown=True
            )
        )
        check()

    async def async_check_tnb_rates(self) -> bool:
        """Get TNB's AFA rates and threshold, at most once a day.

        The default rate server is asked when TNB's file cannot be used. Its copy
        can be out of date, so only TNB's file can take a later period back. Return
        False when neither helped; everything stored then stays as it is.
        """
        now = dt_util.now()
        if self._published_at:
            last = dt_util.as_utc(datetime.fromisoformat(self._published_at))
            if timedelta(0) <= now - last < RATE_CHECK_MAX_AGE:
                return True

        for url, parse, is_copy in (
            (TNB_RATES_URL, parse_rates_js, False),
            (AUTO_FETCH_API_URL, lambda text: parse_complete(json.loads(text)), True),
        ):
            published, problem = None, ""
            try:
                published = parse(await self._download(url))
            except (aiohttp.ClientError, OSError, ValueError, RecursionError) as ex:
                problem = str(ex) or type(ex).__name__  # OSError includes a timeout
            if self._stopped:
                return False
            if published is None:
                if self._rate_problems.get(url) != problem:
                    self._rate_problems[url] = problem
                    _LOGGER.warning("Cannot use the TNB rates from %s: %s", url, problem)
                continue

            self._rate_problems.pop(url, None)
            merged = merge(self._published, published, keep_later_period=is_copy)
            changed = merged != self._published
            self._published = merged
            self._published_at = now.isoformat()
            await self._save_monthly_data()
            if changed:
                _LOGGER.info("New TNB rates or threshold dates from %s", url)
                await self.async_refresh()
            return True
        return False

    async def _download(self, url: str) -> str:
        """Return a small text file. Nothing about the user or their system is sent."""
        # Its own session: the shared one could hold cookies of a TNB account.
        session = async_create_clientsession(
            self.hass,
            auto_cleanup=False,
            cookie_jar=aiohttp.DummyCookieJar(),
            # A small compressed reply could take hundreds of MB when unpacked.
            auto_decompress=False,
        )
        headers = {"User-Agent": "tnb-calculator", "Accept-Encoding": "identity"}
        try:
            async with (
                asyncio.timeout(RATE_CHECK_TIMEOUT),
                session.get(url, headers=headers) as response,
            ):
                if response.status != 200:
                    raise ValueError(f"HTTP status {response.status}")
                encoding = response.headers.get("Content-Encoding", "identity")
                if encoding.lower() != "identity":
                    raise ValueError(f"unexpected Content-Encoding {encoding!r:.50}")
                body = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    body += chunk
                    if len(body) > RATE_CHECK_MAX_BYTES:
                        raise ValueError(f"larger than {RATE_CHECK_MAX_BYTES} bytes")
                return body.decode()
        finally:
            session.detach()

    def _rates(self) -> Rates:
        """Return the stored tariffs, with the default for whatever they lack.

        non_tou.threshold_kwh is ignored: older servers send 600 there, but the
        upper energy rate starts above 1500 kWh.
        """
        def section(parent: Dict[str, Any], key: str) -> Dict[str, Any]:
            return parent.get(key) or {}

        def number(parent: Dict[str, Any], key: str, default: float) -> float:
            value = parent.get(key)
            return value if _is_number(value) else default

        def tiers(model: Dict[str, Any], key: str, default: Tuple[float, float]) -> Tuple[float, float]:
            return (
                number(section(model, "tier1"), key, default[0]),
                number(section(model, "tier2"), key, default[1]),
            )

        default = Rates()
        tariffs = self._tariff_overrides.get("tariffs") or {}
        tou = section(tariffs, "tou")
        shared = section(tariffs, "shared")

        # Only the last incentive tier may have no upper limit.
        ict = sorted(
            (number(tier, "max_kwh", math.inf), number(tier, "rate_rm", math.nan))
            for tier in tariffs.get("ict_tiers") or []
        )
        if (
            not ict
            or any(math.isnan(rate) for _, rate in ict)
            or any(math.isinf(limit) for limit, _ in ict[:-1])
        ):
            ict = default.ict

        return Rates(
            general=tiers(section(tariffs, "non_tou"), "generation", default.general),
            tou_peak=tiers(tou, "generation_peak", default.tou_peak),
            tou_offpeak=tiers(tou, "generation_offpeak", default.tou_offpeak),
            tier_kwh=number(tou, "threshold_kwh", default.tier_kwh),
            capacity=number(shared, "capacity", default.capacity),
            network=number(shared, "network", default.network),
            retail=number(shared, "retailing", default.retail),
            ict=tuple(ict),
        )

    def _is_peak_period(self, timestamp: datetime, is_holiday: bool) -> bool:
        """Determine if timestamp falls in peak period based on TNB ToU schedule."""
        if is_holiday:
            return False
        
        # Weekend (Saturday=5, Sunday=6)
        if timestamp.weekday() >= 5:
            return False
        
        # Weekday 2PM-10PM is peak
        current_time = timestamp.time()
        return PEAK_START <= current_time < PEAK_END

    def _round_currency(self, value: float) -> float:
        """Round currency to 2 decimal places."""
        return round(value, 2)

    def _round_usage(self, value: float) -> float:
        """Round imported kWh before comparing it with a threshold.

        A sum of floats can end up a hair above it, like 800.0000000001.
        """
        return round(value, 6)

    def _round_energy(self, value: float) -> float:
        """Round energy to 3 decimal places."""
        return round(value, 3)

    def _round_rate(self, value: Optional[float]) -> Optional[float]:
        """Round rate (MYR/kWh) to 3 decimal places."""
        if value is None:
            return None
        return round(value, 3)

    def _check_storage_health(self) -> str:
        """Check storage health status."""
        try:
            # Check if monthly data exists and has required fields
            if not hasattr(self, "_monthly_data") or not self._monthly_data:
                return "Missing"
            
            required_fields = ["month", "year", "import_total", "export_total"]
            for field in required_fields:
                if field not in self._monthly_data:
                    return "Corrupted"
            
            # Check if data is reasonable
            if self._monthly_data.get("import_total", 0) < 0:
                return "Corrupted"
            
            return "OK"
        except Exception:
            return "Error"

    @staticmethod
    def _recent_holidays(cache: Dict[str, Any], year: int) -> Dict[str, Any]:
        """Return the holidays, or their names, of this year and the previous one.

        The previous year is needed to split usage from a gap over New Year.
        """
        years = (f"{year - 1}-", f"{year}-")
        return {day: value for day, value in cache.items() if day.startswith(years)}

    async def _fetch_holidays_if_needed(self, timestamp: datetime) -> None:
        """Fetch holidays from API daily and cache them."""
        if not self._api_key:
            return
        
        now = dt_util.now()
        
        # Check if we need to fetch (once per day, and at once in a new year)
        year_prefix = f"{timestamp.year}-"
        year_cached = any(day.startswith(year_prefix) for day in self._holiday_cache)
        if self._last_holiday_fetch and year_cached:
            last_fetch = dt_util.parse_datetime(self._last_holiday_fetch)
            if last_fetch and (now - last_fetch).total_seconds() < 86400:  # 24 hours
                return
        
        # After a failure, wait before using up more of the user's API quota
        failed_at = self._holiday_fetch_failed_at
        if failed_at and timedelta(0) <= now - failed_at < HOLIDAY_RETRY_DELAY:
            return
        self._holiday_fetch_failed_at = now  # cleared on success
        
        # Fetch holidays for current year
        try:
            session = async_get_clientsession(self.hass)
            url = f"{CALENDARIFIC_BASE_URL}{CALENDARIFIC_HOLIDAYS_ENDPOINT}"
            params = {
                "api_key": self._api_key,
                "country": self._country,
                "year": timestamp.year,
                "type": "national",
            }
            
            _LOGGER.info("Fetching holidays for year %s from Calendarific API", timestamp.year)
            async with session.get(url, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    holidays = data.get("response", {}).get("holidays", [])
                    
                    # Rebuild the current year and keep only the previous one besides
                    self._holiday_cache = {
                        day: value
                        for day, value in self._recent_holidays(
                            self._holiday_cache, timestamp.year
                        ).items()
                        if not day.startswith(year_prefix)
                    }
                    self._holiday_names = {
                        day: name
                        for day, name in self._recent_holidays(
                            self._holiday_names, timestamp.year
                        ).items()
                        if not day.startswith(year_prefix)
                    }
                    
                    # Cache all holidays for the year
                    for holiday in holidays:
                        holiday_date = holiday.get("date", {}).get("iso")
                        holiday_name = holiday.get("name", "").lower()
                        
                        # Skip Hari Raya Haji Day 2 - TNB only recognizes 1 day
                        if holiday_date and "haji" in holiday_name and "day 2" in holiday_name:
                            _LOGGER.debug("Skipping %s (TNB only recognizes 1 day of Hari Raya Haji)", holiday_date)
                            continue
                            
                        if holiday_date:
                            self._holiday_cache[holiday_date] = True
                            if holiday_name:
                                self._holiday_names[holiday_date] = holiday["name"]
                    
                    # Add TNB-specific holidays that Calendarific misses
                    # New Year's Day is always a TNB holiday but not in Calendarific's "national" type
                    new_year_date = f"{timestamp.year}-01-01"
                    if new_year_date not in self._holiday_cache:
                        self._holiday_cache[new_year_date] = True
                        _LOGGER.info("Added New Year's Day %s (TNB official holiday)", new_year_date)
                    self._holiday_names[new_year_date] = NEW_YEARS_DAY
                    
                    self._last_holiday_fetch = now.isoformat()
                    self._holiday_fetch_failed_at = None
                    await self._save_monthly_data()
                    _LOGGER.info("Successfully cached %d holidays for %s (matching TNB's 15 official holidays)", 
                               len([k for k in self._holiday_cache.keys() if k.startswith(year_prefix)]),
                               timestamp.year)
                else:
                    _LOGGER.warning(
                        "Failed to fetch holidays: HTTP %s. Using cached data if available.",
                        response.status
                    )
        except Exception as ex:
            _LOGGER.error("Error fetching holidays: %s. Using cached data if available.", ex)
    
    async def _is_holiday(self, timestamp: datetime) -> bool:
        """Check if the date is a holiday using cached data."""
        return bool(self._api_key) and self._is_holiday_date(timestamp.date())

    def _is_holiday_date(self, day: date) -> bool:
        """Return True for 1 January, or a date in the holiday cache.

        1 January is fixed, so it does not wait for a successful fetch. The
        cache holds this year and the previous one.
        """
        if (day.month, day.day) == (1, 1):
            return True
        return self._holiday_cache.get(day.isoformat(), False)

    def _holiday_name(self, day: date) -> Optional[str]:
        """Return the name of a holiday, or None if it is not known."""
        if (day.month, day.day) == (1, 1):
            return NEW_YEARS_DAY
        return self._holiday_names.get(day.isoformat())

    def _calculate_costs(
        self,
        import_kwh: float,
        export_kwh: float,
        peak_kwh: Optional[float],
        cycle: Optional[Cycle],
        as_of: Optional[date],
        rule_for: Optional[RuleFor],
    ) -> Tuple[Bill, Rates, float]:
        """Return the bill, the rates it used and the AFA rate on the bill date.

        The bill date is today unless given, and always within the cycle.
        """
        cycle = cycle or self._cycle
        rule_for = rule_for or self.rule_for
        end = min(max(as_of or dt_util.now().date(), cycle.start), cycle.end)
        rates = self._rates()
        bill = calculate_bill(
            import_kwh, export_kwh, cycle.start, end, rule_for, rates, peak_kwh
        )
        return bill, rates, rule_for(end).afa_rate

    def _calculate_tou_costs(
        self,
        import_peak: float,
        import_offpeak: float,
        export_total: float,
        cycle: Optional[Cycle] = None,
        as_of: Optional[date] = None,
        rule_for: Optional[RuleFor] = None,
    ) -> Dict[str, Any]:
        """Calculate the ToU bill of a cycle's usage up to the bill date."""
        import_total = self._round_usage(import_peak + import_offpeak)
        bill, rates, afa_rate = self._calculate_costs(
            import_total, export_total, import_peak, cycle, as_of, rule_for
        )
        tier = 1 if import_total > rates.tier_kwh else 0
        peak_rate, offpeak_rate = rates.tou_peak[tier], rates.tou_offpeak[tier]
        
        return {
            "total_cost": bill.total,
            "peak_cost": bill.peak,
            "off_peak_cost": bill.offpeak,
            "charge_generation_peak": bill.peak,
            "charge_generation_offpeak": bill.offpeak,
            "charge_afa": bill.afa,
            "charge_capacity": bill.capacity,
            "charge_network": bill.network,
            "charge_retailing": bill.retail,
            "charge_ict": bill.ict,
            "charge_service_tax": bill.service_tax,
            "charge_kwtbb": bill.kwtbb,
            "rebate_nem_peak": bill.nem_peak,
            "rebate_nem_offpeak": bill.nem_offpeak,
            "rebate_nem_capacity": bill.nem_capacity,
            "rebate_nem_network": bill.nem_network,
            "rebate_insentif": bill.nem_ict,
            "nem_excess_kwh": bill.nem_excess_kwh,
            "nem_applied": bill.nem_applied,
            "nem_total_uncapped": bill.nem_uncapped,
            "rate_generation_peak": peak_rate,
            "rate_generation_offpeak": offpeak_rate,
            "rate_capacity": rates.capacity,
            "rate_network": rates.network,
            # Export is credited at the rate the import is charged at.
            "rate_nem_peak": peak_rate,
            "rate_nem_offpeak": offpeak_rate,
            "rate_ict": bill.ict_rate,
            "rate_import": 0.0,  # Not used in ToU (uses peak/offpeak instead)
            "rate_afa": afa_rate,
            "tariff_source": self.tariff_source(),
            "tariff_last_updated": self._tariff_last_updated(),
        }

    def _calculate_non_tou_costs(
        self,
        import_kwh: float,
        export_kwh: float,
        cycle: Optional[Cycle] = None,
        as_of: Optional[date] = None,
        rule_for: Optional[RuleFor] = None,
    ) -> Dict[str, Any]:
        """Calculate the general tariff bill of a cycle's usage up to the bill date."""
        import_kwh = self._round_usage(import_kwh)
        bill, rates, _ = self._calculate_costs(
            import_kwh, export_kwh, None, cycle, as_of, rule_for
        )
        
        return {
            "total_cost": bill.total,
            "peak_cost": bill.peak,
            "off_peak_cost": bill.offpeak,
            "charge_afa": bill.afa,
            "nem_excess_kwh": bill.nem_excess_kwh,
            "rate_import": rates.general[1 if import_kwh > rates.tier_kwh else 0],
            "rate_capacity": rates.capacity,
            "rate_network": rates.network,
            "rate_ict": bill.ict_rate,
        }

    def _calculate_predictions(
        self,
        now: datetime,
        monthly_import: float,
        monthly_peak: float,
        monthly_offpeak: float,
        monthly_export: float,
    ) -> Dict[str, Any]:
        """Predict the bill of the whole billing cycle from the trend and history."""
        cycle = self._cycle
        cycle_days = (cycle.end - cycle.start).days + 1
        days_elapsed = min(max((now.date() - cycle.start).days + 1, 1), cycle_days)
        
        def full_cycle_cost(import_kwh: float, peak: float, offpeak: float, export: float) -> float:
            if self._tou_enabled:
                costs = self._calculate_tou_costs(peak, offpeak, export, as_of=cycle.end)
            else:
                costs = self._calculate_non_tou_costs(import_kwh, export, as_of=cycle.end)
            return costs["total_cost"]
        
        # Trend: the usage so far continues to the end of the cycle
        scale = cycle_days / days_elapsed
        projected_import = monthly_import * scale
        trend_prediction = full_cycle_cost(
            projected_import, monthly_peak * scale, monthly_offpeak * scale, monthly_export * scale
        )
        tolerance = trend_prediction * 0.05  # 5% dynamic tolerance
        
        predictions = {
            "days_elapsed": days_elapsed,
            "days_remaining": cycle_days - days_elapsed,
            "daily_average_kwh": self._round_energy(monthly_import / days_elapsed),
            "daily_average_cost": self._round_currency(self._last_calculated_cost / days_elapsed),
            "predicted_monthly_kwh": self._round_energy(projected_import),
            "predicted_from_trend": trend_prediction,
            "predicted_from_history": None,
            "prediction_tolerance": self._round_currency(tolerance),
            "prediction_range_min": self._round_currency(trend_prediction - tolerance),
            "prediction_range_max": self._round_currency(trend_prediction + tolerance),
        }
        
        # History: average of the last 3 months (or fewer if not available)
        history = [
            month for month in self._historical_months.values()
            if _is_usage(month) and "total_kwh" in month
        ]
        if len(history) >= 2:
            recent_months = history[-3:]
            total_kwh = sum(m["total_kwh"] for m in recent_months)
            avg_historical_kwh = total_kwh / len(recent_months)
            hist_export = sum(m.get("export_kwh", 0) for m in recent_months) / len(recent_months)
            
            # Use current peak/offpeak ratio, or the historical one if available
            if monthly_import > 0:
                peak_ratio = monthly_peak / monthly_import
            else:
                hist_peak = sum(m.get("peak_kwh", 0) for m in recent_months)
                peak_ratio = hist_peak / total_kwh if hist_peak > 0 and total_kwh > 0 else 0.6
            
            historical_prediction = full_cycle_cost(
                avg_historical_kwh,
                avg_historical_kwh * peak_ratio,
                avg_historical_kwh * (1 - peak_ratio),
                hist_export,
            )
            predictions["predicted_from_history"] = historical_prediction
            
            # HYBRID: Weighted prediction based on days elapsed
            if days_elapsed < 7:
                # Early in the cycle: trust history more (70% history, 30% trend)
                weight_trend = 0.3
            elif days_elapsed > 20:
                # Late in the cycle: trust current trend more (80% trend, 20% history)
                weight_trend = 0.8
            else:
                # Middle of the cycle: balanced (60% trend, 40% history)
                weight_trend = 0.6
            
            weight_history = 1 - weight_trend
            hybrid_prediction = (trend_prediction * weight_trend + 
                               historical_prediction * weight_history)
            
            predictions["predicted_monthly_cost"] = self._round_currency(hybrid_prediction)
            
            # Set confidence level
            months_count = len(history)
            predictions["prediction_confidence"] = "High" if months_count >= 3 else "Medium"
            
            # Populate prediction method sensor
            trend_percent, history_percent = round(weight_trend * 100), round(weight_history * 100)
            predictions["prediction_method"] = "Hybrid (Cost + History)"
            predictions["prediction_method_details"] = {
                "method": "hybrid",
                "trend_weight": trend_percent,
                "history_weight": history_percent,
                "historical_months": months_count,
                "description": f"Using hybrid prediction: {trend_percent}% usage trend (RM {trend_prediction:.2f}) + {history_percent}% historical average (RM {historical_prediction:.2f}) = RM {hybrid_prediction:.2f}"
            }
        else:
            # No history: use the trend only
            predictions["predicted_monthly_cost"] = trend_prediction
            predictions["prediction_confidence"] = "Low" if days_elapsed < 7 else "Medium"
            
            # Populate prediction method sensor
            predictions["prediction_method"] = "Cost Trend"
            predictions["prediction_method_details"] = {
                "method": "cost_trend",
                "trend_weight": 100,
                "history_weight": 0,
                "historical_months": 0,
                "description": f"Using usage trend: {monthly_import:.0f} kWh over {days_elapsed} days = {projected_import:.0f} kWh over the {cycle_days}-day billing cycle = RM {trend_prediction:.2f} ± {tolerance:.2f}"
            }
        
        return predictions

    # =========================================================================
    # OPTIMIZATION SENSORS - AFA Sweet Spot Analysis
    # =========================================================================

    def _simulate_bill_for_import(
        self,
        target_import_kwh: float,
        export_kwh: float,
        current_import_kwh: Optional[float] = None,
        return_both: bool = False,
    ) -> Union[float, Dict[str, float]]:
        """Simulate bill for a hypothetical import kWh.
        
        Uses the same calculation logic as the main update cycle,
        but with a specified import value instead of actual.
        
        For ToU mode: distributes delta (target - current) proportionally 
        to current peak/offpeak ratio, then adds to current peak/offpeak.
        For non-ToU mode: uses target_import_kwh directly.
        
        Args:
            target_import_kwh: Hypothetical total import kWh
            export_kwh: Export kWh (fixed, from actual data)
            current_import_kwh: Current import for delta-based distribution (optional)
            return_both: If True, returns dict with both tou and non_tou costs,
                and the AFA charge in the primary one
            
        Returns:
            Total bill in MYR (float) or dict if return_both=True
        """
        # Get current peak/offpeak for proportional distribution
        current_peak = self._monthly_data.get("import_peak", 0)
        current_offpeak = self._monthly_data.get("import_offpeak", 0)
        current_total = current_peak + current_offpeak
        
        # Calculate peak ratio for distribution
        if current_total > 0:
            peak_ratio = current_peak / current_total
        else:
            peak_ratio = 0.5  # Default assumption: 50% peak when no data
        
        # For ToU simulation: distribute delta proportionally
        if current_import_kwh is not None and current_total > 0:
            # Delta-based distribution: add delta proportionally to current values
            delta = target_import_kwh - current_import_kwh
            sim_peak = current_peak + (delta * peak_ratio)
            sim_offpeak = current_offpeak + (delta * (1 - peak_ratio))
        else:
            # Absolute distribution when no current reference
            sim_peak = target_import_kwh * peak_ratio
            sim_offpeak = target_import_kwh * (1 - peak_ratio)
        
        # Ensure non-negative values
        sim_peak = max(0.0, sim_peak)
        sim_offpeak = max(0.0, sim_offpeak)
        
        # Calculate costs
        tou_result = self._calculate_tou_costs(sim_peak, sim_offpeak, export_kwh)
        non_tou_result = self._calculate_non_tou_costs(target_import_kwh, export_kwh)
        
        if return_both:
            return {
                "tou": tou_result["total_cost"],
                "non_tou": non_tou_result["total_cost"],
                "afa": (tou_result if self._tou_enabled else non_tou_result)["charge_afa"],
            }
        
        # Return primary cost based on ToU mode
        if self._tou_enabled:
            return tou_result["total_cost"]
        else:
            return non_tou_result["total_cost"]

    def _generate_afa_explanation_v2(
        self,
        zone: str,
        label: str,
        current_import: float,
        best_target: float,
        cost_now: float,
        cost_target: float,
        marginal_rate: float,
        avg_rate_now: Optional[float],
    ) -> str:
        """Generate human-readable explanation using rate-based messaging.
        
        Focuses on marginal rate and average rate to explain recommendations.
        
        Args:
            zone: "weird", "value", "normal", "stay_put", or "above_threshold"
            label: "saves_money", "super_value", "value", "normal", "expensive", "stay_put"
            current_import: Current month import kWh
            best_target: Recommended target kWh
            cost_now: Bill at current import
            cost_target: Bill at best target
            marginal_rate: Cost per extra kWh to target
            avg_rate_now: Current average cost per kWh
            
        Returns:
            Explanation string
        """
        delta_kwh = best_target - current_import
        delta_cost = cost_target - cost_now
        avg_rate_str = f"RM {avg_rate_now:.2f}/kWh" if avg_rate_now else "N/A"
        
        if label == "saves_money":
            # Negative marginal rate - using more saves money
            savings = -delta_cost
            return (
                f"Weird zone: Using more saves money! "
                f"Current: {current_import:.0f} kWh (RM {cost_now:.2f}). "
                f"Target: {best_target:g} kWh (RM {cost_target:.2f}). "
                f"Add {delta_kwh:.0f} kWh to save RM {savings:.2f}."
            )
        
        if label == "super_value":
            return (
                f"Super value! Extra kWh to {best_target:g} kWh costs only "
                f"RM {marginal_rate:.2f}/kWh (vs {avg_rate_str} average). "
                f"Current: {current_import:.0f} kWh (RM {cost_now:.2f}). "
                f"Add {delta_kwh:.0f} kWh for RM {delta_cost:.2f} extra."
            )
        
        if label == "value":
            return (
                f"Value opportunity: Extra kWh to {best_target:g} kWh costs "
                f"RM {marginal_rate:.2f}/kWh (below {avg_rate_str} average). "
                f"Current: {current_import:.0f} kWh (RM {cost_now:.2f}). "
                f"Add {delta_kwh:.0f} kWh for RM {delta_cost:.2f} extra."
            )
        
        if label == "stay_put":
            return (
                f"Stay put: No value in adding kWh. "
                f"Current: {current_import:.0f} kWh (RM {cost_now:.2f}, {avg_rate_str}). "
                f"Extra kWh would cost more than your average rate."
            )
        
        if label == "expensive":
            return (
                f"Extra kWh would cost more than average. "
                f"Current: {current_import:.0f} kWh (RM {cost_now:.2f}, {avg_rate_str}). "
                f"No recommendation to increase usage."
            )
        
        # Normal (low usage, not near threshold)
        return (
            f"Current: {current_import:.0f} kWh (RM {cost_now:.2f}, {avg_rate_str}). "
            f"No immediate action recommended."
        )

    def _calculate_optimization_data(self) -> Dict[str, Any]:
        """Calculate all optimization sensor data in one pass.
        
        Uses MARGINAL RATE approach to find the best target import near the threshold.
        Computes SEPARATE recommendations for ToU and non-ToU models.
        
        Key principles:
        - Target is always >= current_import (practical, actionable)
        - Search range: from 50 kWh below the threshold in 5 kWh steps, and 1 kWh above it
        - saves_money is only possible if the bill 1 kWh above the threshold is lower than now
        - Primary metric: marginal rate = (cost_target - cost_now) / (target - current)
        - Labels based on marginal rate vs average rate
        - Option B gating: only recommend if label is favorable (saves_money/super_value/value)
        - Z2-B: stay_put zone when current is in that range and not worth moving up
        - Both ToU and non-ToU computed independently
        
        Returns:
            Dict with keys for all optimization sensors and rich attributes
        """
        FAVORABLE_LABELS = {"saves_money", "super_value", "value"}
        threshold = self.current_threshold().value
        stay_put_from = threshold - 50  # Z2-B: only use stay_put zone when >= this
        
        # Get current month data
        current_import = self._round_usage(self._monthly_data.get("import_total", 0.0))
        export_total = self._monthly_data.get("export_total", 0.0)
        
        # Get costs at current import (both models)
        costs_now = self._simulate_bill_for_import(
            current_import, export_total, current_import, return_both=True
        )
        cost_now_tou = costs_now["tou"]
        cost_now_non_tou = costs_now["non_tou"]
        
        # Primary cost based on mode
        cost_now_primary = cost_now_tou if self._tou_enabled else cost_now_non_tou
        
        # Average rate now (cost / kWh)
        if current_import > 0:
            avg_rate_now_tou = cost_now_tou / current_import
            avg_rate_now_non_tou = cost_now_non_tou / current_import
        else:
            avg_rate_now_tou = None
            avg_rate_now_non_tou = None
        
        # Cost at exactly the threshold, which is still exempt. The names with
        # 600 in them are older than the 800 kWh threshold.
        costs_600 = self._simulate_bill_for_import(
            threshold, export_total, current_import, return_both=True
        )
        cost_600_tou = costs_600["tou"]
        cost_600_non_tou = costs_600["non_tou"]
        cost_600_primary = cost_600_tou if self._tou_enabled else cost_600_non_tou
        
        # Edge case: already above the threshold
        if current_import > threshold:
            return self._build_above_threshold_result(
                threshold, costs_now["afa"],
                current_import, export_total, 
                cost_now_tou, cost_now_non_tou,
                cost_600_tou, cost_600_non_tou,
                avg_rate_now_tou, avg_rate_now_non_tou
            )
        
        # The first kWh above the threshold brings AFA, retail charge and tax
        costs_above = self._simulate_bill_for_import(
            threshold + 1, export_total, current_import, return_both=True
        )
        cost_above_primary = costs_above["tou"] if self._tou_enabled else costs_above["non_tou"]
        
        # =========================================================================
        # MARGINAL RATE OPTIMIZATION: Find best target near the threshold
        # =========================================================================
        
        candidates = [stay_put_from + step for step in range(0, 55, 5)] + [threshold + 1]
        
        # Evaluate each candidate for BOTH models
        best_target_tou = None
        best_marginal_tou = float('inf')
        best_label_tou = None
        best_target_non_tou = None
        best_marginal_non_tou = float('inf')
        best_label_non_tou = None
        
        evaluated_targets = []
        
        for target in candidates:
            delta_kwh = target - current_import
            
            # Skip what is already used. Below 1 kWh the rounding of the bill
            # to a sen hides the marginal rate.
            if delta_kwh < 1:
                continue
            
            # Simulate cost at this target
            costs_target = self._simulate_bill_for_import(
                float(target), export_total, current_import, return_both=True
            )
            
            # Marginal rate = (cost_target - cost_now) / delta_kwh
            marginal_tou = (costs_target["tou"] - cost_now_tou) / delta_kwh
            marginal_non_tou = (costs_target["non_tou"] - cost_now_non_tou) / delta_kwh
            
            # Classify labels for this candidate
            label_tou_candidate = self._classify_marginal_label(
                marginal_tou, avg_rate_now_tou, costs_above["tou"] < cost_now_tou
            )
            label_non_tou_candidate = self._classify_marginal_label(
                marginal_non_tou, avg_rate_now_non_tou, costs_above["non_tou"] < cost_now_non_tou
            )
            
            evaluated_targets.append({
                "target_kwh": target,
                "delta_kwh": delta_kwh,
                "cost_tou_myr": self._round_currency(costs_target["tou"]),
                "cost_non_tou_myr": self._round_currency(costs_target["non_tou"]),
                "marginal_tou_myr_per_kwh": self._round_rate(marginal_tou),
                "marginal_non_tou_myr_per_kwh": self._round_rate(marginal_non_tou),
                "label_tou": label_tou_candidate,
                "label_non_tou": label_non_tou_candidate,
            })
            
            # Track best (lowest marginal rate) for each model
            if marginal_tou < best_marginal_tou:
                best_marginal_tou = marginal_tou
                best_target_tou = target
                best_label_tou = label_tou_candidate
            if marginal_non_tou < best_marginal_non_tou:
                best_marginal_non_tou = marginal_non_tou
                best_target_non_tou = target
                best_label_non_tou = label_non_tou_candidate
        
        # =========================================================================
        # OPTION B GATING: Apply per-model stay_put logic
        # Only recommend if label is favorable, otherwise stay at current
        # =========================================================================
        
        # ToU model gating
        if best_label_tou is None or best_label_tou not in FAVORABLE_LABELS:
            # Not favorable - recommend staying at current
            final_target_tou = current_import
            final_marginal_tou = 0.0
            # Z2-B: only use stay_put zone when >= threshold, else normal
            if current_import >= stay_put_from:
                final_label_tou = "stay_put"
                zone_tou = "stay_put"
            else:
                final_label_tou = best_label_tou if best_label_tou else "normal"
                zone_tou = "normal"
        else:
            # Favorable - recommend moving to target
            final_target_tou = best_target_tou
            final_marginal_tou = best_marginal_tou
            final_label_tou = best_label_tou
            # Zone based on label
            if final_label_tou == "saves_money":
                zone_tou = "weird"
            elif final_label_tou in ["super_value", "value"]:
                zone_tou = "value"
            else:
                zone_tou = "normal"
        
        # Non-ToU model gating
        if best_label_non_tou is None or best_label_non_tou not in FAVORABLE_LABELS:
            # Not favorable - recommend staying at current
            final_target_non_tou = current_import
            final_marginal_non_tou = 0.0
            # Z2-B: only use stay_put zone when >= threshold, else normal
            if current_import >= stay_put_from:
                final_label_non_tou = "stay_put"
                zone_non_tou = "stay_put"
            else:
                final_label_non_tou = best_label_non_tou if best_label_non_tou else "normal"
                zone_non_tou = "normal"
        else:
            # Favorable - recommend moving to target
            final_target_non_tou = best_target_non_tou
            final_marginal_non_tou = best_marginal_non_tou
            final_label_non_tou = best_label_non_tou
            # Zone based on label
            if final_label_non_tou == "saves_money":
                zone_non_tou = "weird"
            elif final_label_non_tou in ["super_value", "value"]:
                zone_non_tou = "value"
            else:
                zone_non_tou = "normal"
        
        # Primary values based on mode
        final_target = final_target_tou if self._tou_enabled else final_target_non_tou
        final_marginal = final_marginal_tou if self._tou_enabled else final_marginal_non_tou
        primary_label = final_label_tou if self._tou_enabled else final_label_non_tou
        zone = zone_tou if self._tou_enabled else zone_non_tou
        
        # Get costs at final targets (for each model)
        costs_final_tou = self._simulate_bill_for_import(
            float(final_target_tou), export_total, current_import, return_both=True
        )
        costs_final_non_tou = self._simulate_bill_for_import(
            float(final_target_non_tou), export_total, current_import, return_both=True
        )
        
        # Average rate at final targets
        avg_rate_target_tou = costs_final_tou["tou"] / final_target_tou if final_target_tou > 0 else None
        avg_rate_target_non_tou = costs_final_non_tou["non_tou"] / final_target_non_tou if final_target_non_tou > 0 else None
        
        # Zone classification for backward compatibility
        weird_zone = zone == "weird"
        value_zone = zone == "value"
        
        # Delta calculations (per model)
        delta_to_target_tou = final_target_tou - current_import
        delta_to_target_non_tou = final_target_non_tou - current_import
        delta_cost_to_target_tou = costs_final_tou["tou"] - cost_now_tou
        delta_cost_to_target_non_tou = costs_final_non_tou["non_tou"] - cost_now_non_tou
        
        # Primary deltas
        delta_to_target = final_target - current_import
        delta_cost_primary = delta_cost_to_target_tou if self._tou_enabled else delta_cost_to_target_non_tou
        
        # Savings if at ideal (vs current cost)
        savings_if_ideal = -delta_cost_primary if delta_cost_primary < 0 else 0.0
        
        # AFA optimization savings: positive only if going above the threshold is cheaper
        afa_savings = cost_now_primary - cost_above_primary
        
        # Marginal rate to the threshold (for backward compatibility)
        kwh_to_600 = threshold - current_import
        if kwh_to_600 > 0:
            marginal_to_600_tou = (cost_600_tou - cost_now_tou) / kwh_to_600
            marginal_to_600_non_tou = (cost_600_non_tou - cost_now_non_tou) / kwh_to_600
        else:
            marginal_to_600_tou = None
            marginal_to_600_non_tou = None
        
        avg_marginal_rate = marginal_to_600_tou if self._tou_enabled else marginal_to_600_non_tou
        
        # Generate explanation with new rate-based messaging
        explanation = self._generate_afa_explanation_v2(
            zone=zone,
            label=primary_label,
            current_import=current_import,
            best_target=final_target,
            cost_now=cost_now_primary,
            cost_target=costs_final_tou["tou"] if self._tou_enabled else costs_final_non_tou["non_tou"],
            marginal_rate=final_marginal,
            avg_rate_now=avg_rate_now_tou if self._tou_enabled else avg_rate_now_non_tou,
        )
        
        # Debug logging for validation
        _LOGGER.debug(
            "AFA Optimization: import=%.1f kWh, tou_target=%.1f (%s), non_tou_target=%.1f (%s), "
            "primary=%s, zone=%s",
            current_import, final_target_tou, final_label_tou,
            final_target_non_tou, final_label_non_tou,
            "tou" if self._tou_enabled else "non_tou", zone
        )
        
        return {
            # Main sensor values (backward compatible)
            "ideal_import_kwh": self._round_energy(float(final_target)),
            "ideal_import_kwh_tou": self._round_energy(float(final_target_tou)),
            "ideal_import_kwh_non_tou": self._round_energy(float(final_target_non_tou)),
            "savings_if_ideal_kwh": self._round_currency(max(savings_if_ideal, 0)),
            "afa_optimization_savings": self._round_currency(afa_savings),
            "afa_weird_zone": weird_zone,
            "afa_value_zone": value_zone,
            "afa_explanation": explanation,
            
            # Zone and labels
            "optimization_zone": zone,
            "primary_label": primary_label,
            "primary_model": "tou" if self._tou_enabled else "non_tou",
            
            # Current state
            "current_import_kwh": self._round_energy(current_import),
            "export_total_kwh": self._round_energy(export_total),
            
            # ToU metrics (normalized keys with unit suffixes)
            "tou": {
                "cost_now_myr": self._round_currency(cost_now_tou),
                "cost_target_myr": self._round_currency(costs_final_tou["tou"]),
                "cost_600_myr": self._round_currency(cost_600_tou),
                "recommended_target_kwh": self._round_energy(final_target_tou),
                "delta_kwh": self._round_energy(delta_to_target_tou),
                "delta_cost_myr": self._round_currency(delta_cost_to_target_tou),
                "marginal_rate_myr_per_kwh": self._round_rate(final_marginal_tou),
                "marginal_rate_to_600_myr_per_kwh": self._round_rate(marginal_to_600_tou),
                "avg_rate_now_myr_per_kwh": self._round_rate(avg_rate_now_tou),
                "avg_rate_target_myr_per_kwh": self._round_rate(avg_rate_target_tou),
                "label": final_label_tou,
                "zone": zone_tou,
                # Backward compatibility aliases
                "best_target_kwh": self._round_energy(final_target_tou),
                "delta_kwh_to_target": self._round_energy(delta_to_target_tou),
                "delta_cost_to_target_myr": self._round_currency(delta_cost_to_target_tou),
                "marginal_rate_to_target": self._round_rate(final_marginal_tou),
                "marginal_rate_to_600": self._round_rate(marginal_to_600_tou),
                "avg_rate_now": self._round_rate(avg_rate_now_tou),
                "avg_rate_target": self._round_rate(avg_rate_target_tou),
            },
            
            # Non-ToU metrics (normalized keys with unit suffixes)
            "non_tou": {
                "cost_now_myr": self._round_currency(cost_now_non_tou),
                "cost_target_myr": self._round_currency(costs_final_non_tou["non_tou"]),
                "cost_600_myr": self._round_currency(cost_600_non_tou),
                "recommended_target_kwh": self._round_energy(final_target_non_tou),
                "delta_kwh": self._round_energy(delta_to_target_non_tou),
                "delta_cost_myr": self._round_currency(delta_cost_to_target_non_tou),
                "marginal_rate_myr_per_kwh": self._round_rate(final_marginal_non_tou),
                "marginal_rate_to_600_myr_per_kwh": self._round_rate(marginal_to_600_non_tou),
                "avg_rate_now_myr_per_kwh": self._round_rate(avg_rate_now_non_tou),
                "avg_rate_target_myr_per_kwh": self._round_rate(avg_rate_target_non_tou),
                "label": final_label_non_tou,
                "zone": zone_non_tou,
                # Backward compatibility aliases
                "best_target_kwh": self._round_energy(final_target_non_tou),
                "delta_kwh_to_target": self._round_energy(delta_to_target_non_tou),
                "delta_cost_to_target_myr": self._round_currency(delta_cost_to_target_non_tou),
                "marginal_rate_to_target": self._round_rate(final_marginal_non_tou),
                "marginal_rate_to_600": self._round_rate(marginal_to_600_non_tou),
                "avg_rate_now": self._round_rate(avg_rate_now_non_tou),
                "avg_rate_target": self._round_rate(avg_rate_target_non_tou),
            },
            
            # Backward compatibility attributes
            "cost_now_myr": self._round_currency(cost_now_primary),
            "cost_at_600_myr": self._round_currency(cost_600_primary),
            "ideal_cost_myr": self._round_currency(costs_final_tou["tou"] if self._tou_enabled else costs_final_non_tou["non_tou"]),
            "kwh_to_600": self._round_energy(kwh_to_600),
            "delta_to_ideal_kwh": self._round_energy(delta_to_target),
            "avg_marginal_rate": self._round_rate(avg_marginal_rate),
            "afa_rate": self.rule_for(dt_util.now().date()).afa_rate,
            
            # Debug info
            "evaluated_targets": evaluated_targets,
        }
    
    def _classify_marginal_label(
        self, 
        marginal_rate: float, 
        avg_rate_now: Optional[float],
        can_save: bool,
    ) -> str:
        """Classify marginal rate into a human-readable label.
        
        Labels based on marginal rate relative to average rate:
        - saves_money: marginal < 0 (using more reduces bill) and can_save
        - super_value: marginal <= 0.25 * avg_rate
        - value: marginal <= 0.60 * avg_rate
        - normal: marginal <= 1.00 * avg_rate
        - expensive: marginal > avg_rate
        
        When avg_rate <= 0 (negative bills, early month), use absolute thresholds.
        
        Args:
            marginal_rate: Cost per extra kWh to target
            avg_rate_now: Current average cost per kWh
            can_save: Whether going above the threshold really costs less than now
            
        Returns:
            Label string
        """
        # Saves money: marginal rate is negative
        if marginal_rate < 0:
            return "saves_money" if can_save else "normal"
        
        # Handle edge cases where avg_rate is None, zero, or negative
        if avg_rate_now is None or avg_rate_now <= 0:
            # Use absolute thresholds
            if marginal_rate <= 0.05:  # Very cheap
                return "value"
            else:
                return "normal"
        
        # Relative thresholds based on average rate
        if marginal_rate <= 0.25 * avg_rate_now:
            return "super_value"
        elif marginal_rate <= 0.60 * avg_rate_now:
            return "value"
        elif marginal_rate <= 1.00 * avg_rate_now:
            return "normal"
        else:
            return "expensive"
    
    def _build_above_threshold_result(
        self,
        threshold: float,
        afa_amount: float,
        current_import: float,
        export_total: float,
        cost_now_tou: float,
        cost_now_non_tou: float,
        cost_600_tou: float,
        cost_600_non_tou: float,
        avg_rate_now_tou: Optional[float],
        avg_rate_now_non_tou: Optional[float],
    ) -> Dict[str, Any]:
        """Build result dict for above_threshold case.
        
        When already above the threshold, there's no target to recommend.
        Just report current state.
        """
        cost_now_primary = cost_now_tou if self._tou_enabled else cost_now_non_tou
        avg_rate_primary = avg_rate_now_tou if self._tou_enabled else avg_rate_now_non_tou
        
        if afa_amount:
            kind = "surcharge" if afa_amount > 0 else "rebate"
            afa_text = f"AFA {kind} of RM {abs(afa_amount):.2f} is active. "
        else:
            afa_text = "AFA is RM 0.00. "
        
        explanation = (
            f"Already above {threshold:g} kWh ({current_import:.0f} kWh). "
            f"{afa_text}"
            f"Average rate: RM {avg_rate_primary:.2f}/kWh."
        )
        
        return {
            # Main sensor values
            "ideal_import_kwh": self._round_energy(current_import),
            "ideal_import_kwh_tou": self._round_energy(current_import),
            "ideal_import_kwh_non_tou": self._round_energy(current_import),
            "savings_if_ideal_kwh": 0.0,
            "afa_optimization_savings": 0.0,
            "afa_weird_zone": False,
            "afa_value_zone": False,
            "afa_explanation": explanation,
            
            # Zone and labels
            "optimization_zone": "above_threshold",
            "primary_label": "above_threshold",
            "primary_model": "tou" if self._tou_enabled else "non_tou",
            
            # Current state
            "current_import_kwh": self._round_energy(current_import),
            "export_total_kwh": self._round_energy(export_total),
            
            # ToU metrics
            "tou": {
                "cost_now_myr": self._round_currency(cost_now_tou),
                "cost_target_myr": self._round_currency(cost_now_tou),
                "cost_600_myr": self._round_currency(cost_600_tou),
                "best_target_kwh": int(current_import),
                "delta_kwh_to_target": 0,
                "delta_cost_to_target_myr": 0.0,
                "marginal_rate_to_target": None,
                "marginal_rate_to_600": None,
                "avg_rate_now": self._round_currency(avg_rate_now_tou) if avg_rate_now_tou else None,
                "avg_rate_target": self._round_currency(avg_rate_now_tou) if avg_rate_now_tou else None,
                "label": "above_threshold",
            },
            
            # Non-ToU metrics
            "non_tou": {
                "cost_now_myr": self._round_currency(cost_now_non_tou),
                "cost_target_myr": self._round_currency(cost_now_non_tou),
                "cost_600_myr": self._round_currency(cost_600_non_tou),
                "best_target_kwh": int(current_import),
                "delta_kwh_to_target": 0,
                "delta_cost_to_target_myr": 0.0,
                "marginal_rate_to_target": None,
                "marginal_rate_to_600": None,
                "avg_rate_now": self._round_currency(avg_rate_now_non_tou) if avg_rate_now_non_tou else None,
                "avg_rate_target": self._round_currency(avg_rate_now_non_tou) if avg_rate_now_non_tou else None,
                "label": "above_threshold",
            },
            
            # Backward compatibility attributes
            "cost_now_myr": self._round_currency(cost_now_primary),
            "cost_at_600_myr": self._round_currency(cost_600_tou if self._tou_enabled else cost_600_non_tou),
            "ideal_cost_myr": self._round_currency(cost_now_primary),
            "kwh_to_600": 0.0,
            "delta_to_ideal_kwh": 0.0,
            "avg_marginal_rate": None,
            "afa_rate": self.rule_for(dt_util.now().date()).afa_rate,
            
            # Debug info
            "evaluated_targets": [],
        }


class TNBSensor(KeepsName, CoordinatorEntity, RestoreEntity, SensorEntity):
    """TNB Calculator sensor entity."""

    def __init__(
        self,
        coordinator: TNBDataCoordinator,
        sensor_type: str,
        name: str,
        unit: Optional[str],
        device_class: Optional[str],
        state_class: Optional[str],
        entity_category: Optional[str],
        entry_id: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._sensor_type = sensor_type
        self._attr_name = f"{DEFAULT_NAME} {name}"
        self._attr_unique_id = f"{entry_id}_{sensor_type}"
        self.entity_id = entity_id("sensor", self._attr_name)
        self._attr_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_entity_category = entity_category
        self._attr_device_info = device_info(entry_id, sensor_type)

    @property
    def native_unit_of_measurement(self) -> Optional[str]:
        """Return the unit of measurement."""
        return self._attr_unit_of_measurement

    @property
    def state(self) -> Any:
        """Return the state of the sensor."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self._sensor_type)

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return extra state attributes."""
        if self.coordinator.data is None:
            return {}
        
        attrs: Dict[str, Any] = {}
        
        # Add prediction method details as attributes
        if self._sensor_type == "prediction_method":
            method_details = self.coordinator.data.get("prediction_method_details", {})
            attrs.update({
                "method": method_details.get("method"),
                "trend_weight": method_details.get("trend_weight"),
                "history_weight": method_details.get("history_weight"),
                "historical_months": method_details.get("historical_months"),
                "days_elapsed": self.coordinator.data.get("days_elapsed"),
                "daily_average_cost": self.coordinator.data.get("daily_average_cost"),
                "description": method_details.get("description"),
            })
            return attrs
        
        # Add configuration scenario details as attributes
        if self._sensor_type == "configuration_scenario":
            scenario_details = self.coordinator.data.get("configuration_scenario_details", {})
            attrs.update(scenario_details)
            return attrs
        
        # Add monthly billing history as attributes on monthly_bill sensor
        if self._sensor_type == "monthly_bill":
            # A copy: Home Assistant sees no change when the old state holds the same dict.
            attrs["monthly_history"] = copy.deepcopy(self.coordinator._historical_months)
            attrs["nem_credit_balance_kwh"] = getattr(self.coordinator, "_nem_credit_balance_kwh", 0.0)
            attrs["current_month"] = self.coordinator.data.get("current_month")
            attrs["billing_start_day"] = self.coordinator.data.get("billing_start_day_active")
            return attrs
        
        # Add holiday cache info only to diagnostic sensors
        if self._sensor_type in ["cached_holidays_count", "storage_health"]:
            attrs["cached_holidays"] = self.coordinator.data.get("cached_holidays")
            attrs["cached_holidays_last_fetch"] = self.coordinator.data.get("cached_holidays_last_fetch")
        
        # Add common attributes only to main sensors (costs and energy)
        if self._sensor_type in ["total_cost_tou", "total_cost_non_tou", "import_energy", "export_energy", "net_energy"]:
            attrs["last_update"] = self.coordinator.data.get("last_update")
            attrs["current_month"] = self.coordinator.data.get("current_month")
            attrs["billing_start_day"] = self.coordinator.data.get("billing_start_day_active")
            attrs["billing_start_day_configured"] = self.coordinator.data.get("billing_start_day_configured")
            pending_day = self.coordinator.data.get("billing_start_day_pending")
            if pending_day is not None:
                attrs["billing_start_day_pending"] = pending_day
                attrs["billing_start_day_note"] = (
                    f"New billing start day {pending_day} will activate next billing cycle"
                )
        
        # Add spike detection status to import_energy sensor
        if self._sensor_type == "import_energy":
            attrs["spike_blocked"] = self.coordinator.data.get("import_spike_blocked", False)
            attrs["spike_blocked_value"] = self.coordinator.data.get("import_spike_blocked_value", 0.0)
            attrs["consecutive_rejections"] = self.coordinator.data.get("import_consecutive_rejections", 0)

        # Add ToU energy breakdown to relevant sensors
        if self._sensor_type in ["import_energy", "total_cost_tou"]:
            for key in ["import_peak_energy", "import_offpeak_energy"]:
                value = self.coordinator.data.get(key)
                if value is not None:
                    attrs[key] = value
        
        if self._sensor_type in ["export_energy", "total_cost_tou"]:
            value = self.coordinator.data.get("export_total_energy")
            if value is not None:
                attrs["export_total_energy"] = value
        
        # Add optimization sensor attributes
        optimization_data = self.coordinator.data.get("_optimization_data", {})
        
        # Get ToU and non-ToU metrics from optimization data
        tou_metrics = optimization_data.get("tou", {})
        non_tou_metrics = optimization_data.get("non_tou", {})
        primary_model = optimization_data.get("primary_model", "non_tou")
        
        if self._sensor_type == "ideal_import_kwh":
            primary_metrics = tou_metrics if primary_model == "tou" else non_tou_metrics
            attrs.update({
                "current_month_import_kwh": optimization_data.get("current_import_kwh"),
                "delta_to_target_kwh": optimization_data.get("delta_to_ideal_kwh"),
                "estimated_bill_at_current_myr": optimization_data.get("cost_now_myr"),
                "estimated_bill_at_target_myr": optimization_data.get("ideal_cost_myr"),
                "primary_model": primary_model,
                "primary_label": optimization_data.get("primary_label"),
                "zone": optimization_data.get("optimization_zone"),
                # Rate metrics (normalized keys)
                "avg_rate_now_myr_per_kwh": primary_metrics.get("avg_rate_now_myr_per_kwh"),
                "avg_rate_target_myr_per_kwh": primary_metrics.get("avg_rate_target_myr_per_kwh"),
                "marginal_rate_myr_per_kwh": primary_metrics.get("marginal_rate_myr_per_kwh"),
                # Both models for comparison
                "tou": tou_metrics,
                "non_tou": non_tou_metrics,
            })
        
        if self._sensor_type == "ideal_import_kwh_tou":
            attrs.update({
                "current_month_import_kwh": optimization_data.get("current_import_kwh"),
                "delta_kwh": tou_metrics.get("delta_kwh"),
                "cost_now_myr": tou_metrics.get("cost_now_myr"),
                "cost_target_myr": tou_metrics.get("cost_target_myr"),
                "delta_cost_myr": tou_metrics.get("delta_cost_myr"),
                "label": tou_metrics.get("label"),
                "zone": tou_metrics.get("zone"),
                # Rate metrics
                "avg_rate_now_myr_per_kwh": tou_metrics.get("avg_rate_now_myr_per_kwh"),
                "avg_rate_target_myr_per_kwh": tou_metrics.get("avg_rate_target_myr_per_kwh"),
                "marginal_rate_myr_per_kwh": tou_metrics.get("marginal_rate_myr_per_kwh"),
                "marginal_rate_to_600_myr_per_kwh": tou_metrics.get("marginal_rate_to_600_myr_per_kwh"),
            })
        
        if self._sensor_type == "ideal_import_kwh_non_tou":
            attrs.update({
                "current_month_import_kwh": optimization_data.get("current_import_kwh"),
                "delta_kwh": non_tou_metrics.get("delta_kwh"),
                "cost_now_myr": non_tou_metrics.get("cost_now_myr"),
                "cost_target_myr": non_tou_metrics.get("cost_target_myr"),
                "delta_cost_myr": non_tou_metrics.get("delta_cost_myr"),
                "label": non_tou_metrics.get("label"),
                "zone": non_tou_metrics.get("zone"),
                # Rate metrics
                "avg_rate_now_myr_per_kwh": non_tou_metrics.get("avg_rate_now_myr_per_kwh"),
                "avg_rate_target_myr_per_kwh": non_tou_metrics.get("avg_rate_target_myr_per_kwh"),
                "marginal_rate_myr_per_kwh": non_tou_metrics.get("marginal_rate_myr_per_kwh"),
                "marginal_rate_to_600_myr_per_kwh": non_tou_metrics.get("marginal_rate_to_600_myr_per_kwh"),
            })
        
        if self._sensor_type == "savings_if_ideal_kwh":
            attrs.update({
                "current_bill_myr": optimization_data.get("cost_now_myr"),
                "target_bill_myr": optimization_data.get("ideal_cost_myr"),
                "target_import_kwh": optimization_data.get("ideal_import_kwh"),
                "delta_kwh": optimization_data.get("delta_to_ideal_kwh"),
                "primary_model": primary_model,
                "primary_label": optimization_data.get("primary_label"),
            })
        
        if self._sensor_type == "afa_optimization_savings":
            attrs.update({
                "current_month_import_kwh": optimization_data.get("current_import_kwh"),
                "kwh_to_600": optimization_data.get("kwh_to_600"),
                "cost_if_stop_now_myr": optimization_data.get("cost_now_myr"),
                "cost_if_600kwh_myr": optimization_data.get("cost_at_600_myr"),
                "marginal_rate_to_600_myr_per_kwh": optimization_data.get("avg_marginal_rate"),
                "primary_model": primary_model,
                # Rate comparison
                "avg_rate_now_myr_per_kwh": tou_metrics.get("avg_rate_now") if primary_model == "tou" else non_tou_metrics.get("avg_rate_now"),
            })
        
        if self._sensor_type == "afa_weird_zone":
            attrs.update({
                "savings_myr": optimization_data.get("afa_optimization_savings"),
                "kwh_to_600": optimization_data.get("kwh_to_600"),
                "current_import_kwh": optimization_data.get("current_import_kwh"),
                "primary_label": optimization_data.get("primary_label"),
                "marginal_rate_to_target": tou_metrics.get("marginal_rate_to_target") if primary_model == "tou" else non_tou_metrics.get("marginal_rate_to_target"),
            })
        
        if self._sensor_type == "afa_value_zone":
            primary_metrics = tou_metrics if primary_model == "tou" else non_tou_metrics
            attrs.update({
                "marginal_rate_to_target_myr_per_kwh": primary_metrics.get("marginal_rate_to_target"),
                "avg_rate_now_myr_per_kwh": primary_metrics.get("avg_rate_now"),
                "delta_cost_to_target_myr": primary_metrics.get("delta_cost_to_target_myr"),
                "delta_kwh_to_target": primary_metrics.get("delta_kwh_to_target"),
                "primary_label": optimization_data.get("primary_label"),
            })
        
        if self._sensor_type == "afa_explanation":
            primary_metrics = tou_metrics if primary_model == "tou" else non_tou_metrics
            attrs.update({
                "zone": optimization_data.get("optimization_zone"),
                "explanation": optimization_data.get("afa_explanation"),
                "current_import_kwh": optimization_data.get("current_import_kwh"),
                "cost_now_myr": optimization_data.get("cost_now_myr"),
                "cost_600_myr": optimization_data.get("cost_at_600_myr"),
                "afa_rate": optimization_data.get("afa_rate"),
                # New rate-based attributes
                "primary_model": primary_model,
                "primary_label": optimization_data.get("primary_label"),
                "recommended_target_kwh": optimization_data.get("ideal_import_kwh"),
                "avg_rate_now_myr_per_kwh": primary_metrics.get("avg_rate_now"),
                "avg_rate_target_myr_per_kwh": primary_metrics.get("avg_rate_target"),
                "marginal_rate_to_target_myr_per_kwh": primary_metrics.get("marginal_rate_to_target"),
                "delta_kwh_to_target": primary_metrics.get("delta_kwh_to_target"),
                "delta_cost_to_target_myr": primary_metrics.get("delta_cost_to_target_myr"),
                # Both models for advanced users
                "tou": tou_metrics,
                "non_tou": non_tou_metrics,
            })

        return attrs

    async def async_added_to_hass(self) -> None:
        """Handle entity added to hass."""
        await super().async_added_to_hass()
        state = await self.async_get_last_state()
        if state:
            self._attr_state = state.state


class TNBBillingStartDayNumber(KeepsName, CoordinatorEntity, SensorEntity):
    """Shows the billing start day, which is changed in Configure.

    It was a number entity registered as a sensor, so Home Assistant could never
    edit it. The ID and the attributes of the number entity stay.
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:calendar-start"
    
    def __init__(
        self,
        coordinator: TNBDataCoordinator,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._attr_name = f"{DEFAULT_NAME} Billing Start Day"
        self._attr_unique_id = f"{config_entry.entry_id}_billing_start_day"
        self._attr_device_info = device_info(config_entry.entry_id, "billing_start_day")
        self.entity_id = entity_id("sensor", self._attr_name)
    
    @property
    def native_value(self) -> int:
        """Return the current billing start day."""
        data = self.coordinator.data or {}
        return data.get("billing_start_day_active", self.coordinator._billing_start_day)
    
    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Expose pending billing start day information."""
        data = self.coordinator.data or {}
        attrs: Dict[str, Any] = {
            "min": 1,
            "max": 31,
            "step": 1,
            "mode": "box",
            "billing_start_day_active": data.get("billing_start_day_active", self.coordinator._billing_start_day),
            "billing_start_day_configured": data.get("billing_start_day_configured", self.coordinator._billing_start_day),
        }
        pending_day = data.get("billing_start_day_pending")
        if pending_day is not None:
            attrs["billing_start_day_pending"] = pending_day
            attrs["note"] = f"Will switch to {pending_day} next billing cycle"
        return attrs


class TNBBillingStartDayStatusSensor(KeepsName, CoordinatorEntity, SensorEntity):
    """Sensor entity showing billing start day with pending change info."""

    _attr_icon = "mdi:calendar-start"

    def __init__(
        self,
        coordinator: TNBDataCoordinator,
        config_entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._attr_name = f"{DEFAULT_NAME} Billing Start Day Status"
        self._attr_unique_id = f"{config_entry.entry_id}_billing_start_day_status"
        self._attr_device_info = device_info(config_entry.entry_id, "billing_start_day_status")
        self.entity_id = entity_id("sensor", self._attr_name)

    @property
    def native_value(self) -> Optional[str]:
        """Return formatted billing start day string."""
        data = self.coordinator.data or {}
        active = data.get("billing_start_day_active")
        pending = data.get("billing_start_day_pending")

        if active is None:
            return None

        if pending is None:
            return str(active)

        return f"{active} (→ {pending} next cycle)"

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Expose billing start day metadata."""
        data = self.coordinator.data or {}
        attrs: Dict[str, Any] = {
            "billing_start_day_active": data.get("billing_start_day_active"),
            "billing_start_day_configured": data.get("billing_start_day_configured"),
        }
        pending = data.get("billing_start_day_pending")
        if pending is not None:
            attrs["billing_start_day_pending"] = pending
            attrs["note"] = f"Will switch to {pending} next billing cycle"
        return attrs
