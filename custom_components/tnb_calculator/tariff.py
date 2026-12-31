"""TNB domestic bill calculation, following TNB's own online calculator.

Pure functions with no Home Assistant imports.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

# (highest kWh of the tier, rate in RM/kWh). Above the last tier the rate is 0.
ICT_TIERS: tuple[tuple[float, float], ...] = (
    (200, -0.25),
    (250, -0.245),
    (300, -0.225),
    (350, -0.21),
    (400, -0.17),
    (450, -0.145),
    (500, -0.12),
    (550, -0.105),
    (600, -0.09),
    (650, -0.075),
    (700, -0.055),
    (750, -0.045),
    (800, -0.04),
    (850, -0.025),
    (900, -0.01),
    (1000, -0.005),
)
SERVICE_TAX_RATE = 0.08
KWTBB_RATE = 0.016
KWTBB_THRESHOLD_KWH = 300


@dataclass(frozen=True)
class MonthRule:
    """What applies to the days of one calendar month."""

    threshold: float  # kWh; a bill above it pays AFA, retail and service tax
    afa_rate: float  # RM/kWh, negative for a rebate


RuleFor = Callable[[date], MonthRule]


@dataclass(frozen=True)
class Rates:
    """Tariff rates in RM; pairs are (up to tier_kwh, above tier_kwh)."""

    general: tuple[float, float] = (0.2703, 0.3703)
    tou_peak: tuple[float, float] = (0.2852, 0.3852)
    tou_offpeak: tuple[float, float] = (0.2443, 0.3443)
    tier_kwh: float = 1500
    capacity: float = 0.0455
    network: float = 0.1285
    retail: float = 10.0
    ict: tuple[tuple[float, float], ...] = ICT_TIERS


@dataclass(frozen=True)
class Bill:
    """A bill in RM, rounded to 2 decimals. Rebates are negative."""

    peak: float
    offpeak: float  # all of the generation charge on the general tariff
    afa: float
    capacity: float
    network: float
    retail: float
    ict: float
    service_tax: float
    kwtbb: float
    nem_peak: float
    nem_offpeak: float
    nem_capacity: float
    nem_network: float
    nem_ict: float
    nem_uncapped: float
    nem_applied: float
    nem_excess_kwh: float  # export above the import, in kWh, not RM
    nem_balance_kwh: float  # what is left after this bill, with what was carried in
    total: float
    ict_rate: float  # RM/kWh, not rounded


@dataclass(frozen=True)
class _Usage:
    """Energy of one calendar month, or of several billed together."""

    days: int
    kwh: float
    taxable_kwh: float  # the part above the tax-free allowance
    rule: MonthRule  # of the first month


def ict_rate(kwh: float, rates: Rates) -> float:
    """Return the incentive rate for a whole cycle's usage."""
    return next((rate for limit, rate in rates.ict if kwh <= limit), 0.0)


def _money(value: float) -> float:
    """Round to 2 decimals, halves away from zero, as TNB does."""
    size = abs(value)
    size += sys.float_info.epsilon * max(1.0, size)  # 1.005 is stored as 1.00499...
    # Adding 0.0 turns -0.0 into 0.0.
    return math.copysign(math.floor(size * 100 + 0.5) / 100, value) + 0.0


def _share(total_kwh: float, days: int, total_days: int) -> float:
    """Return the whole kWh that fall in the first `days` of the cycle."""
    if days == total_days:
        return total_kwh  # the last month keeps any fraction
    return min(total_kwh, math.floor(total_kwh * days / total_days + 0.5))


def _split_by_month(
    kwh: float, start: date, end: date, rule_for: RuleFor
) -> list[_Usage]:
    """Split the cycle's usage and tax-free allowance between calendar months."""
    total_days = (end - start).days + 1
    months = []
    first, elapsed, used = start, 0, 0
    while first <= end:
        next_month = (first.replace(day=1) + timedelta(days=32)).replace(day=1)
        days = (min(end, next_month - timedelta(days=1)) - first).days + 1
        rule = rule_for(first)
        allowance = math.floor(
            rule.threshold * (elapsed + days) / total_days + 0.5
        ) - math.floor(rule.threshold * elapsed / total_days + 0.5)
        elapsed += days
        cumulative = _share(kwh, elapsed, total_days)
        month_kwh = cumulative - used
        months.append(_Usage(days, month_kwh, max(0, month_kwh - allowance), rule))
        first, used = next_month, cumulative
    return months


