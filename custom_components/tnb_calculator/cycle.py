"""Billing cycles by date.

Pure functions with no Home Assistant imports. A cycle starts on the billing
start day, or on the last day of a month that is too short to have it.
"""
from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from typing import Any

ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Cycle:
    """One billing cycle; both dates are inclusive."""

    start: date
    end: date
    active_day: int  # billing start day this cycle runs on
    configured_day: int  # billing start day the next cycle runs on

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe form."""
        return {
            **asdict(self),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> Cycle:
        """Rebuild a stored cycle. Raise ValueError when it is damaged."""
        try:
            cycle = cls(
                start=date.fromisoformat(data["start"]),
                end=date.fromisoformat(data["end"]),
                active_day=_billing_day(data["active_day"]),
                configured_day=_billing_day(data["configured_day"]),
            )
            longest = _day_before_next(cycle.start, cycle.active_day)
        except (KeyError, TypeError, OverflowError) as err:
            raise ValueError(f"damaged cycle: {err!r}") from err
        if not cycle.start <= cycle.end <= longest:
            raise ValueError(f"damaged cycle: {cycle.start} to {cycle.end}")
        return cycle


def new_cycle(today: date, day: int) -> Cycle:
    """Return the cycle that contains today."""
    start = _occurrence(today.year, today.month, day)
    if start > today:
        last_month = today.replace(day=1) - ONE_DAY
        start = _occurrence(last_month.year, last_month.month, day)
    return Cycle(start, _day_before_next(start, day), day, day)


def next_cycle(cycle: Cycle) -> Cycle:
    """Return the cycle after this one, on the configured billing day.

    After a change of the billing day it can be shorter than a month.
    """
    start = cycle.end + ONE_DAY
    day = cycle.configured_day
    return Cycle(start, _day_before_next(start, day), day, day)


def with_day(cycle: Cycle, day: int, today: date) -> Cycle:
    """Return the cycle after the user changes the billing start day.

    It ends when the new day next comes, but never later than it would have.
    """
    end = min(
        _day_before_next(cycle.start, cycle.active_day),
        _day_before_next(max(today, cycle.start), day),
    )
    return replace(cycle, end=end, configured_day=day)


def from_450(month: Mapping[str, Any]) -> Cycle:
    """Build the cycle from the month data stored by 4.5.0."""
    try:
        day = _billing_day(month["billing_start_day"])
        start = _occurrence(month["billing_year"], month["billing_month"], day)
        return Cycle(start, _day_before_next(start, day), day, day)
    except (KeyError, TypeError, IndexError, OverflowError) as err:
        raise ValueError(f"damaged billing period: {err!r}") from err


def configured_day(value: Any) -> int:
    """Return the billing start day from the configuration, or 1 if unusable.

    The Configure form of 4.5.0 stored a float.
    """
    try:
        day = int(value)
    except (TypeError, ValueError, OverflowError):
        return 1
    return day if 1 <= day <= 31 else 1


def _occurrence(year: int, month: int, day: int) -> date:
    """Return the billing start day in a month."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _day_before_next(after: date, day: int) -> date:
    """Return the day before the first billing start day later than `after`."""
    following = _occurrence(after.year, after.month, day)
    if following <= after:
        next_month = after.replace(day=28) + timedelta(days=4)
        following = _occurrence(next_month.year, next_month.month, day)
    return following - ONE_DAY


def _billing_day(value: Any) -> int:
    # 4.5.0 stored the number from the Configure form, which is a float.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"not a billing day: {value!r}")
    if not 1 <= value <= 31 or value != int(value):
        raise ValueError(f"not a billing day: {value!r}")
    return int(value)
