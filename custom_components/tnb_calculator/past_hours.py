"""Corrects the past hours of our own sensors in Home Assistant's statistics.

Home Assistant keeps a running sum of each sensor, and an hour is the difference of
two sums. So an hour is corrected by moving all sums from there on. Everything here
compares first, so it can be done again at any time.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .check import PERIOD, by_row
from .readings import to_kwh

_LOGGER = logging.getLogger(__name__)

SAME = 0.0005  # less than this is rounding: the sensors have 3 decimals
SAME_REST = 0.002  # of the running hour, which is worked out from rounded states
TIMEOUT = 300  # seconds to wait for the recorder; what is not done then is given up
BUSY_TRIES = 10  # for one change, while another program locks the database
UNITS = {"energy": "kWh"}
DAY = 24 * 3600

Change = tuple[str, float, float]  # entity, from when, and by how much the sums move


def is_recorded(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether the recorder is there and keeps this entity."""
    if "recorder" not in hass.config.components:
        return False
    # Here, because Home Assistant can run without it.
    from homeassistant.components.recorder import is_entity_recorded

    return is_entity_recorded(hass, entity_id)


async def async_changes(
    hass: HomeAssistant, entities: set[str], hours: range
) -> dict[str, dict[int, float]]:
    """Return the change in each hour that the statistics have. Raise when they cannot be read."""
    await _in_the_queue(hass)
    rows = await _read(hass, entities, hours.start * 3600, hours.stop * 3600, "hour")
    return {
        entity: {int(row["start"] // 3600): row["change"] for row in _usable(found)}
        for entity, found in rows.items()
    }


async def async_rows_from(hass: HomeAssistant, entities: set[str], start: float) -> set[int]:
    """Return the 5 minutes from then on, by their number, that have a row already.

    Raise when they cannot be read.
    """
    rows = await _read(hass, entities, start, None, "5minute")
    return {int(row["start"] // PERIOD) for found in rows.values() for row in found}


async def async_remove_jumps(
    hass: HomeAssistant,
    jumps: dict[str, list[tuple[float, float]]],
    since: dict[str, float] | None = None,
) -> set[tuple[str, float]] | None:
    """Take the jumps of our own sensors, as (time, amount), out of the statistics.

    Give all jumps of the same minutes together: what the state rose by in a row,
    less its jumps, is what counts. `since` is when a sensor began again from 0; a
    row that starts before cannot be compared with one from after it.

    Return the entity and time of those that could not be taken out, or not yet. The
    others are out. Return None when that is not known, as the recorder failed.
    """
    failed: set[tuple[str, float]] = set()
    first = min(moment for of_entity in jumps.values() for moment, _ in of_entity)
    first = first // PERIOD * PERIOD

    async def differences() -> list[Change]:
        failed.clear()
        rows = await _read(hass, set(jumps), first, None, "5minute")
        before, unusable = await _rows_before(hass, set(jumps), first)
        found = []
        for entity, of_entity in jumps.items():
            series = _usable(rows.get(entity, []))
            in_rows, missing = by_row(of_entity, [int(row["start"]) for row in series])
            failed.update((entity, moment) for moment in missing)
            last = before.get(entity)
            for row in series:
                jump = in_rows.get(int(row["start"]))
                if jump is not None and last is None:
                    # The first row ever counts nothing, but only if it is that.
                    if entity in unusable:
                        failed.update((entity, moment) for moment, _ in of_entity)
                elif jump is not None and last["start"] >= (since or {}).get(entity, 0):
                    more = row["state"] - last["state"] - jump - (row["sum"] - last["sum"])
                    if abs(more) > SAME:
                        found.append((entity, row["start"], more))
                last = row
        return found

    return failed if await _async_make_equal(hass, differences) else None


async def async_correct(
    hass: HomeAssistant,
    wanted: dict[str, dict[int, float]],
    rest: dict[str, tuple[float, float]] | None = None,
) -> bool:
    """Make the statistics of each entity equal to these kWh by the hour.

    An hour that is not in `wanted`, or that has no row, is left alone. `rest` is for
    a sensor that still counts: its present total, and what of it is from after the
    last wanted hour. The sensor shows the last minutes of an hour only in the next
    one, where they would count twice otherwise.

    Return False when it could not, or not yet.
    """
    wanted = {entity: hours for entity, hours in wanted.items() if hours}
    if not wanted:
        return True
    first = min(min(hours) for hours in wanted.values())
    stop = max(max(hours) for hours in wanted.values()) + 1
    complete = False

    async def differences() -> list[Change]:
        nonlocal complete
        now = dt_util.utcnow().timestamp()
        hourly = await _read(hass, set(wanted), first * 3600, stop * 3600, "hour")
        short = await _read(hass, set(rest), stop * 3600, now, "5minute") if rest else {}
        found, complete = [], any(hourly.values()) or any(short.values())
        for entity, hours in wanted.items():
            rows, latest = _usable(hourly.get(entity, [])), _usable(short.get(entity, []))
            has_rest = bool(rest) and entity in rest
            if has_rest and (not latest or latest[-1]["start"] + PERIOD > now):
                # Not there yet. Or it is from before the clock was put back.
                complete = False
                continue
            if not rows:  # a sensor that was not there yet
                continue
            for row in rows:
                hour = int(row["start"] // 3600)
                more = hours.get(hour, row["change"]) - row["change"]
                if abs(more) > SAME:
                    found.append((entity, hour * 3600, more))
            if has_rest:
                _show_again_if_missed(hass, entity, latest[-1])
                total, kwh = rest[entity]
                to_come = total - latest[-1]["state"]
                more = kwh - to_come - (latest[-1]["sum"] - rows[-1]["sum"])
                if abs(more) > SAME_REST:
                    found.append((entity, stop * 3600, more))
        return found

    return await _async_make_equal(hass, differences) and complete


def _show_again_if_missed(hass: HomeAssistant, entity: str, latest: dict[str, Any]) -> None:
    """Write a state again that the last row lacks, though the sensor already showed it then.

    The clock was put back. Home Assistant would see that state only when it changes
    again, for the off-peak sensor maybe at 22:00. Now it is on its way like any other.
    """
    state = hass.states.get(entity)
    shown = to_kwh(state.state, state.attributes.get("unit_of_measurement")) if state else None
    if (
        shown is not None
        and abs(shown - latest["state"]) > SAME
        and state.last_changed.timestamp() < latest["start"] + PERIOD
    ):
        hass.states.async_set(entity, state.state, state.attributes, force_update=True)


async def _async_make_equal(
    hass: HomeAssistant, differences: Callable[[], Awaitable[list[Change]]]
) -> bool:
    """Move the sums by what differs, and look whether it worked. Never raises."""
    try:
        # What an earlier time has begun must be done before the look.
        await _in_the_queue(hass)
        found = await differences()
        if not found:
            return True
        await _in_the_queue(hass, found)
        return not await differences()
    except Exception as ex:  # the recorder must not stop anything here
        _LOGGER.debug("Cannot correct the statistics: %s", str(ex) or type(ex).__name__)
    return False


async def _in_the_queue(hass: HomeAssistant, changes: list[Change] | None = None) -> None:
    """Make the changes in the recorder's queue, after all that waits there, and wait for them.

    Not with async_adjust_statistics(): Home Assistant puts a change that fails, as the
    database is busy, at the end of the queue again, and nobody knows when it is done.
    When this gives up or is cancelled, no change of it happens later. And Home
    Assistant's own way to wait misses a task that is running.
    """
    from homeassistant.components.recorder import get_instance, statistics
    from homeassistant.components.recorder.tasks import RecorderTask

    recorder = get_instance(hass)
    if not recorder.is_alive():
        raise RuntimeError("the recorder has stopped")
    done, given_up = asyncio.Event(), threading.Event()

    class Changes(RecorderTask):
        def run(self, instance: Any) -> None:
            try:
                for entity, start, more in changes or []:
                    for _ in range(BUSY_TRIES):
                        if given_up.is_set():
                            return
                        # As read, in kWh. Home Assistant does not convert money,
                        # whatever is said here.
                        if statistics.adjust_statistics(
                            instance, entity, dt_util.utc_from_timestamp(start), more, "kWh"
                        ):
                            break
                    else:
                        return
            finally:
                instance.hass.loop.call_soon_threadsafe(done.set)

    recorder.queue_task(Changes())
    try:
        async with asyncio.timeout(TIMEOUT):
            await done.wait()
    finally:
        given_up.set()


async def _rows_before(
    hass: HomeAssistant, entities: set[str], start: float
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Return the last row of each entity before this time.

    Home Assistant keeps the short rows for some days, and the hourly ones for good.
    Also return the entities that have older rows, but none with a sum.
    """
    found: dict[str, dict[str, Any]] = {}
    unusable: set[str] = set()
    hour = start // 3600 * 3600
    for period, first, end in (
        ("5minute", start - DAY, start), ("5minute", 0, start),
        ("hour", hour - 40 * DAY, hour), ("hour", 0, hour),
    ):
        left = entities - set(found)
        if not left:
            break
        for entity, rows in (await _read(hass, left, first, end, period)).items():
            if usable := _usable(rows):
                found[entity] = usable[-1]
            elif rows:
                unusable.add(entity)
    return found, unusable - set(found)


def _usable(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row["sum"] is not None and row["state"] is not None]


async def _read(
    hass: HomeAssistant, entities: set[str], start: float, end: float | None, period: str
) -> dict[str, list[dict[str, Any]]]:
    """Return the rows of these entities, in the order of time. Up to now without an end."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    async with asyncio.timeout(TIMEOUT):
        return await get_instance(hass).async_add_executor_job(
            statistics_during_period, hass, dt_util.utc_from_timestamp(start),
            None if end is None else dt_util.utc_from_timestamp(end),
            entities, period, UNITS, {"change", "state", "sum"},
        )
