"""AFA rates and usage thresholds by date.

AFA, the retail charge and service tax apply only above a threshold that TNB
raises for dated "protection" periods.

Pure functions with no Home Assistant imports. Anything unexpected in input or
stored data raises ValueError, so it is rejected as a whole.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

TARIFF_START = date(2025, 7, 1)
MAX_AFA_RATE = 1.0  # RM/kWh, rebate or surcharge
MAX_THRESHOLD_KWH = 5000
MAX_URL = 255  # characters, the most that a text entity can show
MAX_LINE = 500  # characters; matching a line takes the square of its length


@dataclass(frozen=True)
class Protection:
    """The threshold is `expanded` from `start` to `end`, otherwise `base`."""

    base: float
    expanded: float
    start: date
    end: date


@dataclass(frozen=True)
class Published:
    """What TNB has published."""

    afa: dict[str, float]  # "YYYY-MM" -> RM/kWh, confirmed only
    protection: Protection  # the newest period
    past: tuple[Protection, ...] = ()  # replaced by later ones, oldest first

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON form used in storage."""
        data = asdict(self)
        data["past"] = list(data["past"])
        for period in (data["protection"], *data["past"]):
            period["start"] = period["start"].isoformat()
            period["end"] = period["end"].isoformat()
        return data

    @classmethod
    def from_dict(cls, data: Any) -> Published:
        """Read the JSON form."""
        afa = _mapping(_field(data, "afa"))
        past = data.get("past", [])  # absent from data saved without it
        if not isinstance(past, list):
            raise ValueError("past is not a list")
        keys = ("base", "expanded", "start", "end")
        return _published(
            {month: _afa_rate(rate) for month, rate in afa.items()},
            _protection(_field(data, "protection"), keys),
            tuple(_protection(period, keys) for period in past),
        )


