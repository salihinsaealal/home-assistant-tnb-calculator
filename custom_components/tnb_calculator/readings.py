"""Turns the readings of a cumulative kWh meter into energy to bill.

Pure functions with no Home Assistant imports. `step()` takes each reading of
one meter and returns the new state plus the energy to add. Glitches add
nothing, and no reading can stop later usage from being counted.

All datetimes are timezone-aware local time.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Any

NOISE_KWH = 1e-6  # smaller differences are floating-point noise

# A rise is believed up to ALLOWANCE_KWH + ALLOWANCE_KW x hours since the meter
# last moved, and never above MAX_AUTOMATIC_KWH.
ALLOWANCE_KWH = 10.0
ALLOWANCE_KW = 15.0
MAX_AUTOMATIC_KWH = 1000.0

CHECKS_TO_CONFIRM = 3
LATE_RECOVERY = timedelta(hours=24)
# A device can restore a slightly older total after a reboot. It may land this
# far below the old level, and this share of the way back.
SHORTFALL_KWH = 1.0
SHORTFALL_SHARE = 0.1

PEAK_START = time(14)
PEAK_END = time(22)


@dataclass(frozen=True)
class Span:
    """Energy used between two moments."""

    kwh: float
    start: datetime
    end: datetime


@dataclass(frozen=True)
class Pending:
    """An impossible jump, set aside until the user answers or it returns."""

    kwh: float
    from_value: float  # reading before the first jump
    to_value: float  # reading after the latest jump
    start: datetime  # when the meter last moved before the first jump
    end: datetime  # time of the latest jump
    checks: int
    counted: float  # normal usage counted since the jump
    gap_hours: float = 0.0  # how long the meter stood still before the first jump

    @property
    def confirmed(self) -> bool:
        """Whether the jump has held long enough to ask the user."""
        return self.checks >= CHECKS_TO_CONFIRM


@dataclass(frozen=True)
class Low:
    """A drop below the baseline that may still be a glitch."""

    value: float  # lowest reading so far
    at: datetime  # time of the first low reading
    checks: int
    # The latest low reading, if it could be the meter back from a pending jump.
    maybe_back: float | None = None


@dataclass(frozen=True)
class Reset:
    """An accepted reset, which may still prove to be a long glitch."""

    old_last: float
    old_moved_at: datetime
    at: datetime  # when the reset was accepted
    level: float  # baseline the meter restarted from
    counted: float  # energy counted since the reset


@dataclass(frozen=True)
class MeterState:
    """What is remembered about one meter between readings."""

    entity_id: str
    last: float | None = None  # kWh baseline; None takes the next reading
    moved_at: datetime | None = None  # when the baseline last changed
    low: Low | None = None
    reset: Reset | None = None
    pending: Pending | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe form."""
        return _to_json(asdict(self))

    @classmethod
    def from_dict(cls, data: Any) -> MeterState:
        """Rebuild a stored state. Raise ValueError when it is damaged."""
        try:
            state = cls(
                entity_id=data["entity_id"],
                last=_optional(data["last"], _amount),
                moved_at=_optional(data["moved_at"], _moment),
                low=_optional(data["low"], _low),
                reset=_optional(data["reset"], _reset),
                pending=_optional(data["pending"], _pending),
            )
        except (KeyError, TypeError, AttributeError) as err:
            raise ValueError(f"damaged meter state: {err!r}") from err
        if not isinstance(state.entity_id, str):
            raise ValueError("damaged meter state: entity_id is not text")
        if state.last is None and (state.low or state.reset or state.pending):
            raise ValueError("damaged meter state: no baseline")
        return state


