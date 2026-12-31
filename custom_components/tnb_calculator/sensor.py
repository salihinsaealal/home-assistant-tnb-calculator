"""Sensor platform for TNB Calculator integration."""
import asyncio
import copy
import hashlib
import json
import logging
import math
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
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
from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from .check import (
    MAX_HOURS,
    PERIOD,
    Ledger,
    TnbData,
    bill_fits,
    clean,
    compare,
    finished,
    is_balance_after,
    is_dated_for,
    is_enough_balance,
    same_bill,
    take_over,
)
from .const import (
    CALENDARIFIC_BASE_URL,
    CALENDARIFIC_HOLIDAYS_ENDPOINT,
    CONF_CALENDARIFIC_API_KEY,
    CONF_COUNTRY,
    CONF_EXPORT_ENTITY,
    CONF_IMPORT_ENTITY,
    CONF_NEM,
    CONF_REPLACED_EXPORT,
    CONF_REPLACED_IMPORT,
    CONF_SOLAR_POWER,
    CONF_TNB_STATISTIC,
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
from .cycle import ONE_DAY, Cycle, configured_day, from_450, new_cycle, next_cycle, with_day
from .entity import KeepsName, device_info, entity_id, solar_wanted
from .past_hours import (
    SAME,
    TIMEOUT as PAST_TIMEOUT,
    async_changes,
    async_correct,
    async_remove_jumps,
    async_rows_from,
    is_recorded,
)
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
    NOISE_KWH,
    MeterState,
    Pending,
    Span,
    allocate,
    by_hour,
    migrate,
    resolve,
    step,
    to_kwh,
)
from .tariff import Bill, MonthRule, Rates, RuleFor, calculate_bill
from .tnb_source import MYTNB, TnbBill, async_find, async_read, read_bill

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
UNASSIGNED_KWH = 0.05  # less than this is rounding
# After a start, the recorder first works out the statistics that it missed.
FILL_DELAY = timedelta(minutes=1)
# More than this without a known hour, and days without hours may have been counted.
# A sync then has to replace them all.
UNKNOWN_KWH = 0.5
TNB_READ_INTERVAL = timedelta(hours=1)
TNB_READ_TIMEOUT = 30  # seconds
TNB_LATE = timedelta(days=4)  # it is normally about 2 days behind
# Read from this long before the oldest cycle: whether a lone 00:00 is an hour or a
# whole day depends on the days before it.
TNB_DAYS_BEFORE = timedelta(days=3)
# A restart or a short drop is not worth a warning on the cards.
SHORT_SILENCE = timedelta(minutes=15)
USAGE_KEYS = ("total_kwh", "peak_kwh", "offpeak_kwh", "export_kwh")  # in a history entry
NEM_KEYS = ("nem_carried", "nem_added", "nem_locked")  # what a bill did to the balance
# In a history entry and the closed cycle, but not shown. "nem" is False if the
# cycle closed with NEM off.
INTERNAL_KEYS = (*NEM_KEYS, "nem")
# In the history entry of a cycle whose import, and export, is from TNB's bill. The
# first also says that the entry is final.
BILL_KEYS = ("import_from_bill", "export_from_bill")
# The sensors whose past hours follow a sync, and the one of which only the jump goes
PAST_KEYS = ("import_energy", "import_peak_energy", "import_offpeak_energy", "net_energy")
PAST_BILL = "monthly_bill"
# How long a jump that is done is kept: another one can come in the same minutes.
JUMP_KEPT = timedelta(days=1)
PAST_TRIES = 3  # then the past hours of a cycle stay as they are
# What a sync can change, and what the user can correct
TOTALS = ("import_total", "import_peak", "import_offpeak", "export_total")
ENTRY_KEYS = dict(zip(TOTALS, USAGE_KEYS))  # their names in a history entry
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


def _sentence(refused: ServiceValidationError) -> str:
    """Return its text with the full stop that Home Assistant cuts off."""
    return f"{str(refused).rstrip('.')}."


def _local(hour: int) -> datetime:
    """Return the local start of an hour, given as its number since 1970."""
    return dt_util.as_local(dt_util.utc_from_timestamp(hour * 3600))


