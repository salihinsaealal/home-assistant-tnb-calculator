"""Usage by the hour, and its comparison with TNB's figures.

Pure functions with no Home Assistant imports. An hour is the number of whole
hours since 1970 (UTC). Where local days matter, the caller passes
`hours_of(day)`, the hours of a local day, or `local(hour)`, its local start.
"""
from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .readings import NOISE_KWH

if TYPE_CHECKING:
    from .tnb_source import TnbBill

TALLY_KWH = 1.0  # TNB and the meter tally within this, or within this share
TALLY_SHARE = 0.02
CLOSE_KWH = 3.0  # and are close within this, if it is at most this part of TNB's
CLOSE_PART = 1 / 3
CLOSE_SHARE = 0.05  # or within this share
BILL_KWH = 2.0  # a bill is of these hours if its import is within this, or this share
BILL_SHARE = 0.02
BILL_HOURS = 0.9  # the share of a cycle's hours that TNB must have to know that
BILL_DAYS = 20  # a bill is dated at most this long after the end of its cycle
SWAPPED_DAYS = 3  # full days needed to say that the channels look swapped
PERIOD = 300  # seconds of a row in Home Assistant's short statistics
MAX_HOURS = 24 * 80  # two cycles are shorter; a longer stored series is damaged
LAST_HOUR = 24 * 366 * 130  # about the year 2100; a later stored hour is damaged


@dataclass
class Ledger:
    """The kWh of each hour. An hour that is absent was not counted."""

    meter: dict[int, float] = field(default_factory=dict)  # import
    export: dict[int, float] = field(default_factory=dict)
    tnb: dict[int, float] = field(default_factory=dict)  # synced hours only

    def book(self, prefix: str, hours: dict[int, float]) -> None:
        """Add the meter's energy, "import" or "export", to its hours."""
        series = self._of_meter(prefix)
        for hour, kwh in hours.items():
            series[hour] = series.get(hour, 0.0) + kwh

    def touch(self, prefix: str, first: int, last: int) -> None:
        """Mark the hours first to last as counted, with 0 if nothing yet."""
        series = self._of_meter(prefix)
        for hour in range(first, last + 1):
            series.setdefault(hour, 0.0)

    def imported(self, hour: int) -> float | None:
        """Return the import of an hour: TNB's if synced, else the meter's."""
        return self.tnb.get(hour, self.meter.get(hour))

    def last_counted(self, prefix: str) -> int | None:
        """Return the last counted hour of a meter."""
        return max(self._of_meter(prefix), default=None)

    def trim(self, first: int, last: int) -> None:
        """Drop all hours before `first` and after `last`."""
        for series in (self.meter, self.export, self.tnb):
            for hour in [hour for hour in series if not first <= hour <= last]:
                del series[hour]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe form."""
        return {
            "meter": _pack(self.meter),
            "export": _pack(self.export),
            "tnb": _pack(self.tnb),
        }

    @classmethod
    def from_dict(cls, data: Any) -> Ledger:
        """Rebuild a stored ledger. Raise ValueError when it is damaged."""
        try:
            return cls(
                _unpack(data["meter"]),
                _unpack(data["export"]),
                _unpack(data["tnb"]),
            )
        except (KeyError, TypeError, OverflowError) as err:
            raise ValueError(f"damaged hour ledger: {err!r}") from err

    def _of_meter(self, prefix: str) -> dict[int, float]:
        return {"import": self.meter, "export": self.export}[prefix]


@dataclass(frozen=True)
class TnbData:
    """TNB's usage: real hours, and days of which it has only the total."""

    hours: dict[int, float]
    whole_days: dict[date, float]


