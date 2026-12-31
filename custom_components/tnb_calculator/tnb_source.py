"""TNB's own figures, as the MyTNB integration has put them in Home Assistant.

MyTNB is optional, and nothing is asked from TNB here. It is late by about two days
and writes its last 30 days again at each poll, so an hour can still change.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .readings import to_kwh

MYTNB = "mytnb"  # its domain, and the source of its statistics
USAGE = f"{MYTNB}:usage_"
NOT_USED = (f"{USAGE}peak_", f"{USAGE}offpeak_")  # days only; we work it out by the hour

# The ends of the unique IDs of its sensors. The entity IDs can be anything.
BILLED_IMPORT = "_billed_import"
BILLED_EXPORT = "_billed_export"
NEM_BALANCE = "_nem_balance"
AMOUNT_DUE = "_amount_due"


async def async_find(hass: HomeAssistant) -> list[str]:
    """Return the statistics with TNB's import by the hour, one for each meter."""
    if "recorder" not in hass.config.components:
        return []
    # Here, because Home Assistant can run without it.
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import get_metadata

    known = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_source=MYTNB)
    )
    return sorted(
        name for name in known if name.startswith(USAGE) and not name.startswith(NOT_USED)
    )


async def async_read(
    hass: HomeAssistant, statistic_id: str, start: datetime, end: datetime
) -> dict[int, float]:
    """Return the kWh by hour since 1970. An hour that TNB has not sent is absent."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, dt_util.as_utc(start), dt_util.as_utc(end),
        {statistic_id}, "hour", {"energy": "kWh"}, {"change"},
    )
    # Differences of a running sum: without rounding, a 0 may be just above it.
    hours = {
        int(row["start"] // 3600): round(row["change"], 6)
        for row in rows.get(statistic_id, [])
        if row["change"] is not None
    }
    return {hour: kwh for hour, kwh in hours.items() if kwh >= 0}


@dataclass(frozen=True)
class TnbBill:
    """The latest bill. What MyTNB does not know is None."""

    dated: date | None
    imported: float | None
    exported: float | None
    balance: float | None  # NEM credit


@callback
def read_bill(hass: HomeAssistant) -> TnbBill | None:
    """Return the latest bill. None without MyTNB, or when it has several accounts."""
    found: dict[str, State | None] = {}
    for item in er.async_get(hass).entities.values():
        if item.platform != MYTNB or item.domain != "sensor":
            continue
        for end in (BILLED_IMPORT, BILLED_EXPORT, NEM_BALANCE, AMOUNT_DUE):
            if str(item.unique_id).endswith(end):
                if end in found:
                    return None  # nothing says which account is this home's
                found[end] = hass.states.get(item.entity_id)
    if not found:
        return None

    def kwh(end: str) -> float | None:
        state = found.get(end)
        if state is None:
            return None
        return to_kwh(state.state, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT))

    due = found.get(AMOUNT_DUE)
    return TnbBill(
        dated=_as_date(due.attributes.get("bill_date")) if due else None,
        imported=kwh(BILLED_IMPORT),
        exported=kwh(BILLED_EXPORT),
        balance=kwh(NEM_BALANCE),
    )


def _as_date(value: Any) -> date | None:
    """Return the local date of a date, a date-time, or a text with one of them."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, datetime):
        return (dt_util.as_local(value) if value.tzinfo else value).date()
    return value if isinstance(value, date) else None