def calculate_bill(
    import_kwh: float,
    export_kwh: float,
    start: date,
    end: date,
    rule_for: RuleFor,
    rates: Rates = Rates(),
    peak_kwh: float | None = None,
    carried_kwh: float = 0.0,
) -> Bill:
    """Return the bill of the cycle from `start` to `end`, both included.

    `peak_kwh` is the imported energy at ToU peak times; None means the general
    tariff. `carried_kwh` is the NEM balance that earlier bills left; it is
    credited like export.
    """
    total_days = (end - start).days + 1
    months = _split_by_month(import_kwh, start, end, rule_for)

    tier = 1 if import_kwh > rates.tier_kwh else 0
    if peak_kwh is None:
        total_peak = 0.0
        peak_rate, offpeak_rate = 0.0, rates.general[tier]
    else:
        total_peak = max(0.0, min(peak_kwh, import_kwh))
        peak_rate, offpeak_rate = rates.tou_peak[tier], rates.tou_offpeak[tier]

    # Months with one common threshold are charged as one block of usage.
    if len({month.rule.threshold for month in months}) == 1:
        blocks = [
            _Usage(
                total_days,
                import_kwh,
                sum(month.taxable_kwh for month in months),
                months[0].rule,
            )
        ]
    else:
        blocks = months

    incentive = ict_rate(import_kwh, rates)
    charges = dict.fromkeys(("peak", "offpeak", "capacity", "network", "ict"), 0.0)
    taxable = 0.0  # base of the service tax
    elapsed, used_peak = 0, 0.0
    for block in blocks:
        elapsed += block.days
        block_peak = max(
            0.0,
            min(block.kwh, _share(total_peak, elapsed, total_days) - used_peak),
        )
        used_peak += block_peak
        # Peak energy uses up the tax-free allowance first.
        exempt = block.kwh - block.taxable_kwh
        exempt_peak = min(block_peak, exempt)
        exempt_offpeak = exempt - exempt_peak
        taxable_peak = block_peak - exempt_peak
        taxable_offpeak = block.kwh - block_peak - exempt_offpeak
        for name, exempt_kwh, taxable_kwh, rate in (
            ("peak", exempt_peak, taxable_peak, peak_rate),
            ("offpeak", exempt_offpeak, taxable_offpeak, offpeak_rate),
            ("capacity", exempt, block.taxable_kwh, rates.capacity),
            ("network", exempt, block.taxable_kwh, rates.network),
            ("ict", exempt, block.taxable_kwh, incentive),
        ):
            taxed = _money(taxable_kwh * rate)
            charges[name] += _money(exempt_kwh * rate) + taxed
            taxable += taxed

    # AFA, retail and service tax depend on the whole cycle's usage being above
    # the threshold of each month.
    afa, chargeable_days = 0.0, 0
    for month in months:
        if import_kwh > month.rule.threshold:
            chargeable_days += month.days
            afa += _money(month.kwh * month.rule.afa_rate)
            taxable += _money(month.taxable_kwh * month.rule.afa_rate)
    retail = _money(rates.retail * chargeable_days / total_days)
    service_tax = (
        _money((taxable + retail) * SERVICE_TAX_RATE) if chargeable_days else 0.0
    )

    # Each line is rounded on its own, so on a few Wh the incentive alone can
    # round to a sen while every charge rounds to 0. It never exceeds the charges.
    other_charges = sum(charges.values()) - charges["ict"] + afa + retail
    charges["ict"] = max(charges["ict"], -other_charges)

    before_tax = _money(sum(charges.values()) + afa + retail)
    kwtbb = (
        _money(sum(charges.values()) * KWTBB_RATE)
        if import_kwh > KWTBB_THRESHOLD_KWH
        else 0.0
    )

    # Solar export is credited up to the imported kWh, at the rates the import is
    # charged at, and the rest is carried on in kWh. The credit never goes below
    # zero charges and never against the taxes.
    credited = min(export_kwh + carried_kwh, import_kwh)
    export_peak = min(total_peak, credited)
    export_offpeak = credited - export_peak
    nem_peak = _money(-export_peak * peak_rate)
    nem_offpeak = _money(-export_offpeak * offpeak_rate)
    nem_capacity = _money(-credited * rates.capacity)
    nem_network = _money(-credited * rates.network)
    nem_ict = _money(-credited * incentive)
    # TNB adds up the lines as rounded.
    credit = -(nem_peak + nem_offpeak + nem_capacity + nem_network + nem_ict)
    applied = min(_money(credit), max(before_tax, 0.0))

    return Bill(
        peak=_money(charges["peak"]),
        offpeak=_money(charges["offpeak"]),
        afa=_money(afa),
        capacity=_money(charges["capacity"]),
        network=_money(charges["network"]),
        retail=retail,
        ict=_money(charges["ict"]),
        service_tax=service_tax,
        kwtbb=kwtbb,
        nem_peak=nem_peak,
        nem_offpeak=nem_offpeak,
        nem_capacity=nem_capacity,
        nem_network=nem_network,
        nem_ict=nem_ict,
        nem_uncapped=_money(-credit),
        nem_applied=_money(-applied),
        nem_excess_kwh=round(max(0.0, export_kwh - import_kwh), 4),
        nem_balance_kwh=round(export_kwh + carried_kwh - credited, 4),
        total=_money(before_tax - applied + service_tax + kwtbb),
        ict_rate=incentive,
    )