def to_kwh(raw: str | None, unit: str | None) -> float | None:
    """Convert a sensor's state to kWh, or None when it is not a reading."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if unit == "Wh":
        value /= 1000
    elif unit == "MWh":
        value *= 1000
    return value if math.isfinite(value) and value >= 0 else None


def step(
    state: MeterState, reading: float | None, now: datetime
) -> tuple[MeterState, list[Span]]:
    """Take one reading; return the new state and the energy to add."""
    if reading is None:
        return state, []
    if state.last is None:
        return replace(state, last=reading, moved_at=now), []
    if state.moved_at is None:  # migrated without a usable time
        state = replace(state, moved_at=now)
    if reading < state.last - NOISE_KWH:
        return _fall(state, reading, now)
    return _rise(replace(state, low=None), reading, now)


def resolve(state: MeterState, count: bool) -> tuple[MeterState, Span | None]:
    """Answer the pending jump: count it, or ignore it."""
    pending = state.pending
    if pending is None:
        return state, None
    state = replace(state, pending=None)
    if not count:
        return state, None
    if state.reset and not _reset_followed_jump(state.reset, pending):
        # The jump is part of the climb since the reset, so a late recovery
        # must not count it again.
        state = _add_to_reset(state, pending.kwh)
    return state, _span(pending.kwh, pending.start, pending.end)


def migrate(
    month: Mapping[str, Any], prefix: str, entity_id: str, unit: str | None
) -> MeterState:
    """Build a state from the month data stored by 4.5.0.

    4.5.0 stored raw values without converting them, and could be stuck on a
    baseline of 0, so neither kind of baseline is used.
    """
    fresh = MeterState(entity_id)
    if unit != "kWh":
        return fresh
    try:
        last = _amount(month.get(f"{prefix}_last"))
    except ValueError:
        return fresh
    if last == 0:
        return fresh
    try:
        moved_at = _moment(month.get(f"{prefix}_last_ts"))
    except ValueError:
        moved_at = None
    return replace(fresh, last=last, moved_at=moved_at)


def allocate(
    span: Span, is_holiday: Callable[[date], bool]
) -> dict[date, tuple[float, float]]:
    """Spread a span evenly over its time, as (peak, off-peak) kWh per day."""
    start = span.start
    end = span.end.astimezone(start.tzinfo)
    if end <= start:
        day = end.date()
        if _is_peak(end, is_holiday):
            return {day: (span.kwh, 0.0)}
        return {day: (0.0, span.kwh)}

    shares: dict[date, tuple[float, float]] = {}
    total = end - start
    while start < end:
        piece_end = min(_next_boundary(start), end)
        kwh = span.kwh * ((piece_end - start) / total)
        peak, offpeak = shares.get(start.date(), (0.0, 0.0))
        if _is_peak(start, is_holiday):
            peak += kwh
        else:
            offpeak += kwh
        shares[start.date()] = (peak, offpeak)
        start = piece_end
    return shares


def by_hour(span: Span) -> dict[int, float]:
    """Spread a span evenly over its time, as kWh per hour since 1970 (UTC)."""
    start = span.start.timestamp()
    end = span.end.timestamp()
    if end <= start:
        return {int(end // 3600): span.kwh}

    hours: dict[int, float] = {}
    at = start
    while at < end:
        hour = int(at // 3600)
        piece_end = min((hour + 1) * 3600, end)
        hours[hour] = span.kwh * ((piece_end - at) / (end - start))
        at = piece_end
    return hours


# --- Rises and falls --------------------------------------------------------


def _rise(
    state: MeterState, reading: float, now: datetime, already: float = 0.0
) -> tuple[MeterState, list[Span]]:
    """Handle a reading at or above the baseline.

    `already` is energy counted while the meter was away from this baseline.
    After undoing a jump or a reset, the reading can be slightly below it.
    """
    if _is_late_recovery(state, reading, now):
        already = state.reset.counted
        state = _undo_reset(state)

    pending = state.pending
    if pending and not pending.confirmed:
        pending = replace(pending, checks=pending.checks + 1)
        state = replace(state, pending=pending)

    rise = reading - state.last
    if rise < -NOISE_KWH:  # came back slightly below the old level
        return replace(state, last=reading, moved_at=now), []
    if rise < NOISE_KWH:
        return state, []

    impossible = rise - already > _allowance(state.moved_at, now) + NOISE_KWH
    if _is_return_by_a_rise(state, reading, now, impossible):
        return _return_from_jump(state, reading, now)
    if impossible:
        return _set_aside(state, reading, now), []

    kwh = max(0.0, rise - already)
    span = _span(kwh, state.moved_at, now)
    state = replace(_add_to_reset(state, kwh), last=reading, moved_at=now)
    if pending:
        state = replace(
            state, pending=replace(pending, counted=pending.counted + kwh)
        )
    return state, [span] if kwh > 0 else []


def _fall(
    state: MeterState, reading: float, now: datetime
) -> tuple[MeterState, list[Span]]:
    """Handle a reading below the baseline."""
    pending = state.pending
    low = state.low
    maybe_back = None
    # A small dip beside a jump can also land on the old level; a return undoes
    # most of the jump.
    if pending and (
        state.last - reading >= (pending.to_value - pending.from_value) / 2
    ):
        if _is_old_level(state, reading, now):
            return _return_from_jump(state, reading, now)
        # Usage hidden by an outage before the jump widens the range so much
        # that a stray reading could land in it, so ask for two in a row.
        if _is_old_level(state, reading, now, pending.gap_hours):
            if low and low.maybe_back is not None and reading >= low.maybe_back:
                return _return_from_jump(state, reading, now)
            maybe_back = reading

    if low is None:
        low = Low(reading, now, 1, maybe_back)
    else:
        low = Low(min(low.value, reading), low.at, low.checks + 1, maybe_back)
    if low.checks < CHECKS_TO_CONFIRM:
        return replace(state, low=low), []

    reset = Reset(state.last, state.moved_at, now, low.value, 0.0)
    state = replace(state, last=low.value, moved_at=low.at, low=None, reset=reset)
    return _rise(state, reading, now)


def _set_aside(state: MeterState, reading: float, now: datetime) -> MeterState:
    """Move an impossible rise to pending and continue from the new reading."""
    pending = state.pending
    rise = reading - state.last
    if pending:
        pending = replace(
            pending,
            kwh=pending.kwh + rise,
            to_value=reading,
            start=min(pending.start, now),
            end=now,
        )
    else:
        pending = Pending(
            kwh=rise,
            from_value=state.last,
            to_value=reading,
            start=min(state.moved_at, now),
            end=now,
            checks=1,
            counted=0.0,
            gap_hours=_hours(state.moved_at, now),
        )
    return replace(state, last=reading, moved_at=now, pending=pending)


# --- Undoing a jump or a reset ----------------------------------------------


def _is_old_level(
    state: MeterState, reading: float, now: datetime, gap_hours: float = 0.0
) -> bool:
    """Whether a reading is where the meter would be had it never jumped.

    `gap_hours` allows for usage hidden while the meter stood still before the
    jump.
    """
    pending = state.pending
    above = reading - pending.from_value
    # Usage since the jump is already in `counted`. Only the time since the meter
    # last moved, and that gap, can hide more.
    limit = pending.counted + _allowance(state.moved_at, now, gap_hours)
    return -NOISE_KWH <= above <= limit + NOISE_KWH


def _is_return_by_a_rise(
    state: MeterState, reading: float, now: datetime, impossible: bool
) -> bool:
    """Whether a meter that jumped and was then reset is back before the jump."""
    pending = state.pending
    if pending is None:
        return False
    old = pending.from_value
    if reading > old and not _is_old_level(state, reading, now):
        return False
    if impossible and state.last < old - NOISE_KWH <= reading:
        return True
    return (
        state.reset is not None
        and _reset_followed_jump(state.reset, pending)
        and _climbs_back_at_once(state, reading, now, old)
    )


def _return_from_jump(
    state: MeterState, reading: float, now: datetime
) -> tuple[MeterState, list[Span]]:
    """Drop the pending jump and continue from the baseline before it."""
    pending = state.pending
    reset = state.reset
    if reset and _reset_followed_jump(reset, pending):
        reset = None
    before = replace(
        state,
        last=pending.from_value,
        moved_at=min(pending.start, state.moved_at),
        low=None,
        reset=reset,
        pending=None,
    )
    return _rise(before, reading, now, pending.counted)


def _is_late_recovery(state: MeterState, reading: float, now: datetime) -> bool:
    """Whether this step takes a reset meter back to its old baseline."""
    reset = state.reset
    return (
        reset is not None
        and _climbs_back_at_once(state, reading, now, reset.old_last)
        and reading - reset.old_last
        <= _allowance(reset.old_moved_at, now) + NOISE_KWH
    )


def _climbs_back_at_once(
    state: MeterState, reading: float, now: datetime, old: float
) -> bool:
    """Whether one step takes a recently reset meter back to an old level."""
    reset = state.reset
    climb = old - reset.level
    lowest = old - min(SHORTFALL_KWH, SHORTFALL_SHARE * climb)
    return (
        now - reset.at <= LATE_RECOVERY
        # Otherwise the meter climbed back by normal usage, as one that resets
        # every day does.
        and reset.counted < climb / 2
        and state.last < lowest - NOISE_KWH <= reading
        # A small step past the old level is normal usage too.
        and reading - state.last >= climb / 2
    )


def _undo_reset(state: MeterState) -> MeterState:
    """Return to the baseline before the reset."""
    reset = state.reset
    pending = state.pending
    if pending and not _reset_followed_jump(reset, pending):
        pending = None  # the jump was part of the way back
    return replace(
        state,
        last=reset.old_last,
        moved_at=reset.old_moved_at,
        reset=None,
        pending=pending,
    )


def _reset_followed_jump(reset: Reset, pending: Pending) -> bool:
    """Whether the meter jumped first and was reset later."""
    return reset.old_moved_at > pending.start


def _add_to_reset(state: MeterState, kwh: float) -> MeterState:
    """Note energy counted since the reset, if there was one."""
    reset = state.reset
    if reset is None:
        return state
    return replace(state, reset=replace(reset, counted=reset.counted + kwh))


# --- Time -------------------------------------------------------------------


def _hours(since: datetime, now: datetime) -> float:
    """Return the time passed, or 0 when the clock was moved back."""
    return max(0.0, (now - since) / timedelta(hours=1))


def _allowance(since: datetime, now: datetime, extra_hours: float = 0.0) -> float:
    """Return the largest rise believed after this much time."""
    hours = _hours(since, now) + extra_hours
    return min(ALLOWANCE_KWH + ALLOWANCE_KW * hours, MAX_AUTOMATIC_KWH)


def _span(kwh: float, start: datetime, end: datetime) -> Span:
    """Build a span that never runs backwards, even if the clock did."""
    return Span(kwh, min(start, end), end)


def _is_peak(moment: datetime, is_holiday: Callable[[date], bool]) -> bool:
    return (
        PEAK_START <= moment.time() < PEAK_END
        and moment.weekday() < 5
        and not is_holiday(moment.date())
    )


def _next_boundary(moment: datetime) -> datetime:
    """Return the next moment the day or the peak period can change."""
    for boundary in (PEAK_START, PEAK_END):
        if moment.time() < boundary:
            return datetime.combine(moment.date(), boundary, moment.tzinfo)
    return datetime.combine(
        moment.date() + timedelta(days=1), time(), moment.tzinfo
    )


# --- Storage ----------------------------------------------------------------


def _to_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _to_json(item) for key, item in value.items()}
    return value.isoformat() if isinstance(value, datetime) else value


def _optional(value: Any, parse: Callable[[Any], Any]) -> Any:
    return None if value is None else parse(value)


def _amount(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"not a number: {value!r}")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"not a usable amount: {value!r}")
    return float(value)


def _moment(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"not a time: {value!r}")
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError(f"time without a zone: {value!r}")
    return moment


def _checks(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"not a number of checks: {value!r}")
    return value


def _low(data: Any) -> Low:
    return Low(
        value=_amount(data["value"]),
        at=_moment(data["at"]),
        checks=_checks(data["checks"]),
        maybe_back=_optional(data["maybe_back"], _amount),
    )


def _reset(data: Any) -> Reset:
    return Reset(
        old_last=_amount(data["old_last"]),
        old_moved_at=_moment(data["old_moved_at"]),
        at=_moment(data["at"]),
        level=_amount(data["level"]),
        counted=_amount(data["counted"]),
    )


def _pending(data: Any) -> Pending:
    return Pending(
        kwh=_amount(data["kwh"]),
        from_value=_amount(data["from_value"]),
        to_value=_amount(data["to_value"]),
        start=_moment(data["start"]),
        end=_moment(data["end"]),
        checks=_checks(data["checks"]),
        counted=_amount(data["counted"]),
        gap_hours=_amount(data["gap_hours"]),
    )