def refusal(key: str, **placeholders: str) -> ServiceValidationError:
    """Return the error for something that is not possible now. Its text is in strings.json."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


@dataclass(frozen=True)
class SyncPlan:
    """What a sync will change."""

    cycle: Cycle
    ledger: Ledger  # with TNB's hours
    totals: Dict[str, float]  # the new ones, by their names in TOTALS
    bill: Optional[TnbBill]  # the figures to use of TNB's bill, for the closed cycle
    typed: bool  # whether the user has typed them
    ended: List[Dict[str, Any]]  # the user's corrections that end with it
    others: List[Dict[str, Any]]  # and those that stay
    is_new: bool  # False if there is nothing to change

    def mark(self, hours: range) -> str:
        """Return a short mark of all that this takes from TNB, in these hours of the cycle.

        What the meter counts is not in it.
        """
        bill = self.bill
        figures = (bill.imported, bill.exported, bill.balance) if bill else ()
        taken = [
            self.cycle.start.isoformat(),
            sorted((hour, kwh) for hour, kwh in self.ledger.tnb.items() if hour in hours),
            # 350 and 350.0 are the same.
            [None if kwh is None else float(kwh) for kwh in figures],
        ]
        return hashlib.sha256(json.dumps(taken).encode()).hexdigest()[:16]


def _with_correction(
    items: List[Dict[str, Any]], more: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """Return the corrections with one more, as one entry for each kind and cycle.

    Otherwise an automation could store thousands.
    """
    others = []
    for item in items:
        if (item["cycle"], item["kind"]) == (more["cycle"], more["kind"]):
            kwh = {
                total: item["kwh"].get(total, 0.0) + more["kwh"].get(total, 0.0)
                for total in {**item["kwh"], **more["kwh"]}
            }
            more = {**more, "at": max(item["at"], more["at"]), "kwh": kwh}
        else:
            others.append(item)
    return [*others, more]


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


def _moment_of(jump: Dict[str, Any]) -> float:
    """Return when our sensors jumped."""
    return datetime.fromisoformat(jump["at"]).timestamp()


def _period_of(jump: Dict[str, Any]) -> int:
    """Return the number of the 5 minutes in which our sensors jumped."""
    return int(_moment_of(jump) // PERIOD)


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
        self._nem = bool(config.get(CONF_NEM, True))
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
        self._nem_credit_balance_kwh: float = 0.0  # what past bills left, for the next one
        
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
        # Cycle.to_dict() with "key" (its history entry), "nem_carried" (the NEM
        # balance its bill started from; missing before 5.2, when none was used), "nem_added"
        # (what it changed the balance by, below 0 when it used credit),
        # "nem_locked" (the user has set the balance since),
        # "from_510" (what _bill_of_510() returns, if 5.1 or older closed it),
        # "tou" (it was billed on the ToU tariff), and the "user_threshold" and
        # "afa_override" it was billed with, or null.
        self._closed: Optional[Dict[str, Any]] = None
        # The year that the NEM balance belongs to. It expires when the year ends.
        self._nem_year: int = dt_util.now().year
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

        # The usage by the hour, of the running and the last closed cycle
        self._hours = Ledger()
        # What the user changed the totals by, which is not in the hours: "at",
        # "cycle" (its start), "kind" ("set" or "adjust") and "kwh" by total.
        # Kind "unknown", without kWh, is a correction from before the ledger.
        self._corrections: List[Dict[str, Any]] = []
        # What the syncs with TNB did to each kept cycle, by its start. It is there
        # only while the ledger has synced hours of that cycle:
        # "at": when the last one was
        # "change": kWh that they added to each total. Empty when the user has set
        #   a total since: then there is no Undo.
        # "held": late energy of the meter for synced hours, which no total got
        # "corrections": those of the import, which end with a sync
        # "nem_change": what they did to the NEM balance; "bill": TNB's figures.
        #   Both only for a closed cycle.
        # A cycle with synced hours but without this, because the file was damaged,
        # has no Undo until it is no longer kept.
        self._synced: Dict[str, Dict[str, Any]] = {}
        # The past hours in Home Assistant's statistics that a sync or an Undo changed:
        # the starts of the cycles that are still to be corrected, and of those where
        # it was not possible
        self._to_correct: List[str] = []
        self._past_failed: List[str] = []
        # What our sensors jumped by then: "cycle" (its start), "at" and "by" (by the
        # sensor's key), and "out" once that is out of the statistics. When the cycle is
        # corrected only the bill's, for a day, or until no other cycle needs it.
        self._jumps: List[Dict[str, Any]] = []
        # What the statistics had in the synced hours that the meter did not count, by
        # the cycle's start and the sensor's key, for after an Undo
        self._past_before: Dict[str, Dict[str, Dict[int, float]]] = {}
        # How much of each day is from TNB, in kWh, for as long as the history goes back
        self._tnb_days: Dict[str, float] = {}
        self._past_tries: Dict[str, int] = {}  # not stored
        self._past_lock = asyncio.Lock()
        # Starts the correction in the background; set once Home Assistant has started
        self._correct_past: Optional[Callable[[], None]] = None
        # When the import meter really moved last, while its own time of that is too
        # early because the clock was put back. Noted only while there are synced hours.
        self._last_move: Optional[datetime] = None
        # When the ledger began. Earlier hours come from Home Assistant's
        # statistics, once. A new home has none.
        self._hours_since: datetime = dt_util.now()
        self._hours_filled = True

        # TNB's figures from the MyTNB integration, "current" and "last"; not stored
        self._tnb: Dict[str, TnbData] = {}
        self._tnb_found: List[str] = []  # its statistics, one for each meter
        self._tnb_used: Optional[str] = None  # None when the user has to choose
        self._tnb_read_for: Optional[date] = None  # the start of the running cycle then
        self._tnb_failed = False  # the last read failed, and a warning says so
        self._tnb_lock = asyncio.Lock()  # held during a read, so a newer one ends last
        # Starts a read in the background; set once Home Assistant has started
        self._read_tnb: Optional[Callable[[], None]] = None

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

        def balance(data: Any) -> float:
            if not _is_number(data) or data < 0:
                raise ValueError("not a balance")
            return data

        def flag(data: Any) -> bool:
            if not isinstance(data, bool):
                raise ValueError("not on or off")
            return data

        def year(data: Any) -> int:
            if type(data) is not int or not 2000 <= data <= 2100:
                raise ValueError("not a year")
            return data

        def correction(data: Any) -> Dict[str, Any]:
            timestamp(data["at"])
            date.fromisoformat(data["cycle"])
            text(data["kind"])
            if not all(_is_number(kwh) for kwh in mapping(data["kwh"]).values()):
                raise ValueError("a correction that is not a number")
            return data

        def moment(data: Any) -> datetime:
            if datetime.fromisoformat(data).tzinfo is None:
                raise ValueError("a time without a zone")
            return datetime.fromisoformat(data)

        def last_move(data: Any) -> datetime:
            if moment(data) > dt_util.now() + timedelta(days=366):
                raise ValueError("a time that is too far ahead")
            return moment(data)

        def hours(data: Any) -> Tuple[Ledger, List[Dict[str, Any]], datetime, bool]:
            return (
                Ledger.from_dict(data),
                [correction(item) for item in data["corrections"]],
                moment(data["since"]),
                flag(data["filled"]),
            )

        def sync(data: Any) -> Dict[str, Any]:
            for kwh in (data["change"], data["held"]):
                if not all(
                    total in TOTALS and _is_number(value)
                    for total, value in mapping(kwh).items()
                ):
                    raise ValueError("a change that is not a number")
            if not _is_number(data["nem_change"]):
                raise ValueError("not a change of the balance")
            bill = data["bill"]
            if bill is not None:
                flag(mapping(bill)["typed"])
                if bill["balance"] is not None:
                    balance(bill["balance"])
            return {
                "at": timestamp(data["at"]),
                "change": data["change"],
                "held": data["held"],
                "corrections": [correction(item) for item in data["corrections"]],
                "nem_change": data["nem_change"],
                "bill": bill,
            }

        def starts(data: Any) -> List[str]:
            for start in data:
                date.fromisoformat(start)
            return list(data)

        def tnb_days(data: Any) -> Dict[str, float]:
            for day, kwh in mapping(data).items():
                date.fromisoformat(day)
                if not _is_number(kwh) or kwh < 0:
                    raise ValueError("a day that is not a number")
            return data

        def jump(data: Any) -> Dict[str, Any]:
            date.fromisoformat(data["cycle"])
            moment(data["at"])
            if not all(
                key in (*PAST_KEYS, PAST_BILL) and _is_number(value)
                for key, value in mapping(data["by"]).items()
            ):
                raise ValueError("a jump that is not a number")
            # Without a mark that is surely right, the statistics are looked at again.
            return {
                **{key: data[key] for key in ("cycle", "at", "by")},
                **({"out": True} if data.get("out") is True else {}),
            }

        def past_before(data: Any) -> Dict[str, Dict[int, float]]:
            if not all(
                key in PAST_KEYS and all(map(_is_number, mapping(hours).values()))
                for key, hours in mapping(data).items()
            ):
                raise ValueError("an hour that is not a number")
            return {
                key: {int(hour): kwh for hour, kwh in hours.items()}
                for key, hours in data.items()
            }

        def from_510(data: Any) -> None:
            balance(data["carried"])
            entry = data["entry"]
            names = (*USAGE_KEYS, "total_cost", "nem_excess_kwh")
            if not all(map(_is_number, (data["shift"], *(entry[name] for name in names)))):
                raise ValueError("not a number")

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
                ("nem_carried", balance),
                ("nem", flag),
                ("from_510", from_510),
            ):
                try:
                    if data.get(name) is not None:
                        parse(data[name])
                except Exception as ex:  # the present setting, 0 or NEM on is used instead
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
        self._tnb_days = read("days from TNB", ext.get("tnb_days"), tnb_days, {})
        # After the cycles, which say whether there is usage without its hours.
        self._forget_hours(dt_util.now())
        stored_hours = read("hours", ext.get("hours"), hours, None)
        if stored_hours:
            (
                self._hours, self._corrections, self._hours_since, self._hours_filled,
            ) = stored_hours
            self._last_move = read(
                "last move of the meter", ext["hours"].get("last_move"), last_move, None
            )
            for start, data in read("syncs", ext.get("synced"), mapping, {}).items():
                state = read(f"sync of {start}", data, sync, None)
                if state:
                    self._synced[start] = state
            self._to_correct = read("past hours", ext.get("to_correct"), starts, [])
            self._past_failed = read("past hours", ext.get("past_failed"), starts, [])
            self._jumps = read(
                "jumps", ext.get("jumps"), lambda data: [jump(item) for item in data], []
            )
            for start, data in read(
                "hours before a sync", ext.get("past_before"), mapping, {}
            ).items():
                self._past_before[start] = read(
                    f"hours before the sync of {start}", data, past_before, {}
                )
            self._drop_old_syncs()
        else:
            self._hours_filled = not any(
                self._unassigned(which, prefix)
                for which in ("current", "last") for prefix in METERS
            )
        nem_year = read("NEM year", ext.get("nem_year"), year, None)
        if nem_year is None:
            # A cycle that is over but not closed yet can still use the balance.
            # The clock can be behind at the start.
            today = max(dt_util.now().date(), self._cycle.start)
            nem_year = min(today, self._cycle.end).year
            had = self._nem_credit_balance_kwh
            self._nem_credit_balance_kwh = read(
                "NEM balance", nem_year, self._balance_from_history, had
            )
            self._closed = read(
                "last bill of 5.1", self._closed,
                lambda closed: self._bill_of_510(closed, had), self._closed,
            )
        self._nem_year = nem_year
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

    def _balance_from_history(self, year: int) -> float:
        """Return the NEM balance as if each bill of the year had used what was left.

        Before 5.2 the balance only grew. It is never raised here, and it stays
        if the user has set it since the last bill, or without an export sensor or
        NEM, when no bill uses it. Raise an error when an entry is damaged.
        """
        stored = self._nem_credit_balance_kwh
        if not (self._export_entity and self._nem):
            return stored
        # Without any past bill, only the user can have set it.
        if not self._historical_months or (self._closed and self._closed["nem_locked"]):
            return stored
        return min(stored, self._left_over(year))

    def _left_over(self, year: int, before: Optional[date] = None) -> float:
        """Return what the bills of a year leave, or only those of before a day."""
        bills = []
        for key, entry in self._historical_months.items():
            if "end" in entry:
                end = date.fromisoformat(entry["end"])
            else:  # of 4.5.0, which only has the month in which the cycle started
                start = date.fromisoformat(f"{key}-01")
                end = from_450({
                    "billing_year": start.year,
                    "billing_month": start.month,
                    "billing_start_day": entry["billing_start_day"],
                }).end
            if end.year != year or entry.get("nem") is False or (before and end >= before):
                continue
            if not (_is_number(entry["export_kwh"]) and _is_number(entry["total_kwh"])):
                raise ValueError(f"no usage in the history entry {key}")
            bills.append((end, entry["export_kwh"] - entry["total_kwh"]))
        left = 0.0
        for _, more in sorted(bills):
            left = max(0.0, left + more)
        return round(left, 4)

    def _bill_of_510(self, closed: Dict[str, Any], had: float) -> Dict[str, Any]:
        """Return the closed cycle of 5.1 or older with "from_510", for a sync and its Undo.

        Its bill used no balance, and it stays like that until a sync. "carried" is what
        the bills before it left, and `had` the balance of 5.1. "shift" corrects
        "nem_added" for a sync, so that the two together are the balance of now: then
        billing it again leaves "carried" and what the new bill adds. "entry" is what
        Undo brings back.
        """
        entry = self._historical_months.get(closed["key"])
        if "nem_carried" in closed or not (self._export_entity and self._nem and entry):
            return closed
        cycle = Cycle.from_dict(closed)
        carried = self._left_over(cycle.end.year, cycle.start)
        if not closed["nem_locked"]:  # the balance is still that of 5.1, with this bill's part
            carried = min(carried, max(0.0, round(had - closed["nem_added"], 4)))
        # In kWh, as _balance_from_history() has it. 5.1 worked it out from money.
        added = round(max(0.0, entry["export_kwh"] - entry["total_kwh"]), 4)
        names = (*USAGE_KEYS, "total_cost", "nem_excess_kwh")
        return {
            **closed,
            "nem_added": added,
            "from_510": {
                "carried": carried,
                "shift": round(self._nem_credit_balance_kwh - carried - added, 4),
                "entry": {name: entry[name] for name in names},
            },
        }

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
                "nem_year": self._nem_year,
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
                "hours": {
                    **self._hours.to_dict(),
                    "corrections": self._corrections,
                    "since": self._hours_since.isoformat(),
                    "filled": self._hours_filled,
                    **(
                        {"last_move": self._last_move.isoformat()} if self._last_move else {}
                    ),
                },
                **{
                    name: data for name, data in (
                        ("synced", self._synced),
                        ("to_correct", self._to_correct),
                        ("past_failed", self._past_failed),
                        ("jumps", self._jumps),
                        ("past_before", {
                            start: {
                                key: {str(hour): kwh for hour, kwh in hours.items()}
                                for key, hours in sensors.items()
                            }
                            for start, sensors in self._past_before.items()
                        }),
                        ("tnb_days", self._tnb_days),
                    ) if data  # only after a sync
                },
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
        self._tnb_days = {}
        self._forget_hours(now)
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
        self._nem_year = now.year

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
            if (
                self._read_tnb and not self._stopped
                and self._tnb_read_for != self._cycle.start
            ):
                self._read_tnb()  # for the new cycle, in the background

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
            nem_carried = self._usable_nem(self._cycle.end)
            non_tou_costs = self._calculate_non_tou_costs(
                monthly_import, monthly_export, carried_kwh=nem_carried
            )
            result["total_cost_non_tou"] = non_tou_costs["total_cost"]
            
            # Calculate ToU costs if enabled
            if self._tou_enabled:
                result["import_peak_energy"] = self._round_energy(monthly_peak)
                result["import_offpeak_energy"] = self._round_energy(monthly_offpeak)
                tou_costs = self._calculate_tou_costs(
                    monthly_peak,
                    monthly_offpeak,
                    monthly_export,
                    carried_kwh=nem_carried,
                )
                result["total_cost_tou"] = tou_costs["total_cost"]
                # Add detailed ToU breakdown
                result.update(tou_costs)
            else:
                # ToU not enabled - set to None (shows as "unavailable")
                result["total_cost_tou"] = None
                # Add non-ToU breakdown for peak/off-peak cost sensors
                result["peak_cost"] = non_tou_costs.get("peak_cost", 0.0)
                result["off_peak_cost"] = non_tou_costs.get("off_peak_cost", 0.0)

            # The sensor is the NEM balance after this bill, not only this cycle's
            # excess, with the part that this bill may not use.
            costs = tou_costs if self._tou_enabled else non_tou_costs
            result["nem_excess_kwh"] = self._nem_after(costs, nem_carried)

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
            
            # Calculate today's costs, without the NEM balance: that is for the whole cycle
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

            if self._correct_past and not self._stopped:
                self._correct_past()  # in the background, if there is something to do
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
        carried = self._usable_nem(cycle.end)
        bill, rates, _ = self._calculate_costs(
            billed, exported, peak_kwh, cycle, day, None, carried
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
        # A cycle that ends next year may not use the balance, which goes first. What the
        # cycle adds belongs to the year in which it ends.
        unused = self._nem_credit_balance_kwh - carried
        balance = round(bill.nem_balance_kwh + unused, 4)
        expiring, expires = balance, cycle.end.year
        if cycle.end.year > self._nem_year and (unused > 0 or not balance):
            expiring, expires = unused, self._nem_year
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
                "balance": balance,  # after this bill
                "carried": round(self._nem_credit_balance_kwh, 4),  # before it
                "expiring": round(expiring, 4),  # the part of "balance" that ends first
                "expires": date(expires, 12, 31).isoformat(),
                "exported": self._round_energy(exported),
            } if has_export and self._nem else None,
            # The cards show the export also without NEM, which has no "nem".
            **(
                {"exported": self._round_energy(exported)}
                if has_export and not self._nem else {}
            ),
            "history": self._card_history(),
            # The card "Check with TNB" is only for a home with MyTNB.
            **({"check": True} if self._tnb_found else {}),
            **self._synced_data(),
        }

    def _synced_data(self) -> Dict[str, Any]:
        """Return what the cards show of the syncs with TNB. Nothing without any."""
        fixing = [
            cycle for cycle in self._kept_cycles().values()
            if cycle.start.isoformat() in self._to_correct
        ]
        # The daily energy of these is not TNB's yet.
        days = {
            day: kwh for day, kwh in self._tnb_days.items()
            if not any(cycle.start <= date.fromisoformat(day) <= cycle.end for cycle in fixing)
        }
        current = self._from_tnb("current", self._cycle)
        return {
            **({"tnb_days": days} if days else {}),
            **({"tnb_until": current["until"]} if current["until"] else {}),
            # Not all of the import up to that day is TNB's.
            **({"tnb_gaps": True} if current["gaps"] else {}),
            # The cards read the daily energy again when this changes.
            **({"correcting": True} if fixing else {}),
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
                **({"export_from_bill": True} if entry.get("export_from_bill") is True else {}),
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
        self._note_correction(
            "set",
            import_total=import_total - self._monthly_data.get("import_total", 0.0),
            import_peak=new_peak - self._monthly_data.get("import_peak", 0.0),
            import_offpeak=new_offpeak - self._monthly_data.get("import_offpeak", 0.0),
        )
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
        self._note_correction(
            "adjust", import_total=import_adj, import_peak=peak_adj, import_offpeak=offpeak_adj
        )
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
        self._note_correction("adjust", export_total=export_adj)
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
        self._note_correction(
            "set", export_total=export_total - self._monthly_data.get("export_total", 0.0)
        )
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
            "_cycle", "_closed", "_nem_credit_balance_kwh", "_nem_year", "_user_threshold",
            "_silent", "_read_at", "_starting",
            "_hours", "_corrections", "_hours_since", "_hours_filled", "_synced",
            "_last_move", "_to_correct", "_past_failed", "_jumps", "_past_before",
            "_tnb_days",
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
        this_hour = int(now.timestamp() // 3600)
        shares: Shares = {}
        spans: Dict[str, List[Span]] = {}
        counted: Dict[str, range] = {}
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
            read_before = self._read_at.get(prefix)
            self._forget_silence(prefix)
            self._read_at[prefix] = now
            if meter is None:
                # The 4.5.0 fields can only be judged once the meter reports its unit.
                # One without a unit is taken as kWh, as 4.5.0 did.
                month = getattr(self, "_monthly_data", {})
                meter = migrate(month, prefix, entity_id, unit or "kWh")
            after, used = step(meter, reading, now)
            if only_moved and after.last == meter.last:
                continue
            self._meters[prefix] = after
            if prefix == "import":
                used = self._in_true_time(meter, after, used)
            shares[prefix] = self._share_out(prefix, used)
            spans[prefix] = used
            if meter.last is None:  # knows nothing about earlier hours
                counted[prefix] = range(this_hour, this_hour + 1)
            elif read_before and read_before <= now:
                # Only up to the reading before this one. If the clock was ahead then,
                # that one is later than now; if it was behind, its hour is not after
                # the last counted one. So neither marks an hour.
                until = int(read_before.timestamp() // 3600)
                last = self._hours.last_counted(prefix)
                counted[prefix] = range(until if last is None else last, until + 1)
            units[prefix] = unit
            self._log_reading(prefix, meter, after)

        self._add_usage(now, shares)
        self._book_hours(now, spans, counted)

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

    def _in_true_time(
        self, before: MeterState, after: MeterState, spans: List[Span]
    ) -> List[Span]:
        """Return the import's energy as late energy only where it really is.

        When the clock is behind, new energy seems to be from a time that is synced
        already. It is from after the last time that the meter moved.
        """
        if before.last is None or not (self._hours.tnb or self._last_move):
            self._last_move = None
            return spans
        moved = max(at for at in (before.moved_at, self._last_move, after.moved_at) if at)
        known = self._last_move
        put_back = before.moved_at is not None and after.moved_at < before.moved_at
        last_synced = max(self._hours.tnb, default=0)
        result = []
        for span in spans:
            still_behind = int(span.end.timestamp() // 3600) <= last_synced
            if known and span.start < known < span.end:
                span = Span(span.kwh, known, span.end)
            elif span.end <= span.start or (known and span.start < known and still_behind):
                span = self._at_last_move(span, moved)
            result.append(span)
        if put_back:
            self._last_move = moved
        elif spans and not (known and spans[-1].end <= known and still_behind):
            # The clock is right again, or it was ahead before.
            self._last_move = None
        return result

    def _at_last_move(self, span: Span, moved: datetime) -> Span:
        """Return new energy at the hour in which its meter really moved last.

        If that hour is synced, at the first one after all synced hours.
        """
        last_synced = max(self._hours.tnb, default=0)
        hour, seen = (int(at.timestamp() // 3600) for at in (moved, span.end))
        if hour in self._hours.tnb:
            hour = last_synced + 1
        if seen > last_synced and not any(
            hour in hours and seen in hours
            for hours in map(self._cycle_hours, self._kept_cycles().values())
        ):
            return span  # it would go to the total of another cycle
        return Span(span.kwh, _local(hour), _local(hour))

    def _share_out(
        self, prefix: str, spans: List[Span]
    ) -> Dict[date, Tuple[float, float]]:
        """Return the (peak, off-peak) kWh of each local day.

        Without the energy of synced hours: the totals have TNB's figure for those.
        """
        synced = self._hours.tnb if prefix == "import" else {}
        days: Dict[date, Tuple[float, float]] = {}
        for span in spans:
            # A stored time can be from before a change of the time zone.
            local = Span(span.kwh, dt_util.as_local(span.start), dt_util.as_local(span.end))
            hours = by_hour(local) if synced else {}
            if any(hour in synced for hour in hours):
                shares = [
                    self._share_of_hour(hour, kwh)
                    for hour, kwh in hours.items() if hour not in synced
                ]
            else:
                shares = allocate(local, self._is_holiday_date).items()
            for day, (peak, offpeak) in shares:
                old = days.get(day, (0.0, 0.0))
                days[day] = (old[0] + peak, old[1] + offpeak)
        return days

    def _share_of_hour(self, hour: int, kwh: float) -> Tuple[date, Tuple[float, float]]:
        """Return the local day of an hour, and its kWh as (peak, off-peak)."""
        start = _local(hour)
        day = start.date()
        is_peak = self._is_peak_period(start, self._is_holiday_date(day))
        return day, ((kwh, 0.0) if is_peak else (0.0, kwh))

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
            self._forget_hours(now)
        elif too_early:
            self._close_cycle()
            self._closed = None  # it lies in the future
            self._cycle = new_cycle(today, self._billing_start_day)
            self._monthly_data = self._create_month_bucket(now, self._monthly_data)
            self._forget_hours(now)  # the new totals start at 0

        was_running = True
        while today > self._cycle.end:
            self._book(shares, self._cycle.end)
            # Its bill cannot use the balance of a year before the one it ends in.
            self._expire_nem(self._cycle.end)
            self._close_cycle(keep_empty=was_running)
            was_running = False
            if today - self._cycle.end > MAX_CATCH_UP:
                self._cycle = new_cycle(today, self._cycle.configured_day)
            else:
                self._cycle = next_cycle(self._cycle)
            self._monthly_data = self._create_month_bucket(now, self._monthly_data)
        self._expire_nem(today)
        self._book(shares, date.max)

    # --- The usage by the hour ---

    def _book_hours(
        self,
        now: datetime,
        spans: Dict[str, List[Span]],
        counted: Optional[Dict[str, range]] = None,
    ) -> None:
        """Add energy to its hours, and drop what belongs to old cycles.

        `counted` has, by meter, the hours that it was read in or after, so they
        count also when nothing was used.
        """
        closed = Cycle.from_dict(self._closed) if self._closed else None
        # Up to the end of the cycle, not up to now: when the clock is behind for a
        # moment, later hours are good. So a clock that was ahead can leave hours
        # after now, and who reads the hours must skip those.
        last = max(int(now.timestamp() // 3600), self._cycle_hours(self._cycle).stop - 1)
        first = max(
            self._cycle_hours(closed or self._cycle).start,
            # The cycle that closed last can be long ago when the clock was wrong.
            last - MAX_HOURS + 1,
        )
        for prefix, used in spans.items():
            for span in used:
                hours = by_hour(span)
                self._hours.book(prefix, hours)
                if prefix == "import":
                    self._hold(hours)
        for prefix, hours in (counted or {}).items():
            self._hours.touch(prefix, max(hours.start, first), hours.stop - 1)
        self._hours.trim(first, last)
        kept = {cycle.start.isoformat() for cycle in (closed, self._cycle) if cycle}
        self._corrections = [item for item in self._corrections if item["cycle"] in kept]
        self._drop_old_syncs()

    def _hold(self, hours: Dict[int, float]) -> None:
        """Remember the meter's energy of synced hours, which _share_out() left out."""
        late = {hour: kwh for hour, kwh in hours.items() if hour in self._hours.tnb}
        if not late:
            return
        for which, cycle in self._kept_cycles().items():
            state = self._synced.get(cycle.start.isoformat())
            if state:
                of_cycle = self._cycle_hours(cycle)
                for hour, kwh in late.items():
                    if hour in of_cycle:
                        _, share = self._share_of_hour(hour, kwh)
                        self._add_energy(state["held"], {"import": share}, self._tou_of(which))

    def _has_synced(self, cycle: Cycle) -> bool:
        """Whether any hour of a cycle is synced."""
        return any(hour in self._hours.tnb for hour in self._cycle_hours(cycle))

    def _drop_old_syncs(self) -> None:
        """Forget the syncs of cycles that are not kept, or have no synced hour."""
        starts = {cycle.start.isoformat() for cycle in self._kept_cycles().values()}
        self._to_correct = [start for start in self._to_correct if start in starts]
        self._past_failed = [start for start in self._past_failed if start in starts]
        if not self._to_correct and not self._past_failed:
            # Else one of them can be in the same minutes as a jump that is still there.
            self._jumps = [
                jump for jump in self._jumps
                if abs(dt_util.now() - datetime.fromisoformat(jump["at"])) <= JUMP_KEPT
            ]
        self._past_before = {
            start: hours for start, hours in self._past_before.items() if start in starts
        }
        if self._tnb_days:
            first = min(starts | {
                entry["start"] for entry in self._historical_months.values()
                if isinstance(entry, dict) and isinstance(entry.get("start"), str)
            })
            self._tnb_days = {
                day: kwh for day, kwh in self._tnb_days.items() if day >= first
            }
        if not self._synced:
            return
        kept = {
            cycle.start.isoformat()
            for cycle in self._kept_cycles().values()
            if self._has_synced(cycle)
        }
        self._synced = {
            start: state for start, state in self._synced.items() if start in kept
        }

    def _forget_hours(self, now: datetime) -> None:
        """Start the ledger again, for totals that start at 0 too."""
        self._hours = Ledger()
        self._corrections = []
        self._synced = {}
        self._to_correct, self._past_failed = [], []
        self._jumps, self._past_before = [], {}
        self._last_move = None
        self._hours_since = now
        self._hours_filled = True

    def _note_correction(self, kind: Literal["set", "adjust"], **kwh: float) -> None:
        """Remember what the user changes the totals by. It belongs to no hour."""
        if kind == "set" and "import_total" in kwh:
            self._end_undo()  # the user has said what the total is
        if any(kwh.values()):
            self._corrections = _with_correction(self._corrections, {
                "at": dt_util.now().isoformat(),
                "cycle": self._cycle.start.isoformat(),
                "kind": kind,
                "kwh": kwh,
            })

    def _end_undo(self) -> None:
        """Let the syncs of the running cycle so far stay for good.

        What they changed becomes a correction, which returns if a later sync is
        undone. So it stays known how much of the total has no hour of the meter.
        """
        start = self._cycle.start.isoformat()
        state = self._synced.get(start)
        if not state or not (state["change"] or state["held"]):
            return
        change, held = state["change"], state["held"]
        self._synced[start] = {
            **state,
            "change": {},
            "held": {},
            "corrections": _with_correction(state["corrections"], {
                "at": state["at"],
                "cycle": start,
                "kind": "set",
                "kwh": {
                    total: change.get(total, 0.0) - held.get(total, 0.0)
                    for total in {**change, **held}
                },
            }),
        }

    def _was_corrected(self, cycle: Cycle) -> bool:
        """Whether the user corrected a cycle, as far as is known."""
        start = cycle.start.isoformat()
        synced = self._synced.get(start)
        # A sync ends them, but they stay in Home Assistant's statistics.
        corrections = [*self._corrections, *(synced["corrections"] if synced else [])]
        return any(item["cycle"] == start for item in corrections) or bool(
            cycle == self._cycle
            and _object(self._monthly_data, "calibration").get("last_calibrated")
        )

    def _kept_cycles(self) -> Dict[str, Cycle]:
        """Return the cycles whose hours are kept: "current", and "last" if there is one."""
        cycles = {"current": self._cycle}
        if self._closed:
            cycles["last"] = Cycle.from_dict(self._closed)
        return cycles

    def _cycle_hours(self, cycle: Cycle) -> range:
        """Return the hours of a cycle, as numbers since 1970."""
        return self._hours_between(cycle.start, cycle.end)

    def _hours_between(self, first: date, last: date) -> range:
        """Return the hours of these local days, both included."""
        start, end = (
            int(dt_util.start_of_local_day(day).timestamp() // 3600)
            for day in (first, last + ONE_DAY)
        )
        return range(start, end)

    def _unassigned(
        self, which: Literal["current", "last"], prefix: str = "import"
    ) -> float:
        """Return the kWh in a cycle's total that no hour and no correction explains.

        A sync does not change it: it is of the meter's own total, as Undo gives it back.
        """
        if which == "current":
            cycle = self._cycle
            total = getattr(self, "_monthly_data", {}).get(f"{prefix}_total", 0.0)
        elif self._closed:
            cycle = Cycle.from_dict(self._closed)
            entry = self._closed_entry()
            if not _is_usage(entry):
                return 0.0
            total = entry.get("total_kwh" if prefix == "import" else "export_kwh", 0.0)
        else:
            return 0.0
        start = cycle.start.isoformat()
        corrected = sum(
            item["kwh"].get(f"{prefix}_total", 0.0)
            for item in self._corrections if item["cycle"] == start
        )
        by_the_hour = (
            self._hours.imported if prefix == "import" else self._hours.export.get
        )
        state = self._synced.get(start)
        if state:
            total += state["held"].get(f"{prefix}_total", 0.0)
            total -= state["change"].get(f"{prefix}_total", 0.0)
            corrected += sum(
                item["kwh"].get(f"{prefix}_total", 0.0) for item in state["corrections"]
            )
            if prefix == "import":
                by_the_hour = self._hours.meter.get
        counted = sum(by_the_hour(hour) or 0.0 for hour in self._cycle_hours(cycle))
        left = total - corrected - counted
        return left if left >= UNASSIGNED_KWH else 0.0

    @callback
    def fill_hours_later(self, entry: ConfigEntry) -> None:
        """Fill the hours from before the ledger in the background, if that is still to do."""
        if self._hours_filled:
            return

        @callback
        def fill(_now: datetime) -> None:
            entry.async_create_background_task(
                self.hass, self.async_fill_hours(), f"{DOMAIN} past hours"
            )

        @callback
        def started(_hass: HomeAssistant) -> None:
            entry.async_on_unload(
                async_call_later(
                    self.hass, FILL_DELAY, HassJob(fill, cancel_on_shutdown=True)
                )
            )

        entry.async_on_unload(async_at_started(self.hass, started))

    async def async_fill_hours(self) -> None:
        """Take the hours from before the ledger from our own sensors' statistics, once.

        A cycle that the statistics do not fit stays as it is. Without the
        recorder, the next start tries again.
        """
        if self._hours_filled or self._stopped:
            return
        past = await self._past_usage()
        if past is None or self._hours_filled or self._stopped:
            return
        for which, cycle in self._kept_cycles().items():
            if self._was_corrected(cycle):
                continue  # it is in the statistics of the hour in which it was made
            hours = self._cycle_hours(cycle)
            for prefix, usage in past.items():
                found = {hour: kwh for hour, kwh in usage.items() if hour in hours}
                # A fall is a total that the user took down.
                fits = all(kwh > -UNASSIGNED_KWH for kwh in found.values()) and (
                    sum(found.values()) < self._unassigned(which, prefix) + UNASSIGNED_KWH
                )
                if fits:
                    self._hours.book(
                        prefix, {hour: max(0.0, kwh) for hour, kwh in found.items()}
                    )
                else:
                    _LOGGER.info(
                        "The past hours of %s from %s do not fit its total, so they "
                        "are not used", prefix, cycle.start,
                    )
        self._hours_filled = True
        self._book_hours(dt_util.now(), {})  # drops what is too old
        await self._save_monthly_data()

    async def _past_usage(self) -> Optional[Dict[str, Dict[int, float]]]:
        """Return the kWh by meter and hour that our sensors had until the ledger began.

        None when Home Assistant's statistics cannot be read.
        """
        if "recorder" not in self.hass.config.components:
            _LOGGER.info("No recorder, so the hours from before the update stay unknown")
            return None
        registry = er.async_get(self.hass)
        entities = {
            prefix: registry.async_get_entity_id(
                "sensor", DOMAIN, f"{self._entry_id}_{prefix}_energy"
            )
            for prefix in METERS
        }
        ids = {entity for entity in entities.values() if entity}
        if not ids:
            return {}
        since = self._hours_since
        since_hour = int(since.timestamp() // 3600)
        cycle = Cycle.from_dict(self._closed) if self._closed else self._cycle
        try:
            # Here, because Home Assistant can run without it.
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import (
                statistics_during_period,
            )

            recorder = get_instance(self.hass)
            await recorder.async_block_till_done()
            # The hour of the update is not over, so it only has 5-minute rows.
            hourly, short = [
                await recorder.async_add_executor_job(
                    statistics_during_period, self.hass, dt_util.utc_from_timestamp(first * 3600),
                    since, ids, period, {"energy": "kWh"}, {"change", "sum"},
                )
                for first, period in (
                    (self._cycle_hours(cycle).start, "hour"), (since_hour, "5minute"),
                )
            ]
        except Exception as ex:  # the recorder must not stop anything here
            _LOGGER.warning("Cannot read the past hours from the statistics: %s", ex)
            return None

        past: Dict[str, Dict[int, float]] = {}
        for prefix, entity in entities.items():
            usage, before = {}, None
            for row in hourly.get(entity, []):
                hour = int(row["start"] // 3600)
                if hour < since_hour and row["change"] is not None:
                    usage[hour], before = row["change"], row["sum"]
            sums = [
                row["sum"] for row in short.get(entity, [])
                if row["end"] <= since.timestamp() and row["sum"] is not None
            ]
            if sums and before is not None:
                usage[since_hour] = sums[-1] - before
            past[prefix] = usage
        return past

    # --- The comparison with TNB ---

    @callback
    def watch_tnb(self, entry: ConfigEntry) -> None:
        """Read TNB's figures in the background: after the start, hourly, and at a new cycle."""

        @callback
        def read(_now: Optional[datetime] = None) -> None:
            # Also when it fails, or every update would try again.
            self._tnb_read_for = self._cycle.start
            entry.async_create_background_task(
                self.hass, self.async_refresh_tnb(), f"{DOMAIN} compare with TNB"
            )

        @callback
        def started(_hass: HomeAssistant) -> None:
            self._read_tnb = read
            read()
            entry.async_on_unload(
                async_track_time_interval(
                    self.hass, read, TNB_READ_INTERVAL, cancel_on_shutdown=True
                )
            )

        entry.async_on_unload(async_at_started(self.hass, started))

    async def async_refresh_tnb(self) -> bool:
        """Read what the MyTNB integration has of both cycles. Return whether it worked.

        When it fails, the figures of the last time stay. It is logged once.
        """
        async with self._tnb_lock:
            return await self._read_mytnb()

    async def _read_mytnb(self) -> bool:
        if self._stopped:
            return False
        first = min(cycle.start for cycle in self._kept_cycles().values()) - TNB_DAYS_BEFORE
        try:
            async with asyncio.timeout(TNB_READ_TIMEOUT):
                found = await async_find(self.hass)
                wanted = self.config.get(CONF_TNB_STATISTIC)
                used = found[0] if len(found) == 1 else wanted if wanted in found else None
                rows = await async_read(
                    self.hass, used, dt_util.start_of_local_day(first), dt_util.now()
                ) if used else {}
            data = clean(rows, _local)
        except Exception as ex:  # nothing in MyTNB or the recorder may stop anything here
            if self._stopped or self._tnb_failed:
                return False
            # A home without MyTNB misses nothing.
            self._tnb_failed = bool(
                self._tnb_found
                or self.config.get(CONF_TNB_STATISTIC)
                or self.hass.config_entries.async_entries(MYTNB)
            )
            _LOGGER.log(
                logging.WARNING if self._tnb_failed else logging.DEBUG,
                "Cannot read TNB's usage from the MyTNB integration: %s",
                str(ex) or type(ex).__name__,
            )
            return False
        if self._stopped:
            return False
        self._tnb_failed = False
        self._tnb_found, self._tnb_used = found, used
        self._tnb = {
            which: self._part_of(cycle, [data])
            for which, cycle in self._kept_cycles().items()
        }
        return True

    def _part_of(self, cycle: Cycle, read: Iterable[TnbData]) -> TnbData:
        """Return what TNB has of one cycle."""
        hours = self._cycle_hours(cycle)
        return TnbData(
            {hour: kwh for data in read for hour, kwh in data.hours.items() if hour in hours},
            {
                day: kwh for data in read for day, kwh in data.whole_days.items()
                if cycle.start <= day <= cycle.end
            },
        )

    def _tnb_of(self, cycle: Cycle) -> TnbData:
        """Return what TNB has of a cycle, also if it has closed since the read."""
        return self._part_of(cycle, list(self._tnb.values()))

    def check_data(self) -> Optional[Dict[str, Any]]:
        """Return the comparison of the meter with TNB, or None without MyTNB.

        It only puts together what is in memory, and changes nothing.
        """
        if not self._tnb_found:
            return None
        now = dt_util.now()
        cycles = self._kept_cycles()
        choose = self._tnb_found if self._tnb_used is None else None
        until = self._tnb_until()
        # Without any hour, TNB has sent nothing since these cycles began.
        since = until or dt_util.start_of_local_day(
            min(cycle.start for cycle in cycles.values())
        )
        return {
            "choose": list(choose) if choose else None,
            "until": until.isoformat() if until else None,
            "late": not choose and now - since > TNB_LATE,
            "cycles": {
                which: self._check_cycle(which, cycles[which], now) if which in cycles else None
                for which in ("current", "last")
            },
        }

    def _tnb_until(self) -> Optional[datetime]:
        """Return the start of the last hour that TNB has."""
        last = [
            hour
            for data in self._tnb.values()
            for hour in (
                *data.hours, *(self._hours_between(day, day)[-1] for day in data.whole_days)
            )
        ]
        return _local(max(last)) if last else None

    def _check_cycle(
        self, which: Literal["current", "last"], cycle: Cycle, now: datetime
    ) -> Dict[str, Any]:
        """Return the comparison of one cycle, and what a sync would do to it."""
        state = self._synced.get(cycle.start.isoformat())
        count = (min(cycle.end, now.date()) - cycle.start).days + 1
        preview = self.preview_sync(which)
        why_no_undo = self._why_no_undo(which)
        bill = self._bill_data(which, cycle, preview["can_sync"])
        return {
            "start": cycle.start.isoformat(),
            "end": cycle.end.isoformat(),
            **compare(
                self._tnb_of(cycle),
                self._hours,
                [cycle.start + timedelta(days=i) for i in range(count)],
                int(now.timestamp() // 3600),
                lambda day: self._hours_between(day, day),
                unassigned=self._unassigned(which) > UNKNOWN_KWH,
            ),
            **preview,
            "synced_at": state["at"] if state else None,
            "correcting": cycle.start.isoformat() in self._to_correct,
            "past_failed": cycle.start.isoformat() in self._past_failed,
            "can_undo": why_no_undo is None,
            # Only when there was a sync
            "undo_why": (
                _sentence(why_no_undo) if why_no_undo and self._was_synced(which, cycle) else None
            ),
            "totals": self._present(which, cycle),
            "uses_tnb": self._uses_tnb(which, cycle, bill["bill"]),
            **bill,
        }

    def _uses_tnb(
        self, which: Literal["current", "last"], cycle: Cycle, bill: Optional[Dict[str, Any]]
    ) -> bool:
        """Whether the import is what TNB says now, up to the last synced hour."""
        if which == "last":
            if not _is_usage(self._closed_entry()):
                return False
            if bill and bill["fits"] and not bill["taken"]:
                return False  # The next sync takes this bill.
            if self._is_final():
                return True
        present = self._from_tnb(which, cycle)
        if not present["until"] or present["gaps"]:
            return False
        if self._corrections_ended_by(cycle.start.isoformat(), {"import_total": 0.0})[0]:
            return False  # The user has changed the import since.
        hours, synced = self._cycle_hours(cycle), self._hours.tnb
        last = max(hour for hour in synced if hour in hours)
        now = self._synced_after(self._finished_tnb(cycle), self._tou_of(which))
        return all(
            synced.get(hour) == kwh for hour, kwh in now.items() if hour in hours and hour <= last
        )

    def _present(self, which: Literal["current", "last"], cycle: Cycle) -> Dict[str, Any]:
        """Return the totals of a cycle as they are now, and what of the import is TNB's."""
        if which == "last" and not _is_usage(self._closed_entry()):
            return {
                "import": 0.0, "export": None, "credit": 0.0,
                "tnb": 0.0, "until": None, "bill": False, "gaps": False,
            }
        totals = self._totals_of(which)
        credit = (
            self._sync_figures(self._monthly_data)["credit"] if which == "current"
            else round(self._nem_credit_balance_kwh, 4) if self._nem else 0.0
        )
        return {
            "import": self._round_energy(totals["import_total"]),
            "export": (
                self._round_energy(totals["export_total"]) if self._export_entity else None
            ),
            "credit": credit,
            **self._from_tnb(which, cycle),
        }

    def _from_tnb(self, which: Literal["current", "last"], cycle: Cycle) -> Dict[str, Any]:
        """Return how much of the import is TNB's, up to which day, and if it is the bill's.

        "gaps" says that the meter has a part of it before that day too.
        "tnb" is None when the user has changed the import since the sync.
        """
        total = self._totals_of(which)["import_total"]
        if which == "last" and self._is_final():
            return {
                "tnb": self._round_energy(total), "until": cycle.end.isoformat(), "bill": True,
                "gaps": False,
            }
        hours = self._cycle_hours(cycle)
        synced = {hour: kwh for hour, kwh in self._hours.tnb.items() if hour in hours}
        if not synced:
            return {"tnb": 0.0, "until": None, "bill": False, "gaps": False}
        state, kwh = self._synced.get(cycle.start.isoformat()), sum(synced.values())
        if (state and not state["change"]) or kwh > total + NOISE_KWH:
            return {"tnb": None, "until": None, "bill": False, "gaps": False}
        return {
            "tnb": self._round_energy(kwh),
            "until": _local(max(synced)).date().isoformat(),
            "bill": False,
            "gaps": self._has_gaps(which, cycle, max(synced)),
        }

    def _has_gaps(
        self, which: Literal["current", "last"], cycle: Cycle, last: int
    ) -> bool:
        """Whether usage up to the last synced hour is not TNB's.

        It is the meter's where TNB has nothing, and on Time of Use also on a day of
        which TNB has only the total.
        """
        hours = self._cycle_hours(cycle)
        if any(
            kwh > NOISE_KWH and hour in hours and hour <= last and hour not in self._hours.tnb
            for hour, kwh in self._hours.meter.items()
        ):
            return True
        return self._tou_of(which) and any(
            day <= _local(last).date() for day in self._finished_tnb(cycle).whole_days
        )

    # --- Sync with TNB ---

    def preview_sync(
        self,
        cycle: Literal["current", "last"],
        billed_import: Optional[float] = None,
        billed_export: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Return whether a sync is possible, or why not, and the figures before and after.

        It uses TNB's figures of the last read, and changes nothing.
        """
        try:
            plan = self._plan_sync(cycle, billed_import, billed_export)
        except ServiceValidationError as refused:
            return {
                "can_sync": False, "why": _sentence(refused), "is_new": False,
                "before": None, "after": None, "mark": None,
            }
        if cycle == "current":
            before = self._sync_figures(self._monthly_data)
            after = self._sync_figures({**self._monthly_data, **plan.totals})
        else:
            entry = self._closed_entry()
            before = after = self._closed_figures(entry, self._nem_credit_balance_kwh)
            if plan.is_new:
                after = self._closed_figures(*self._billed_again(
                    self._closed_usage(plan.totals),
                    plan.bill.balance if plan.bill else None,
                    self._closed_for(synced=True),
                ))
        return {
            "can_sync": True, "why": None, "is_new": plan.is_new,
            "before": before, "after": after,
            # Goes back with the sync, which then takes only what was shown.
            "mark": plan.mark(self._cycle_hours(plan.cycle)),
        }

    def _sync_figures(self, totals: Dict[str, Any]) -> Dict[str, float]:
        """Return the import, the bill and the NEM credit (kWh) with these totals."""
        carried = self._usable_nem(self._cycle.end)
        if self._tou_enabled:
            costs = self._calculate_tou_costs(
                totals["import_peak"], totals["import_offpeak"], totals["export_total"],
                carried_kwh=carried,
            )
        else:
            costs = self._calculate_non_tou_costs(
                totals["import_total"], totals["export_total"], carried_kwh=carried
            )
        return {
            "import": self._round_energy(totals["import_total"]),
            "cost": costs["total_cost"],
            "credit": self._nem_after(costs, carried),
        }

    def _closed_figures(self, entry: Dict[str, Any], balance: float) -> Dict[str, float]:
        """Return the same of the closed cycle, from its history entry."""
        return {
            "import": self._round_energy(entry.get("total_kwh", 0.0)),
            "cost": entry.get("total_cost", 0.0),
            "credit": round(balance, 4) if self._nem else 0.0,
        }

    def _tou_of(self, which: Literal["current", "last"]) -> bool:
        """Whether a cycle is billed on Time of Use."""
        if which == "current":
            return self._tou_enabled
        return self._closed_tou(self._closed_usage({}))

    def _closed_entry(self) -> Dict[str, Any]:
        """Return the history entry of the closed cycle. Without any usage it has none."""
        return self._historical_months.get(self._closed["key"], {})

    def _closed_usage(self, totals: Dict[str, float]) -> Dict[str, float]:
        """Return the usage of the closed cycle, for its bill, with these totals instead."""
        entry = self._closed_entry()
        return {
            key: totals[total] if total in totals else entry.get(key, 0.0)
            for total, key in ENTRY_KEYS.items()
        }

    def _totals_of(self, which: Literal["current", "last"]) -> Dict[str, float]:
        """Return the totals of a cycle, by their names in TOTALS."""
        if which == "current":
            return {total: self._monthly_data.get(total, 0.0) for total in TOTALS}
        usage = self._closed_usage({})
        return {total: usage[key] for total, key in ENTRY_KEYS.items()}

    def _cycle_to_change(self, which: Literal["current", "last"]) -> Cycle:
        """Return the cycle of a sync or an Undo."""
        if which == "current":
            return self._cycle
        if not self._closed or not _is_usage(self._closed_entry()):
            raise refusal("sync_no_last")
        return Cycle.from_dict(self._closed)

    def _plan_sync(
        self,
        which: Literal["current", "last"],
        billed_import: Optional[float],
        billed_export: Optional[float],
    ) -> SyncPlan:
        """Return what a sync will do.

        It changes nothing, and raises the reason when a sync is not possible.
        """
        typed = None
        if billed_import is not None or billed_export is not None:
            if which != "last":
                raise refusal("sync_bill_only_last")
            if billed_import is None or (self._export_entity and billed_export is None):
                raise refusal("sync_bill_both")
            typed = TnbBill(None, billed_import, billed_export, None)
        cycle = self._cycle_to_change(which)
        if not self._tnb_found:
            raise refusal("sync_no_mytnb")
        if self._tnb_used is None:
            raise refusal("sync_choose_meter")
        start = cycle.start.isoformat()
        if which == "current" and any(
            _is_usage(entry) and entry.get("start") == start and entry.get("total_kwh")
            for entry in self._historical_months.values()
        ):
            # It closed while the clock was ahead. The rest will be added to that part,
            # so with TNB's hours of the whole cycle the part would count twice.
            raise refusal("sync_closed_before")
        tou = self._tou_of(which)
        data = self._finished_tnb(cycle)
        if not data.hours and (tou or not data.whole_days):
            raise refusal("sync_only_days" if data.whole_days else "sync_nothing_yet")
        synced = self._synced_after(data, tou)
        hours = self._cycle_hours(cycle)
        if self._unassigned(which) > UNKNOWN_KWH:
            # Usage without its hours. In the running cycle it is from before the
            # ledger, in the closed one of any day. All of it has to be in TNB's hours.
            if which == "last":
                if any(hour not in synced for hour in hours):
                    raise refusal("sync_hours_missing_last")
            else:
                began = math.ceil(self._hours_since.timestamp() / 3600)
                if any(hour not in synced for hour in hours if hour < began):
                    raise refusal(
                        "sync_hours_missing",
                        until=f"{dt_util.as_local(self._hours_since):%d %b, %H:%M}",
                    )
        ledger = replace(self._hours, tnb=synced)
        totals = self._import_of(ledger, hours, tou)
        bill, by_user, taken, was_by_user = None, False, None, False
        if which == "last":
            taken, was_by_user = self._taken_bill()
            bill, by_user = self._bill_to_use(cycle, synced, typed)
        if bill:
            totals = self._billed_totals(bill, ledger, hours, tou)
        ended, others = self._corrections_ended_by(start, totals)
        return SyncPlan(
            cycle, ledger, totals, bill, by_user, ended, others,
            is_new=(
                ledger.tnb != self._hours.tnb or bool(ended)
                or (bill, by_user) != (taken, was_by_user)
            ),
        )

    def _finished_tnb(self, cycle: Cycle) -> TnbData:
        """Return what TNB has of a cycle and is over: it can still add to the running hour."""
        return finished(
            self._tnb_of(cycle),
            int(dt_util.now().timestamp() // 3600),
            lambda day: self._hours_between(day, day),
        )

    def _synced_after(self, data: TnbData, tou: bool) -> Dict[int, float]:
        """Return all synced hours after a sync with this data."""
        return take_over(
            data, self._hours.tnb, tou, lambda day: self._hours_between(day, day), _local
        )

    def _corrections_ended_by(
        self, start: str, totals: Dict[str, float]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Return the corrections of a cycle that end with new totals, and all others.

        The import then is the sum of its hours, or of the bill. Those of the export
        stay unless the bill gives it.
        """
        prefixes = tuple({f"{total.split('_')[0]}_" for total in totals})
        ended, others = [], []
        for item in self._corrections:
            kwh = {
                total: value for total, value in item["kwh"].items()
                if item["cycle"] == start and total.startswith(prefixes)
            }
            rest = {total: value for total, value in item["kwh"].items() if total not in kwh}
            if kwh:
                ended.append({**item, "kwh": kwh})
            if rest or not kwh:
                others.append({**item, "kwh": rest})
        return ended, others

    # --- The bill of the closed cycle ---

    def _is_final(self) -> bool:
        """Whether the closed cycle has the figures of TNB's bill."""
        return self._closed_entry().get("import_from_bill") is True

    def _taken_bill(self) -> Tuple[Optional[TnbBill], bool]:
        """Return the figures that the closed cycle has from TNB's bill, if it has.

        Also whether the user typed them. If that is not known they stay, as typed ones do.
        """
        if not self._is_final():
            return None, False
        entry = self._closed_entry()
        state = self._synced.get(self._closed["start"])
        known = state["bill"] if state and state["bill"] else {"balance": None, "typed": True}
        exported = entry["export_kwh"] if entry.get("export_from_bill") is True else None
        return TnbBill(None, entry["total_kwh"], exported, known["balance"]), known["typed"]

    def _why_not_mytnbs(
        self, bill: TnbBill, cycle: Cycle, synced: Dict[int, float]
    ) -> Optional[str]:
        """Return why the figures that MyTNB has are not used for the closed cycle, or None."""
        if bill.imported is None or (self._export_entity and bill.exported is None):
            return "bill_no_figures"
        if bill.dated is None:
            return "bill_no_date"
        return self._why_not(bill, cycle, synced)

    def _why_not(
        self, bill: TnbBill, cycle: Cycle, synced: Dict[int, float]
    ) -> Optional[str]:
        """Return why the import of a bill cannot be the one of the closed cycle, or None."""
        hours = self._cycle_hours(cycle)
        theirs = [synced[hour] for hour in hours if hour in synced]
        return bill_fits(bill, cycle.end, sum(theirs), len(theirs) / len(hours))

    def _bill_to_use(
        self, cycle: Cycle, synced: Dict[int, float], typed: Optional[TnbBill]
    ) -> Tuple[Optional[TnbBill], bool]:
        """Return the figures of TNB's bill for a sync, or None, and whether the user typed them.

        Those that the user types now or has typed before, or else MyTNB's of now, or
        those of an earlier sync. Raise the reason when typed ones cannot be right.
        """
        (taken, by_user), mytnb = self._taken_bill(), read_bill(self.hass)
        if typed:
            problem = self._why_not(typed, cycle, synced)
            if problem:
                raise refusal(problem)
            bill, by_user = typed, True
        elif by_user:
            bill = taken
        elif mytnb and self._why_not_mytnbs(mytnb, cycle, synced) is None:
            bill = mytnb
        elif taken:
            bill = taken
        else:
            return None, False
        balance, _ = self._balance_of_bill(cycle, bill, mytnb)
        if (
            balance is None and taken
            and self._can_leave(taken.balance, bill, self._figures(bill) == self._figures(taken))
            # MyTNB's newer figures come without the balance of the older ones.
            and (bill is not mytnb or self._figures(bill) == self._figures(taken))
        ):
            balance = taken.balance
        return TnbBill(None, *self._figures(bill), balance), by_user

    def _figures(self, bill: TnbBill) -> Tuple[Optional[float], Optional[float]]:
        """Return the import and export of a bill, as far as they are used here."""
        return bill.imported, bill.exported if self._export_entity else None

    def _can_leave(self, balance: Optional[float], bill: TnbBill, same_pdf: bool) -> bool:
        """Whether a NEM balance can be the one after this bill of the closed cycle.

        One from the same PDF is, if it is possible at all, also when we thought that
        the bill started from another balance.
        """
        if balance is None or bill.exported is None:
            return False
        if same_pdf:
            return is_enough_balance(balance, bill.imported, bill.exported)
        return is_balance_after(
            balance, bill.imported, bill.exported,
            self._closed_for(synced=True).get("nem_carried") or 0.0,
        )

    def _balance_of_bill(
        self, cycle: Cycle, bill: TnbBill, mytnb: Optional[TnbBill]
    ) -> Tuple[Optional[float], Optional[str]]:
        """Return the NEM balance that MyTNB has after this bill, if that is sure, or why not.

        Its date is the app's. The balance is read from a PDF, which can be of the
        bill before. Without a balance from here it is worked out from the bill.
        """
        if (
            not self._export_entity or not mytnb or mytnb.balance is None
            or bill.exported is None or self._closed.get("nem") is False
        ):
            return None, None
        if cycle.end.year < self._nem_year:
            return None, "bill_balance_expired"
        if self._closed["nem_locked"]:
            return None, "bill_balance_was_set"
        if mytnb.dated is None or not is_dated_for(mytnb.dated, cycle.end):
            return None, "bill_balance_other_month"
        # The other figures are from the same PDF as the balance, if MyTNB has them.
        same_pdf = mytnb.imported is not None and mytnb.exported is not None
        if not (same_bill(mytnb, bill) and self._can_leave(mytnb.balance, bill, same_pdf)):
            return None, "bill_balance_unsure"
        return mytnb.balance, None

    def _billed_totals(
        self, bill: TnbBill, ledger: Ledger, hours: range, tou: bool
    ) -> Dict[str, float]:
        """Return the totals of a bill. Its peak share is that of TNB's hours."""
        totals = {"import_total": bill.imported}
        if tou:
            theirs = self._import_of(
                ledger, [hour for hour in hours if hour in ledger.tnb], tou
            )
            used = theirs["import_total"]
            totals["import_peak"] = (
                bill.imported * theirs["import_peak"] / used if used else 0.0
            )
            totals["import_offpeak"] = bill.imported - totals["import_peak"]
        if bill.exported is not None:
            totals["export_total"] = bill.exported
        return totals

    def _bill_data(
        self, which: Literal["current", "last"], cycle: Cycle, can_sync: bool
    ) -> Dict[str, Any]:
        """Return what is known of TNB's bill, and whether to ask the user for its figures."""
        nothing = {"bill": None, "ask_bill": False}
        if which == "current" or not _is_usage(self._closed_entry()):
            return nothing
        (taken, by_user), mytnb = self._taken_bill(), read_bill(self.hass)
        problem = "bill_no_figures"
        if mytnb:
            synced = self._synced_after(self._finished_tnb(cycle), self._tou_of(which))
            problem = self._why_not_mytnbs(mytnb, cycle, synced)
        ask = {"ask_bill": can_sync and problem is not None}
        if taken and not by_user and problem is None:
            if self._figures(mytnb) != self._figures(taken):
                taken = None  # MyTNB has newer figures, which the next sync takes
        bill = taken or mytnb
        if bill is None or (bill.imported, bill.exported, bill.balance) == (None, None, None):
            return {**nothing, **ask}
        why = None if taken else problem
        # A balance that a sync has taken was sure then.
        if why is None and not (taken and taken.balance is not None):
            _, why = self._balance_of_bill(cycle, bill, mytnb)
        return {
            "bill": {
                "import": bill.imported,
                "export": bill.exported,
                "balance": bill.balance,
                "fits": bool(taken) or problem is None,
                "why": _sentence(refusal(why)) if why else None,
                "taken": bool(taken),
                "typed": bool(taken) and by_user,
            },
            **ask,
        }

    def _import_of(
        self, ledger: Ledger, hours: Iterable[int], tou: Optional[bool] = None
    ) -> Dict[str, float]:
        """Return the import totals of these hours.

        Also of hours after now, which a clock that was ahead can leave: the
        totals have their energy too.
        """
        totals: Dict[str, float] = {}
        self._add_energy(totals, {"import": (0.0, 0.0)}, tou)
        for hour in hours:
            _, share = self._share_of_hour(hour, ledger.imported(hour) or 0.0)
            self._add_energy(totals, {"import": share}, tou)
        return totals

    async def async_sync_with_tnb(
        self,
        cycle: Literal["current", "last"],
        billed_import: Optional[float] = None,
        billed_export: Optional[float] = None,
        mark: Optional[str] = None,
    ) -> None:
        """Take over the import of each hour that TNB has. Raise the reason if it cannot.

        With the mark of a preview, only if TNB's figures are still the ones of that preview.
        """
        was_read = await self.async_refresh_tnb()
        if self._stopped:
            raise refusal("sync_stopped")
        if not was_read:
            raise refusal("sync_cannot_read")
        # Nothing below waits until the change is complete, so a second sync, or
        # an update, finds all of it.
        self.bring_up_to_date()
        plan = self._plan_sync(cycle, billed_import, billed_export)
        if mark is not None and mark != plan.mark(self._cycle_hours(plan.cycle)):
            raise refusal("sync_changed")
        before, jump = self._shown_now(), None
        with self._all_or_nothing():
            self._apply_sync(cycle, plan)
            if plan.is_new:
                jump = self._note_jump(plan.cycle, before)
        await self._save_monthly_data()
        await self._show_jump(jump)

    def _apply_sync(self, which: Literal["current", "last"], plan: SyncPlan) -> None:
        """Use the hours of a sync, and the bill, and remember what it changes."""
        start = plan.cycle.start.isoformat()
        if not plan.is_new:
            _LOGGER.info("TNB has nothing new for the billing cycle from %s", start)
            return
        state = self._synced.get(start)
        # What was there before the first sync is not known, so there is no Undo.
        unknown = state is None and self._was_synced(which, plan.cycle)
        state = state or {
            "change": {}, "held": {}, "corrections": [], "nem_change": 0.0, "bill": None,
        }
        before, balance = self._totals_of(which), self._nem_credit_balance_kwh
        change, corrections = dict(state["change"]), state["corrections"]
        for total, kwh in plan.totals.items():
            change[total] = change.get(total, 0.0) + kwh - before[total]
        for item in plan.ended:
            corrections = _with_correction(corrections, item)
        _LOGGER.info(
            "Synced the billing cycle from %s with TNB%s: import %.3f kWh, was %.3f kWh",
            start, " and its bill" if plan.bill else "",
            plan.totals["import_total"], before["import_total"],
        )
        self._corrections = plan.others
        if which == "current":
            self._monthly_data |= plan.totals
            self._use_hours(plan.ledger)
        else:
            self._closed = self._closed_for(synced=True)
            self._rebill_closed(self._closed_usage(plan.totals), plan.bill)
            self._hours = plan.ledger
        if not unknown:
            self._synced[start] = {
                **state,
                "at": dt_util.now().isoformat(),
                "change": change,
                "corrections": corrections,
                "nem_change": round(
                    state["nem_change"] + self._nem_credit_balance_kwh - balance, 4
                ),
                "bill": (
                    {"balance": plan.bill.balance, "typed": plan.typed} if plan.bill else None
                ),
            }
        self._note_tnb_days(plan.cycle)

    def _note_tnb_days(self, cycle: Cycle) -> None:
        """Remember how much of each day of a cycle is from TNB, if anything is."""
        first, last = cycle.start.isoformat(), cycle.end.isoformat()
        self._tnb_days = {
            day: kwh for day, kwh in self._tnb_days.items() if not first <= day <= last
        }
        hours, days = self._cycle_hours(cycle), {}
        for hour, kwh in self._hours.tnb.items():
            if hour in hours:
                day = _local(hour).date().isoformat()
                days[day] = days.get(day, 0.0) + kwh
        self._tnb_days |= {day: round(kwh, 3) for day, kwh in sorted(days.items())}

    def _use_hours(self, ledger: Ledger) -> None:
        """Replace the ledger, and change today's totals by what that does to today."""
        today = date.fromisoformat(self._daily_data["date"])
        hours = self._hours_between(today, today)
        old, new = self._import_of(self._hours, hours), self._import_of(ledger, hours)
        for total, kwh in new.items():
            self._daily_data[total] = self._daily_data.get(total, 0.0) + kwh - old[total]
        self._hours = ledger

    def _plan_undo(self, which: Literal["current", "last"]) -> Dict[str, float]:
        """Return the totals after an Undo. Raise the reason when it is not possible."""
        cycle = self._cycle_to_change(which)
        state = self._synced.get(cycle.start.isoformat())
        if state is None:
            known = not self._was_synced(which, cycle)
            raise refusal("undo_nothing" if known else "undo_not_known")
        if cycle.start.isoformat() in self._to_correct:
            raise refusal("undo_correcting")
        change, held = state["change"], state["held"]
        if not change:
            raise refusal("undo_import_was_set")
        now = self._totals_of(which)
        # Rounded, or a 0 could be just below it.
        totals = {
            total: round(now[total] - change.get(total, 0.0) + held.get(total, 0.0), 6)
            for total in {**change, **held}
        }
        if any(kwh < 0 for kwh in totals.values()):
            raise refusal("undo_below_zero")
        return totals

    def _was_synced(self, which: Literal["current", "last"], cycle: Cycle) -> bool:
        """Whether a cycle has figures from TNB.

        Without a state then, its file was damaged, or a wrong clock went back into it.
        """
        return self._has_synced(cycle) or (which == "last" and self._is_final())

    def _why_no_undo(
        self, which: Literal["current", "last"]
    ) -> Optional[ServiceValidationError]:
        """Return why an Undo is not possible, or None."""
        try:
            self._plan_undo(which)
        except ServiceValidationError as refused:
            return refused
        return None

    async def async_undo_sync(self, cycle: Literal["current", "last"]) -> None:
        """Go back to the meter's hours and totals, with all that was counted since."""
        if self._stopped:
            raise refusal("sync_stopped")
        self.bring_up_to_date()
        totals = {total: kwh or 0.0 for total, kwh in self._plan_undo(cycle).items()}
        undone = self._cycle_to_change(cycle)
        start, hours = undone.start.isoformat(), self._cycle_hours(undone)
        state, before = self._synced[start], self._shown_now()
        ledger = replace(self._hours, tnb={
            hour: kwh for hour, kwh in self._hours.tnb.items() if hour not in hours
        })
        with self._all_or_nothing():
            for item in state["corrections"]:
                self._corrections = _with_correction(self._corrections, item)
            del self._synced[start]
            if cycle == "current":
                self._monthly_data |= totals
                self._use_hours(ledger)
            else:
                # This also takes back what the sync did to the NEM balance.
                self._closed = self._closed_for(synced=False)
                self._rebill_closed(self._closed_usage(totals))
                self._restore_bill_of_510()
                self._hours = ledger
            self._note_tnb_days(undone)
            jump = self._note_jump(undone, before)
        _LOGGER.info(
            "The sync of the billing cycle from %s was undone: import %.3f kWh",
            start, self._totals_of(cycle)["import_total"],
        )
        await self._save_monthly_data()
        await self._show_jump(jump)

    # --- The past hours in Home Assistant's statistics ---

    @callback
    def correct_past_later(self, entry: ConfigEntry) -> None:
        """Correct the statistics in the background: after each time that they grow.

        Also after each update, or it would wait for a recorder that has stopped.
        """

        @callback
        def correct(_event: Any = None) -> None:
            if self._to_correct:
                entry.async_create_background_task(
                    self.hass, self.async_correct_past(), f"{DOMAIN} correct past hours"
                )

        @callback
        def started(_hass: HomeAssistant) -> None:
            self._correct_past = correct
            correct()

        entry.async_on_unload(async_at_started(self.hass, started))
        entry.async_on_unload(
            # Of the recorder. The name is written out, as Home Assistant can run without it.
            self.hass.bus.async_listen("recorder_5min_statistics_generated", correct)
        )

    def _shown_now(self) -> Dict[str, float]:
        """Return what the sensors that a sync changes show for the present totals."""
        month = self._monthly_data
        return {
            "import_energy": month["import_total"],
            "import_peak_energy": month["import_peak"],
            "import_offpeak_energy": month["import_offpeak"],
            "net_energy": month["import_total"] - month["export_total"],
            PAST_BILL: self._sync_figures(month)["cost"],
        }

    def _note_jump(self, cycle: Cycle, before: Dict[str, float]) -> Dict[str, Any]:
        """Remember that the statistics have to be corrected after a sync or an Undo.

        A sync of the closed cycle can change the running bill too, by the NEM balance.
        """
        start = cycle.start.isoformat()
        self._to_correct = [*(item for item in self._to_correct if item != start), start]
        self._past_failed = [item for item in self._past_failed if item != start]
        self._past_tries.pop(start, None)
        jump = {
            "cycle": start,
            "at": dt_util.now().isoformat(),
            "by": {
                key: round(now - before[key], 6) for key, now in self._shown_now().items()
            },
        }
        self._jumps = [*self._jumps, jump]
        return jump

    async def _show_jump(self, jump: Optional[Dict[str, Any]]) -> None:
        """Update the sensors after a sync or an Undo, and start to correct the past."""
        await self.async_refresh()
        if self._stopped:
            return
        now = dt_util.now()
        if jump in self._jumps and (
            now.timestamp() // PERIOD > _period_of(jump)
        ):
            # The sensors have jumped in the next 5 minutes.
            self._jumps = [
                {**item, "at": now.isoformat()} if item is jump else item for item in self._jumps
            ]
            await self._save_monthly_data()
        if self._correct_past and not self._stopped:
            self._correct_past()

    async def async_correct_past(self) -> None:
        """Make the hours of the synced cycles in the statistics equal to the ledger's.

        It does what is possible now, and is called again until all is done. A cycle
        that fails a few times stays as it is, so that Undo is possible again.
        """
        if self._stopped or self._past_lock.locked():
            return
        async with self._past_lock:
            for start in list(self._to_correct):
                try:
                    done = await self._correct_cycle(start)
                except Exception as ex:  # nothing here may stop anything else
                    _LOGGER.debug("Cannot correct the past hours: %r", ex)
                    done = False
                if self._stopped:
                    return
                if (
                    done is None or start not in self._to_correct
                    # Another sync came in between.
                    or (done and any(
                        jump["cycle"] == start and "out" not in jump for jump in self._jumps
                    ))
                ):
                    continue
                if not done:
                    self._past_tries[start] = self._past_tries.get(start, 0) + 1
                    recorded = any(
                        is_recorded(self.hass, entity)
                        for entity in self._past_sensors((*PAST_KEYS, PAST_BILL)).values()
                    )
                    if recorded and self._past_tries[start] < PAST_TRIES:
                        continue
                    _LOGGER.warning(
                        "The past hours of the billing cycle from %s could not all be "
                        "corrected in Home Assistant's statistics. Its totals and bill "
                        "are right", start,
                    )
                    self._past_failed = [*self._past_failed, start]
                    # Its daily energy may still be the meter's, and stays so.
                    self._tnb_days = {
                        day: kwh for day, kwh in self._tnb_days.items() if not any(
                            start == cycle.start.isoformat() <= day <= cycle.end.isoformat()
                            for cycle in self._kept_cycles().values()
                        )
                    }
                else:
                    self._jumps = [
                        {**jump, "by": {PAST_BILL: jump["by"].get(PAST_BILL, 0.0)}}
                        if jump["cycle"] == start else jump
                        for jump in self._jumps
                        if jump["cycle"] != start or abs(jump["by"].get(PAST_BILL, 0.0)) >= SAME
                    ]
                    self._forget_past_before(start)
                self._past_tries.pop(start, None)
                self._to_correct = [item for item in self._to_correct if item != start]
                await self._save_monthly_data()
                if self._stopped:
                    return

    def _past_sensors(self, keys: Iterable[str]) -> Dict[str, str]:
        """Return the entity IDs of these sensors, without the disabled ones."""
        registry = er.async_get(self.hass)
        found = {
            key: registry.async_get_entity_id("sensor", DOMAIN, f"{self._entry_id}_{key}")
            for key in keys
        }
        return {
            key: entity for key, entity in found.items()
            if entity and not registry.async_get(entity).disabled_by
        }

    def _which(self, start: str) -> Optional[Literal["current", "last"]]:
        """Return which cycle starts then."""
        for which, cycle in self._kept_cycles().items():
            if cycle.start.isoformat() == start:
                return which
        return None

    async def _correct_cycle(self, start: str) -> Optional[bool]:
        """Correct one cycle. Return whether that worked, or None when it is too early."""
        now, which = dt_util.now(), self._which(start)
        if which is None or now.date() > self._cycle.end:
            return None  # the next update closes the cycle
        keys = PAST_KEYS if (
            self._tou_enabled if which == "current" else self._tou_of(which)
        ) else ("import_energy", "net_energy")
        sensors = self._past_sensors((*keys, PAST_BILL))
        recorded = {
            key: entity for key, entity in sensors.items() if is_recorded(self.hass, entity)
        }
        if sensors and not recorded:
            return False

        # First the jump, as soon as the statistics have it.
        seconds = now.timestamp()
        energy = {key: entity for key, entity in recorded.items() if key != PAST_BILL}
        worked = await self._take_out_jumps(start, recorded, energy if which == "current" else {})
        if worked is None or self._stopped:
            return None

        # Then each hour, once the one of the jump is over and in the statistics.
        this_hour = int(seconds // 3600)
        cycle = self._kept_cycles().get(which)
        if cycle is None or cycle.start.isoformat() != start:
            return None  # it has closed since
        if which == "current":
            hours = (_period_of(jump) * PERIOD // 3600 for jump in self._jumps if (
                jump["cycle"] == start
            ))
            # One from a later hour is out already, and the clock was put back since.
            if this_hour in hours:
                return None
            stop = this_hour
        else:
            stop = self._cycle_hours(cycle).stop
        if (
            seconds < stop * 3600 + PERIOD
            or not self._last_successful_update
            or self._last_successful_update.timestamp() < stop * 3600
        ):
            return None
        if not self._hours_filled:
            # From here on, the statistics no longer say what the meter has measured.
            async with asyncio.timeout(PAST_TIMEOUT):
                await self.async_fill_hours()
            if self._stopped:
                return None
            if not self._hours_filled:
                return False
        await self._keep_past_before(which, range(self._cycle_hours(cycle).start, stop), energy)
        if self._stopped or self._which(start) != which or dt_util.now().date() > self._cycle.end:
            return None
        wanted, rest = self._past_wanted(which, stop)
        worked = await async_correct(
            self.hass,
            {entity: wanted[key] for key, entity in energy.items()},
            {entity: rest[key] for key, entity in energy.items()} if which == "current" else None,
        ) and worked
        return worked and len(recorded) == len(sensors)

    async def _take_out_jumps(
        self, start: str, recorded: Dict[str, str], energy: Dict[str, str]
    ) -> Optional[bool]:
        """Take the jumps of a cycle out of the statistics, and mark those that are out.

        Return whether that worked, or None when it is too early.
        """
        now = dt_util.now()
        period = int(now.timestamp() // PERIOD)
        waiting = [
            jump for jump in self._jumps if jump["cycle"] == start and "out" not in jump
        ]
        if not waiting:
            return True
        if any(_period_of(jump) >= period for jump in waiting):
            # Rows that are there already are from before the clock was put back. Home
            # Assistant makes none twice, so the jump comes in the first new one.
            there = await async_rows_from(
                self.hass, set(recorded.values()), period * PERIOD
            )
            if self._stopped:
                return None
            free, at = period, now
            while free in there:
                free += 1
                at = dt_util.as_local(dt_util.utc_from_timestamp(free * PERIOD))
            # A later one is in its own row, or the clock was ahead when it came.
            early = [
                jump for jump in waiting if _period_of(jump) == period
                or (_period_of(jump) > period and _period_of(jump) not in there)
            ]
            moved_on = [jump for jump in early if _period_of(jump) != free]
            if moved_on:
                self._jumps = [
                    {**jump, "at": at.isoformat()}
                    if any(jump is item for item in moved_on) else jump
                    for jump in self._jumps
                ]
                await self._save_monthly_data()
            if early or self._stopped:
                return None
        # Of the bill those of all cycles, as two of them can be in the same row. Also
        # those that are out: what the row should have is the rise less all its jumps.
        moved: Dict[str, List[Tuple[float, float]]] = {}
        for jump in self._jumps:
            mine = jump["cycle"] == start
            if "out" not in jump and not mine and _period_of(jump) >= period:
                continue  # not in the statistics yet
            for key, value in jump["by"].items():
                if abs(value) >= SAME and key in recorded and (
                    key == PAST_BILL or (mine and key in energy)
                ):
                    moved.setdefault(recorded[key], []).append((_moment_of(jump), value))
        begins = dt_util.start_of_local_day(date.fromisoformat(start)).timestamp()
        failed = await async_remove_jumps(
            self.hass, moved, dict.fromkeys(energy.values(), begins)
        ) if moved else set()
        if self._stopped:
            return None
        if failed is None:
            return False

        # A clock that is put back must not make us take it out once more. So this is
        # saved at once. After a stop before that, the next look finds the row right.
        jumps: List[Dict[str, Any]] = []
        worked = True
        for jump in self._jumps:
            if not any(jump is item for item in waiting):
                jumps.append(jump)
                continue
            left = {
                key: value for key, value in jump["by"].items()
                if (recorded.get(key), _moment_of(jump)) in failed
            }
            if len(left) < len(jump["by"]):
                out = {key: value for key, value in jump["by"].items() if key not in left}
                jumps.append({**jump, "by": out, "out": True})
            if left:
                worked = False
                jumps.append({**jump, "by": left})
        if jumps != self._jumps:
            self._jumps = jumps
            await self._save_monthly_data()
        return worked

    def _first_whole_hour(
        self, which: Literal["current", "last"], prefix: str = "import"
    ) -> int:
        """Return the first hour of which the ledger can have all that the meter measured.

        Up to the one in which it began, usage can be missing that the total has.
        """
        if not self._unassigned(which, prefix):
            return 0
        return int(self._hours_since.timestamp() // 3600) + 1

    def _only_tnbs(self, which: Literal["current", "last"], hours: Iterable[int]) -> List[int]:
        """Return the synced hours of which the meter's own kWh are not known."""
        whole = self._first_whole_hour(which)
        return [
            hour for hour in hours if hour in self._hours.tnb
            and (hour < whole or hour not in self._hours.meter)
        ]

    async def _keep_past_before(
        self, which: Literal["current", "last"], hours: range, sensors: Dict[str, str]
    ) -> None:
        """Keep what the statistics have in synced hours that the ledger has only from TNB.

        It cannot say it after an Undo. Raise when it cannot be read.
        """
        start = self._kept_cycles()[which].start.isoformat()
        kept = self._past_before.get(start, {})
        unknown = self._only_tnbs(which, hours)
        if not any(hour not in kept.get(key, {}) for hour in unknown for key in sensors):
            return
        found = await async_changes(
            self.hass, set(sensors.values()), range(unknown[0], unknown[-1] + 1)
        )
        if self._stopped:
            return
        kept = {
            key: {
                **{
                    hour: round(found[entity][hour], 6)
                    for hour in unknown if hour in found.get(entity, {})
                },
                **kept.get(key, {}),
            }
            for key, entity in sensors.items()
        } | {key: hours for key, hours in kept.items() if key not in sensors}
        kept = {key: hours for key, hours in kept.items() if hours}
        if kept and kept != self._past_before.get(start):
            self._past_before = {**self._past_before, start: kept}
            # Before the first change, or a stop in between would lose it.
            await self._save_monthly_data()

    def _forget_past_before(self, start: str) -> None:
        """Forget that again when no hour of the cycle needs it."""
        which = self._which(start)
        if which and not self._only_tnbs(which, self._cycle_hours(self._kept_cycles()[which])):
            self._past_before = {
                item: hours for item, hours in self._past_before.items() if item != start
            }

    def _past_wanted(
        self, which: Literal["current", "last"], stop: int
    ) -> Tuple[Dict[str, Dict[int, float]], Dict[str, Tuple[float, float]]]:
        """Return the kWh that each sensor should have in the hours before `stop`.

        Also, for the running cycle, its present total and what of it is from later.
        An hour that nobody counted, or not all of it, is left out.
        """
        cycle = self._kept_cycles()[which]
        before = self._past_before.get(cycle.start.isoformat(), {})
        whole, export_whole = (
            self._first_whole_hour(which, prefix) for prefix in ("import", "export")
        )
        hours: Dict[str, Dict[int, float]] = {key: {} for key in PAST_KEYS}
        for hour in self._cycle_hours(cycle):
            imported = self._hours.imported(hour)
            if imported is None or (hour < whole and hour not in self._hours.tnb):
                for key, old in before.items():
                    if hour in old:
                        hours[key][hour] = old[hour]
                continue
            _, (peak, offpeak) = self._share_of_hour(hour, imported)
            hours["import_energy"][hour] = imported
            hours["import_peak_energy"][hour] = peak
            hours["import_offpeak_energy"][hour] = offpeak
            exported = self._hours.export.get(hour, 0.0 if not export_whole else None)
            if exported is None or hour < export_whole:
                exported = None
                if all(hour in before.get(key, {}) for key in ("import_energy", "net_energy")):
                    exported = before["import_energy"][hour] - before["net_energy"][hour]
            if exported is not None:
                hours["net_energy"][hour] = imported - exported
        shown = self._shown_now()
        rest = {
            key: (
                self._round_energy(shown[key]),
                sum(kwh for hour, kwh in of_key.items() if hour >= stop),
            )
            for key, of_key in hours.items()
        }
        return {
            key: {hour: kwh for hour, kwh in of_key.items() if hour < stop}
            for key, of_key in hours.items()
        }, rest

    def _nem_after(self, costs: Dict[str, Any], carried_kwh: float) -> float:
        """Return the NEM balance after a bill, with the part that it may not use."""
        if not self._nem:
            return 0.0
        return round(costs["nem_balance_kwh"] + self._nem_credit_balance_kwh - carried_kwh, 4)

    def _usable_nem(self, day: date) -> float:
        """Return the NEM balance that the bill of a cycle that ends on this day can use.

        None without an export sensor or NEM, or when it has expired by then.
        """
        if not (self._export_entity and self._nem) or day.year > self._nem_year:
            return 0.0
        return self._nem_credit_balance_kwh

    def _expire_nem(self, day: date) -> None:
        """Drop the NEM balance when its year is over on this day.

        The year never goes back: a clock that is behind for a moment would
        otherwise end a balance that is still good.
        """
        if day.year <= self._nem_year:
            return
        if self._nem_credit_balance_kwh:
            _LOGGER.info(
                "The NEM balance of %.4f kWh expired at the end of %s",
                self._nem_credit_balance_kwh, self._nem_year,
            )
        self._nem_credit_balance_kwh = 0.0
        self._nem_year = day.year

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

    def _add_energy(
        self,
        totals: Dict[str, Any],
        energy: Dict[str, Tuple[float, float]],
        tou: Optional[bool] = None,
    ) -> None:
        """Add (peak, off-peak) kWh by meter to totals. `tou` is as set now unless given."""
        tou = self._tou_enabled if tou is None else tou
        for prefix, (peak, offpeak) in energy.items():
            amounts = {f"{prefix}_total": peak + offpeak}
            if prefix == "import" and tou:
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
        carried_kwh: float,
        nem: bool,
        rule_for: Optional[RuleFor] = None,
    ) -> Tuple[Dict[str, Any], float]:
        """Bill a whole cycle. Return its history entry and the NEM balance after it."""
        if tou:
            costs = self._calculate_tou_costs(
                usage["peak_kwh"], usage["offpeak_kwh"], usage["export_kwh"],
                cycle=cycle, as_of=cycle.end, rule_for=rule_for, carried_kwh=carried_kwh, nem=nem,
            )
        else:
            costs = self._calculate_non_tou_costs(
                usage["total_kwh"], usage["export_kwh"],
                cycle=cycle, as_of=cycle.end, rule_for=rule_for, carried_kwh=carried_kwh, nem=nem,
            )
        entry = {
            **usage,
            "total_cost": costs["total_cost"],
            "nem_excess_kwh": costs["nem_excess_kwh"],
            "actual_cost": actual_cost,
            "billing_start_day": cycle.active_day,
            "start": cycle.start.isoformat(),
            "end": cycle.end.isoformat(),
            **({} if nem else {"nem": False}),
        }
        return entry, costs["nem_balance_kwh"]

    def _bill_closed(
        self,
        cycle: Cycle,
        usage: Dict[str, float],
        tou: bool,
        actual_cost: Optional[float],
        before: Optional[Dict[str, Any]],
        rule_for: Optional[RuleFor] = None,
        stated_kwh: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], float]:
        """Bill a cycle. Return its entry, and the NEM balance with what it leaves.

        `before` is what its last bill did, from _nem_effect(), or None if this is
        its first. Then it starts from the same balance as that one, and only the
        difference counts: not if the user has set the balance since, or if its
        year is over. It also keeps the NEM setting of the first one. `stated_kwh` is
        the balance that TNB's own bill leaves, used instead of the calculated one.
        """
        first = before is None
        nem = self._nem if first else before.get("nem", True)
        before = before or {
            "nem_carried": self._usable_nem(cycle.end), "nem_added": 0.0, "nem_locked": False,
        }
        carried, now = before["nem_carried"], self._nem_credit_balance_kwh
        entry, balance = self._history_entry(
            cycle, usage, tou, actual_cost, carried, nem, rule_for
        )
        added = round(balance - carried, 4)
        if not self._export_entity or cycle.end.year > self._nem_year:
            # The balance stays. The second is a cycle that closes early, because the
            # clock is wrong: what it adds belongs to a year that has not begun.
            added = before["nem_added"]
        elif first or (not before["nem_locked"] and cycle.end.year == self._nem_year):
            left = round(max(0.0, now + added - before["nem_added"]), 4)
            if nem and stated_kwh is not None:
                left = stated_kwh
            # What it really changes, so that billing it again can take all of it back.
            added = round(before["nem_added"] + left - now, 4)
            now = left
        return {
            **entry,
            "nem_carried": carried,
            "nem_added": added,
            "nem_locked": before["nem_locked"],
        }, now

    def _nem_effect(self, bill: Dict[str, Any]) -> Dict[str, Any]:
        """Return what a bill did to the NEM balance, from its history entry.

        Before 5.2 no bill used the balance, so it only added its excess.
        """
        carried, added = bill.get("nem_carried"), bill.get("nem_added")
        if not (_is_number(carried) and carried >= 0 and _is_number(added)):
            carried = 0.0
            added = max(0.0, bill.get("export_kwh", 0.0) - bill.get("total_kwh", 0.0))
        return {
            "nem_carried": carried,
            "nem_added": added,
            "nem_locked": bill.get("nem_locked") is True,
            "nem": bill.get("nem") is not False,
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
        """Archive the current cycle and carry over the NEM balance that its bill leaves."""
        cycle, month = self._cycle, self._monthly_data
        if not self._hours_filled and self._was_corrected(cycle) and not any(
            item["cycle"] == cycle.start.isoformat() for item in self._corrections
        ):
            # From before the ledger, so its kWh are unknown. The next month bucket
            # does not say so any more, and the past hours are still to be filled.
            self._corrections = [*self._corrections, {
                "at": dt_util.now().isoformat(), "cycle": cycle.start.isoformat(),
                "kind": "unknown", "kwh": {},
            }]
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
        if old.get("import_from_bill") is True:
            # It closes again after a wrong clock, and is final: what was measured in
            # between is only in the hours, as late energy is.
            tou = self._is_split(old)
            effect = self._nem_effect(old)
            entry = {
                **old, "actual_cost": actual_cost, **{name: effect[name] for name in NEM_KEYS},
            }
        else:
            tou = self._is_split(usage)
            entry, self._nem_credit_balance_kwh = self._bill_closed(
                cycle, usage, tou, actual_cost, self._nem_effect(old) if old else None
            )
        self._closed = {
            **cycle.to_dict(),
            "key": key,
            **{name: entry[name] for name in INTERNAL_KEYS if name in entry},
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
            "Closed the billing cycle %s to %s: %.2f kWh, RM %.2f, NEM balance %.4f kWh",
            cycle.start, cycle.end, entry["total_kwh"], entry["total_cost"],
            self._nem_credit_balance_kwh,
        )

    def _amend_closed_cycle(self, energy: Dict[str, Tuple[float, float]]) -> None:
        """Add late energy to the cycle that has just closed, and bill it again.

        With the figures of TNB's bill it is final, and Undo gets the energy.
        """
        tou = self._tou_of("last")
        if self._is_final():
            state = self._synced.get(self._closed["start"])
            if state:
                self._add_energy(state["held"], energy, tou)
            return
        totals = self._totals_of("last")
        self._add_energy(totals, energy, tou)
        self._rebill_closed(self._closed_usage(totals))

    def _closed_for(self, synced: bool) -> Dict[str, Any]:
        """Return the closed cycle as it is billed with a sync, or without one.

        They differ only when 5.1 or older closed it. Then only a sync starts from
        what the month before left, and "nem_carried" is missing without one.
        """
        closed = self._closed
        old = closed.get("from_510")
        if not old or ("nem_carried" in closed) == synced:
            return closed
        shift = old["shift"] if synced else -old["shift"]
        closed = {**closed, "nem_added": round(closed["nem_added"] + shift, 4)}
        if synced:
            return {**closed, "nem_carried": old["carried"]}
        del closed["nem_carried"]
        return closed

    def _restore_bill_of_510(self) -> None:
        """Bring back the cost that 5.1 or older stored, unless the usage has changed since."""
        old, entry = self._closed.get("from_510"), self._closed_entry()
        if old and all(abs(entry[key] - old["entry"][key]) < 1e-5 for key in USAGE_KEYS):
            self._historical_months[self._closed["key"]] = {**entry, **old["entry"]}

    def _billed_again(
        self,
        usage: Dict[str, float],
        stated_kwh: Optional[float] = None,
        closed: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], float]:
        """Return the entry of the closed cycle and the NEM balance, with this usage."""
        closed = closed or self._closed
        return self._bill_closed(
            Cycle.from_dict(closed),
            usage,
            self._closed_tou(usage),
            self._closed_entry().get("actual_cost"),
            {**closed, "nem_carried": closed.get("nem_carried") or 0.0},
            self._closed_rule(),
            stated_kwh,
        )

    def _rebill_closed(
        self, usage: Dict[str, float], bill: Optional[TnbBill] = None
    ) -> None:
        """Bill the cycle that has just closed again, with this usage.

        `bill` is TNB's, if the usage is from there.
        """
        closed, tou = self._closed, self._closed_tou(usage)
        old = {
            name: item for name, item in self._closed_entry().items() if name not in BILL_KEYS
        }
        entry, self._nem_credit_balance_kwh = self._billed_again(
            usage, bill.balance if bill else None
        )
        if bill:
            entry["import_from_bill"] = True
            if bill.exported is not None:
                entry["export_from_bill"] = True
        if closed.get("from_510") and "nem_carried" not in closed:
            # So that a later sync still finds a bill of 5.1.
            del entry["nem_carried"]
            old.pop("nem_carried", None)
        self._store_history(closed["key"], {**old, **entry})
        effect = {name: entry[name] for name in INTERNAL_KEYS if name in entry}
        self._closed = {**closed, **effect, "tou": tou}
        _LOGGER.info(
            "Billed the closed cycle %s to %s again: now %.2f kWh, RM %.2f",
            closed["start"], closed["end"], entry["total_kwh"], entry["total_cost"],
        )

    def _closed_tou(self, usage: Dict[str, float]) -> bool:
        """Whether the closed cycle is billed on ToU, also if the user has changed it since."""
        return self._closed.get("tou", self._is_split(usage))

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
        for entry in self._historical_months.values():
            if isinstance(entry, dict):  # it can close again if the clock is wrong
                entry["nem_locked"] = True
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
        now = dt_util.now()
        with self._all_or_nothing():
            self._meters[meter], span = resolve(self._meters[meter], count)
            if span and span.end <= span.start and meter == "import" and self._hours.tnb:
                span = self._at_last_move(span, span.start)  # the clock was behind
            spans = [span] if span else []
            self._add_usage(now, {meter: self._share_out(meter, spans)})
            self._book_hours(now, {meter: spans})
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
        carried_kwh: float,
        nem: Optional[bool] = None,
    ) -> Tuple[Bill, Rates, float]:
        """Return the bill, the rates it used and the AFA rate on the bill date.

        The bill date is today unless given, and always within the cycle. Without
        NEM, as set now unless given, the bill has no export and no balance.
        """
        if not (self._nem if nem is None else nem):
            export_kwh, carried_kwh = 0.0, 0.0
        cycle = cycle or self._cycle
        rule_for = rule_for or self.rule_for
        end = min(max(as_of or dt_util.now().date(), cycle.start), cycle.end)
        rates = self._rates()
        bill = calculate_bill(
            import_kwh, export_kwh, cycle.start, end, rule_for, rates, peak_kwh, carried_kwh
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
        carried_kwh: float = 0.0,
        nem: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Calculate the ToU bill of a cycle's usage up to the bill date.

        carried_kwh is the NEM balance that the bill starts from.
        """
        import_total = self._round_usage(import_peak + import_offpeak)
        bill, rates, afa_rate = self._calculate_costs(
            import_total, export_total, import_peak, cycle, as_of, rule_for, carried_kwh, nem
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
            "nem_balance_kwh": bill.nem_balance_kwh,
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
        carried_kwh: float = 0.0,
        nem: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Calculate the general tariff bill of a cycle's usage up to the bill date.

        carried_kwh is the NEM balance that the bill starts from.
        """
        import_kwh = self._round_usage(import_kwh)
        bill, rates, _ = self._calculate_costs(
            import_kwh, export_kwh, None, cycle, as_of, rule_for, carried_kwh, nem
        )
        
        return {
            "total_cost": bill.total,
            "peak_cost": bill.peak,
            "off_peak_cost": bill.offpeak,
            "charge_afa": bill.afa,
            "nem_excess_kwh": bill.nem_excess_kwh,
            "nem_balance_kwh": bill.nem_balance_kwh,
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
        
        carried = self._usable_nem(cycle.end)
        
        def full_cycle_cost(import_kwh: float, peak: float, offpeak: float, export: float) -> float:
            if self._tou_enabled:
                costs = self._calculate_tou_costs(
                    peak, offpeak, export, as_of=cycle.end, carried_kwh=carried
                )
            else:
                costs = self._calculate_non_tou_costs(
                    import_kwh, export, as_of=cycle.end, carried_kwh=carried
                )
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
        carried = self._usable_nem(self._cycle.end)
        tou_result = self._calculate_tou_costs(
            sim_peak, sim_offpeak, export_kwh, carried_kwh=carried
        )
        non_tou_result = self._calculate_non_tou_costs(
            target_import_kwh, export_kwh, carried_kwh=carried
        )
        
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
            attrs["monthly_history"] = copy.deepcopy({
                key: {name: item for name, item in entry.items()
                      if name not in (*INTERNAL_KEYS, *BILL_KEYS)}
                if isinstance(entry, dict) else entry
                for key, entry in self.coordinator._historical_months.items()
            })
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