def clean(rows: dict[int, float], local: Callable[[int], datetime]) -> TnbData:
    """Sort TNB's hourly rows into real hours and whole days.

    A day with only a row at 23:00 is a day of which TNB has the total. So is one
    with only a row at 00:00 before the first day with hours, from when the account
    had no hourly data. Later it is the first hour of a day that is still coming in.
    A 23:00 of exactly 0, or such a first hour, is one that TNB has not sent yet.
    """
    days: dict[date, list[int]] = {}
    for hour in rows:
        days.setdefault(local(hour).date(), []).append(hour)
    first_hourly = min(
        (
            day for day, found in days.items()
            if len(found) > 1 or local(found[0]).hour not in (0, 23)
        ),
        default=date.max,
    )

    hours: dict[int, float] = {}
    whole_days: dict[date, float] = {}
    for day, found in days.items():
        sent = [h for h in found if rows[h] != 0 or local(h).hour != 23]
        only = local(found[0]).hour if len(found) == 1 else None
        if only == 23 or (only == 0 and day < first_hourly):
            if sent:
                whole_days[day] = rows[sent[0]]
        elif only != 0 or rows[found[0]] != 0:
            hours.update({h: rows[h] for h in sent})
    return TnbData(hours, whole_days)


def spread(
    data: TnbData, tou: bool, hours_of: Callable[[date], Sequence[int]]
) -> dict[int, float]:
    """Return the hours to take from TNB.

    A whole day is spread evenly over its hours on the general tariff. On Time
    of Use it is left out, as its peak share is unknown.
    """
    result = dict(data.hours)
    if not tou:
        for day, kwh in data.whole_days.items():
            of_day = hours_of(day)
            result.update(dict.fromkeys(of_day, kwh / len(of_day)))
    return result


def finished(
    data: TnbData, now: int, hours_of: Callable[[date], Sequence[int]]
) -> TnbData:
    """Return only the hours and whole days that are over at the hour `now`."""
    return TnbData(
        {hour: kwh for hour, kwh in data.hours.items() if hour < now},
        {day: kwh for day, kwh in data.whole_days.items() if hours_of(day)[-1] < now},
    )


def take_over(
    data: TnbData,
    synced: dict[int, float],
    tou: bool,
    hours_of: Callable[[date], Sequence[int]],
    local: Callable[[int], datetime],
) -> dict[int, float]:
    """Return the synced hours after a sync with this data.

    A day that TNB has replaces all that was synced of it before: a day that was
    spread out must not leave a part beside real hours. Other days stay.
    """
    days = {local(hour).date() for hour in data.hours} | set(data.whole_days)
    replaced = {hour for day in days for hour in hours_of(day)}
    return {
        **{hour: kwh for hour, kwh in synced.items() if hour not in replaced},
        # As it is stored, or it would look changed after a restart.
        **{hour: round(kwh, 6) for hour, kwh in spread(data, tou, hours_of).items()},
    }


def tallies(tnb: float, meter: float) -> bool:
    """Whether the meter's kWh agree with TNB's."""
    allowed = max(TALLY_KWH, TALLY_SHARE * tnb)
    return abs(tnb - meter) <= allowed + NOISE_KWH


def is_close(tnb: float, meter: float) -> bool:
    """Whether the meter's kWh are near TNB's, though they may not tally."""
    allowed = max(min(CLOSE_KWH, CLOSE_PART * tnb), CLOSE_SHARE * tnb)
    return abs(tnb - meter) <= allowed + NOISE_KWH


def same_import(billed: float, kwh: float) -> bool:
    """Whether the import on a bill, in whole kWh, can be this import."""
    return abs(billed - kwh) <= max(BILL_KWH, BILL_SHARE * kwh) + NOISE_KWH


def same_bill(one: TnbBill, other: TnbBill) -> bool:
    """Whether these are figures of one bill, as far as both are known. It has whole kWh."""
    return all(
        first is None or second is None or abs(first - second) <= 1
        for first, second in (
            (one.imported, other.imported), (one.exported, other.exported)
        )
    )


def is_dated_for(dated: date, cycle_end: date) -> bool:
    """Whether a bill of this date can be the one of the cycle that ended then."""
    return 0 <= (dated - cycle_end).days <= BILL_DAYS