@dataclass(frozen=True)
class UserThreshold:
    """A threshold the user set, in force from `applies_from`."""

    value: float  # kWh; 0 means that the charges apply to any usage
    applies_from: date  # first of a month
    earlier: tuple[UserThreshold, ...] = ()  # replaced by later ones, oldest first

    def then(self, value: float, applies_from: date) -> UserThreshold:
        """Return a new value that leaves the days before it as they are."""
        values = (*self.earlier, replace(self, earlier=()))
        return UserThreshold(
            value,
            applies_from,
            tuple(old for old in values if old.applies_from < applies_from),
        )

    def on(self, day: date) -> UserThreshold | None:
        """Return the value in force on a day, if any."""
        values = [old for old in (*self.earlier, self) if old.applies_from <= day]
        return max(values, key=lambda old: old.applies_from, default=None)

    def needed_from(self, day: date) -> UserThreshold:
        """Forget earlier values that no day from `day` on uses."""
        first = self.on(day)
        start = first.applies_from if first else day
        return replace(
            self, earlier=tuple(old for old in self.earlier if old.applies_from >= start)
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON form used in storage."""
        data = {"value": self.value, "applies_from": self.applies_from.isoformat()}
        if self.earlier:
            data["earlier"] = [old.to_dict() for old in self.earlier]
        return data

    @classmethod
    def from_dict(cls, data: Any) -> UserThreshold:
        """Read the JSON form."""
        value = _number(_field(data, "value"), 0, MAX_THRESHOLD_KWH)
        applies_from = _date(_field(data, "applies_from"))
        if applies_from.day != 1:
            raise ValueError(f"Not the first of a month: {applies_from}")
        earlier = data.get("earlier", [])
        if not isinstance(earlier, list):
            raise ValueError("earlier is not a list")
        return cls(value, applies_from, tuple(cls.from_dict(old) for old in earlier))


@dataclass(frozen=True)
class UserAfa:
    """An AFA rate the user set, in force for every month until it is removed."""

    rate: float  # RM/kWh, a rebate is negative
    at: str  # ISO time it was set

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON form used in storage."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> UserAfa:
        """Read the JSON form."""
        rate = _afa_rate(_field(data, "rate"))
        at = _field(data, "at")
        if not isinstance(at, str):
            raise ValueError(f"Not a time: {at!r:.50}")
        datetime.fromisoformat(at)  # ValueError if it is not a time
        return cls(rate, at)


@dataclass(frozen=True)
class AfaLink:
    """The user's link to an AFA rate, and the last rate fetched."""

    url: str
    rate: float | None = None  # RM/kWh; from the link before, until this one answers
    fetched_at: str | None = None  # ISO time this link last gave a rate

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON form used in storage."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> AfaLink:
        """Read the JSON form. Only "url" is required.

        No error quotes the link: it can hold a password, and errors are logged.
        """
        url = data.get("url") if isinstance(data, dict) else None
        if not isinstance(url, str) or len(url) > MAX_URL:
            raise ValueError(f"Not a link of at most {MAX_URL} characters")
        try:
            parts = urlsplit(url)
            parts.port  # ValueError if it is not a port
        except ValueError:
            raise ValueError("Not a link") from None
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("Not a link")
        rate, fetched_at = data.get("rate"), data.get("fetched_at")
        if rate is not None:
            rate = _afa_rate(rate)
        if fetched_at is not None:
            if not isinstance(fetched_at, str):
                raise ValueError(f"Not a time: {fetched_at!r:.50}")
            datetime.fromisoformat(fetched_at)  # ValueError if it is not a time
        return cls(url, rate, fetched_at)


@dataclass(frozen=True)
class Threshold:
    """The threshold in force on one day."""

    value: float  # kWh
    source: str  # "manual", "tnb" or "built_in"
    confirmed: bool  # False when nothing is known about that day yet
    applies_from: date  # first day of this value
    automatic_value: float  # what it would be without the user's value


BUILT_IN = Published(
    {
        "2025-07": 0.0,
        "2025-08": -0.0145,
        "2025-09": -0.0110,
        "2025-10": -0.0650,
        "2025-11": -0.0891,
        "2025-12": -0.0642,
        "2026-01": -0.0499,
        "2026-02": -0.0277,
        "2026-03": -0.0215,
        "2026-04": -0.0047,
        "2026-05": 0.0138,
        "2026-06": 0.0259,
        "2026-07": 0.0359,
        "2026-08": 0.0380,
        "2026-09": 0.0367,
        "2026-10": 0.0361,
        "2026-11": 0.0360,
        "2026-12": 0.0379,
    },
    Protection(600, 800, date(2026, 9, 1), date(2026, 12, 31)),
)


def _mapping(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"Expected an object, got {value!r:.50}")
    return value


def _field(data: Any, key: str) -> Any:
    if key not in _mapping(data):
        raise ValueError(f"Missing {key!r}")
    return data[key]


def _number(value: Any, low: float, high: float) -> float:
    # The range test also rejects NaN, infinity and huge integers.
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not low <= value <= high
    ):
        raise ValueError(f"Not a number from {low} to {high}: {value!r:.50}")
    return value


def _integer(value: Any, low: int, high: int) -> int:
    if not isinstance(_number(value, low, high), int):
        raise ValueError(f"Not a whole number: {value}")
    return value


def _afa_rate(value: Any) -> float:
    # Adding 0.0 turns -0.0 into 0.0.
    return _number(value, -MAX_AFA_RATE, MAX_AFA_RATE) + 0.0


def _threshold(value: Any) -> float:
    if _number(value, 0, MAX_THRESHOLD_KWH) == 0:
        raise ValueError("A threshold must be positive")
    return value


def _date(value: Any) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        raise ValueError(f"Not a YYYY-MM-DD date: {value!r:.50}")
    return date.fromisoformat(value)  # ValueError for a day that does not exist


def _protection(data: Any, keys: tuple[str, str, str, str]) -> Protection:
    """Read a period; `keys` name its base, expanded, start and end."""
    base, expanded, start, end = (_field(data, key) for key in keys)
    protection = Protection(
        _threshold(base), _threshold(expanded), _date(start), _date(end)
    )
    if protection.end < protection.start:
        raise ValueError("The protection period ends before it starts")
    return protection


def _published(
    afa: dict[str, float],
    protection: Protection,
    past: tuple[Protection, ...] = (),
) -> Published:
    if not afa:
        raise ValueError("No confirmed AFA rates")
    for month in afa:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise ValueError(f"Not a YYYY-MM month: {month!r:.50}")
    return Published(afa, protection, past)