def bill_fits(
    bill: TnbBill, cycle_end: date, tnb_sum: float, share_of_hours: float
) -> str | None:
    """Return None when a bill is the one of a cycle, else why not, as a key of the texts.

    It is judged by TNB's hours of that cycle: their sum, and how many of all hours
    they are. A bill without a date is one that the user has typed for this cycle.
    """
    if bill.dated is not None and not is_dated_for(bill.dated, cycle_end):
        return "bill_other_month"
    if share_of_hours < BILL_HOURS:
        return "bill_hours_missing"
    if bill.imported is None or not same_import(bill.imported, tnb_sum):
        return "bill_differs"
    return None


def is_enough_balance(balance: float, imported: float, exported: float) -> bool:
    """Whether a NEM balance is at least what a bill alone leaves. A bill has whole kWh."""
    return balance - (exported - imported) >= -1


def is_balance_after(
    balance: float, imported: float, exported: float, carried: float
) -> bool:
    """Whether a NEM balance is the one after a bill, not the one before it.

    MyTNB can still have the balance of the bill before. `carried` is what we think
    the bill started from. The balance is taken for the new one when what it says
    about the start is nearer to that than the balance itself is.
    """
    if not is_enough_balance(balance, imported, exported):
        return False
    more = exported - imported
    start = balance - more
    if abs(more) <= 1 or balance == 0:
        return True  # both would be the same
    return abs(carried - start) < abs(carried - balance)


def looks_swapped(
    tnb: dict[int, float],
    meter: dict[int, float],
    export: dict[int, float],
    hours_of: Callable[[date], Sequence[int]],
) -> bool:
    """Whether TNB's import follows the meter's export, not its import.

    It compares the shape over time, so a meter that also misses a part of the
    house is recognised. Only days with every hour in all three count.
    """
    # The local day of an hour is its UTC day or a neighbour.
    near = {
        date(1970, 1, 1) + timedelta(days=hour // 24 + shift)
        for hour in tnb
        for shift in (-1, 0, 1)
    }
    full = [
        of_day
        for of_day in map(hours_of, sorted(near))
        if all(h in tnb and h in meter and h in export for h in of_day)
    ]
    if len(full) < SWAPPED_DAYS:
        return False
    hours = [hour for of_day in full for hour in of_day]
    theirs = [tnb[hour] for hour in hours]
    return (
        _correlation(theirs, [export[hour] for hour in hours]) >= 0.6
        and _correlation(theirs, [meter[hour] for hour in hours]) < 0.2
    )


def compare(
    data: TnbData,
    ledger: Ledger,
    days: list[date],
    now: int,
    hours_of: Callable[[date], Sequence[int]],
    unassigned: bool = False,
) -> dict[str, Any]:
    """Compare TNB with the meter on these days, up to the hour `now`.

    It is always the meter's own figure, also for synced hours. On a day that TNB
    has, both figures are of the hours that TNB has, where an hour that the meter
    did not count is 0. The list ends with the last day that has any figure.

    `unassigned` says that the cycle's total has energy without a known hour. A day
    that lacks hours can then have been counted, so it is "unknown", not compared.

    Of the compared days, the meter has no hour of those in "nothing", and lacks
    hours with usage of those in "partly". One such hour is enough not to tally.
    """
    rows: list[dict[str, Any]] = []
    nothing: list[str] = []
    partly: list[str] = []
    unknown: list[str] = []
    tnb_hours: dict[int, float] = {}
    tnb_total = meter_total = 0.0
    compared = gap = False
    for day in days:
        hours = [hour for hour in hours_of(day) if hour <= now]
        theirs = {hour: data.hours[hour] for hour in hours if hour in data.hours}
        whole = not theirs and day in data.whole_days
        tnb = data.whole_days[day] if whole else sum(theirs.values()) if theirs else None
        counted = [hour for hour in theirs or hours if hour in ledger.meter]
        meter = sum(ledger.meter[hour] for hour in counted)
        idle = not any(hour in ledger.meter for hour in hours)
        # Whether TNB has usage where the meter counted nothing. In a whole day
        # it can be in any hour.
        lacks = (
            tnb > 0 and len(counted) < len(hours) if whole
            else any(kwh > 0 and hour not in ledger.meter for hour, kwh in theirs.items())
        )
        if unassigned and (idle or lacks):
            unknown.append(day.isoformat())
        else:
            if idle:
                nothing.append(day.isoformat())
            elif lacks:
                partly.append(day.isoformat())
            if tnb is not None:
                compared = True
                tnb_hours |= theirs
                tnb_total += tnb
                meter_total += meter
                gap = gap or lacks
        rows.append({
            "day": day.isoformat(),
            "tnb": None if tnb is None else round(tnb, 3),
            "meter": round(meter, 3) if counted else None,
            "synced": any(hour in ledger.tnb for hour in hours),
            "whole": whole,
        })
    while rows and rows[-1]["tnb"] is None and rows[-1]["meter"] is None:
        rows.pop()
    shown = {row["day"] for row in rows}

    if not compared:
        verdict = "waiting"
    # First, because the totals of a reversed meter can tally by chance.
    elif looks_swapped(tnb_hours, ledger.meter, ledger.export, hours_of):
        verdict = "swapped"
    # A gap never tallies, however small it is beside the month.
    elif tallies(tnb_total, meter_total) and not gap:
        verdict = "tallies"
    elif is_close(tnb_total, meter_total):
        verdict = "close"
    else:
        verdict = "differs"
    return {
        "days": rows,
        "tnb": round(tnb_total, 3) if compared else None,
        "meter": round(meter_total, 3) if compared else None,
        "verdict": verdict,
        "nothing": [day for day in nothing if day in shown],
        "partly": partly,
        "unknown": [day for day in unknown if day in shown],
    }


def by_row(
    jumps: list[tuple[float, float]], starts: list[int]
) -> tuple[dict[int, float], list[float]]:
    """Add up the jumps of a sensor, given as (time, amount), by the row they are in.

    `starts` are the rows of the statistics, in order. A jump whose own 5 minutes have
    no row is in the next one, so several can share a row. Also return the times of
    those that are in no row yet.
    """
    rows: dict[int, float] = {}
    missing = []
    for moment, amount in jumps:
        start = next((start for start in starts if start + PERIOD > moment), None)
        if start is None:
            missing.append(moment)
        else:
            rows[start] = rows.get(start, 0.0) + amount
    return rows, missing


def _correlation(first: list[float], second: list[float]) -> float:
    """Return Pearson's correlation, or 0 when a series does not vary."""
    if any(max(series) - min(series) <= NOISE_KWH for series in (first, second)):
        return 0.0
    return statistics.correlation(first, second)


# --- Storage ----------------------------------------------------------------


def _pack(series: dict[int, float]) -> dict[str, Any]:
    """Store a series as its first hour and one value per hour from there."""
    if not series:
        return {"from": 0, "kwh": []}
    first = min(series)
    return {
        "from": first,
        "kwh": [
            round(series[hour], 6) if hour in series else None
            for hour in range(first, max(series) + 1)
        ],
    }


def _unpack(data: Any) -> dict[int, float]:
    first, values = data["from"], data["kwh"]
    if type(first) is not int or not isinstance(values, list):
        raise ValueError("damaged hour ledger: not a series of hours")
    if not 0 <= first <= LAST_HOUR:
        raise ValueError(f"damaged hour ledger: it starts at hour {first}")
    if len(values) > MAX_HOURS:
        raise ValueError(f"damaged hour ledger: {len(values)} hours")
    series: dict[int, float] = {}
    for hour, value in enumerate(values, first):
        if value is None:
            continue
        # A NaN fails the comparison too.
        if type(value) not in (int, float) or not 0 <= value < float("inf"):
            raise ValueError(f"damaged hour ledger: {value!r} kWh")
        series[hour] = float(value)
    return series