def _check_order(confirmed: dict[str, float], unconfirmed: set[str]) -> None:
    """TNB confirms months in order; anything else means a marker is wrong."""
    if confirmed and unconfirmed and max(confirmed) >= min(unconfirmed):
        raise ValueError(
            f"{max(confirmed)} is confirmed but {min(unconfirmed)} is not"
        )


def _js_object(text: str, name: str, entry: str) -> list[re.Match[str]]:
    """Match each line of `const <name> = {...};` against the `entry` pattern.

    The file is only read, never run. Any line that is not an entry, a comment
    or blank is an error.
    """
    blocks = re.findall(
        rf"^[ \t]*const[ \t]+{name}[ \t]*=[ \t]*\{{(.*?)^[ \t]*\}}[ \t]*;?[ \t\r]*$",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if len(blocks) != 1:
        raise ValueError(f"Expected one {name}, found {len(blocks)}")
    matches = []
    for line in blocks[0].splitlines():
        line = line.strip()
        if len(line) > MAX_LINE:
            raise ValueError(f"Line too long in {name}")
        if match := re.fullmatch(rf"{entry}\s*,?\s*(?://(?P<comment>.*))?", line):
            matches.append(match)
        # A comment about forecasts on its own line could cover the entries
        # below it, which would then pass as confirmed.
        elif line and (not line.startswith("//") or "forecast" in line.lower()):
            raise ValueError(f"Unexpected line in {name}: {line!r:.80}")
    return matches


def parse_rates_js(text: str) -> Published:
    """Read the confirmed rates and the protection period from TNB's rates.js.

    A rate is confirmed when its comment is empty or "update-monthly", with or
    without a leading "*". Any other comment, such as "forecast", leaves it out.
    """
    afa: dict[str, float] = {}
    unconfirmed: set[str] = set()
    for match in _js_object(
        text,
        "FUEL_BY_MONTH",
        r'"(?P<month>\d{4}-\d\d)"\s*:\s*(?P<rate>[+-]?\d+(?:\.\d+)?)',
    ):
        month = match["month"]
        if month in afa or month in unconfirmed:
            raise ValueError(f"Two rates for {month}")
        rate = _afa_rate(float(match["rate"]))
        comment = "".join((match["comment"] or "").lower().split())
        if comment in ("", "update-monthly", "*update-monthly"):
            afa[month] = rate
        else:
            unconfirmed.add(month)
    _check_order(afa, unconfirmed)

    values: dict[str, str] = {}
    for match in _js_object(
        text,
        "DOMESTIC_PROTECTION",
        r'(?P<key>\w+)\s*:\s*(?P<value>\d+|"[^"]*")',
    ):
        if match["key"] in values:
            raise ValueError(f"Two values for {match['key']}")
        values[match["key"]] = match["value"]
    keys = ("BASE_THRESHOLD", "EXPANDED_THRESHOLD", "START_DATE", "END_DATE")
    if set(values) != set(keys):
        raise ValueError(f"Unexpected DOMESTIC_PROTECTION keys: {sorted(values)}")
    base, expanded, start, end = (values[key] for key in keys)
    period = {
        # int() raises ValueError for a quoted threshold.
        "BASE_THRESHOLD": int(base),
        "EXPANDED_THRESHOLD": int(expanded),
        "START_DATE": start.strip('"'),
        "END_DATE": end.strip('"'),
    }
    return _published(afa, _protection(period, keys))


def parse_complete(payload: Any) -> Published:
    """Read the reply of the rate server's /complete.

    The reply must say which rates are forecasts and carry the protection
    period. Servers before 3.1.1 send neither, so their replies are rejected:
    nothing in them shows what TNB has confirmed.
    """
    rows = _field(payload, "all_rates")
    if not isinstance(rows, list):
        raise ValueError("all_rates is not a list")

    afa: dict[str, float] = {}
    unconfirmed: set[str] = set()
    for row in rows:
        year = _integer(_field(row, "year"), 2000, 9999)
        month = _integer(_field(row, "start_month"), 1, 12)
        rate = _afa_rate(_field(row, "rate_rm"))
        forecast = _field(row, "forecast")
        if not isinstance(forecast, bool):
            raise ValueError("forecast is not true or false")
        key = f"{year}-{month:02d}"
        if forecast:
            unconfirmed.add(key)
        elif afa.setdefault(key, rate) != rate:
            raise ValueError(f"Two rates for {key}")

    _check_order(afa, unconfirmed)

    return _published(
        afa,
        _protection(
            _field(_field(payload, "tariffs"), "protection"),
            (
                "base_threshold_kwh",
                "expanded_threshold_kwh",
                "expanded_start",
                "expanded_end",
            ),
        ),
    )


def merge(
    older: Published, newer: Published, keep_later_period: bool = False
) -> Published:
    """Combine two publications; the newer one wins where both speak.

    A protection period that starts later than the older one does not replace
    it: the older one still decides the days before.

    With keep_later_period, `newer` may be an out-of-date copy: if its period
    starts before the older one's, or on the same day and ends before it, only
    periods not known yet are taken from it. The same if it has the same dates
    and is just the built-in period, while the older one's thresholds differ.
    """
    old_dates = (older.protection.start, older.protection.end)
    new_dates = (newer.protection.start, newer.protection.end)
    if keep_later_period and (
        new_dates < old_dates
        or new_dates == old_dates
        and newer.protection == BUILT_IN.protection != older.protection
    ):
        known = {period.start for period in (older.protection, *older.past)}
        missing = tuple(
            period
            for period in (*newer.past, newer.protection)
            if period.start not in known
        )
        newer = Published(newer.afa, older.protection, older.past + missing)
    past = older.past
    if newer.protection.start > older.protection.start:
        past += (older.protection,)
    # Each period once, oldest first; of two with one start the newer one is last.
    past = tuple(
        sorted(dict.fromkeys(past + newer.past), key=lambda period: period.start)
    )
    return Published({**older.afa, **newer.afa}, newer.protection, past)


def afa_for(day: date, published: Published) -> float:
    """Return the month's AFA rate, or the last confirmed one before it."""
    month = f"{day.year:04d}-{day.month:02d}"
    earlier = [known for known in published.afa if known <= month]
    return published.afa[max(earlier) if earlier else min(published.afa)]


def _value_on(day: date, protection: Protection) -> float:
    if protection.start <= day <= protection.end:
        return protection.expanded
    return protection.base


def threshold_for(
    day: date, published: Published, user: UserThreshold | None
) -> Threshold:
    """Return the threshold of a day.

    The newest protection period decides every day from its start. Earlier days
    are decided by the period before it, and so on back to the built-in one.
    """
    built_in = BUILT_IN.protection
    protection = next(
        (
            period
            for period in (published.protection, *reversed(published.past))
            if day >= period.start
        ),
        built_in,
    )
    automatic = _value_on(day, protection)
    user = user.on(day) if user is not None else None
    if user is not None:
        return Threshold(user.value, "manual", True, user.applies_from, automatic)

    from_tnb = protection != built_in and (
        protection.start <= day <= protection.end
        or protection.base != built_in.base
        or automatic != _value_on(day, built_in)
    )
    confirmed = from_tnb or day <= built_in.end or day < published.protection.start
    if day > protection.end:
        applies_from = protection.end + timedelta(days=1)
    elif day >= protection.start:
        applies_from = protection.start
    else:
        applies_from = TARIFF_START
    return Threshold(
        automatic,
        "tnb" if from_tnb else "built_in",
        confirmed,
        applies_from,
        automatic,
    )


def last_day_of_threshold(
    day: date, published: Published, user: UserThreshold | None
) -> date | None:
    """Return the last day before the threshold changes, or None if none is known."""
    value = threshold_for(day, published, user).value
    last_days = set()
    for period in (BUILT_IN.protection, *published.past, published.protection):
        if period.start > day:
            last_days.add(period.start - timedelta(days=1))
        if day <= period.end < date.max:
            last_days.add(period.end)
    return next(
        (
            last
            for last in sorted(last_days)
            if threshold_for(last + timedelta(days=1), published, user).value != value
        ),
        None,
    )
