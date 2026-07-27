"""Business-day and holiday calendars.

Backed by the `holidays` package (MIT). It is a pure offline rule engine —
nothing here reaches the network at request time.

A hand-written holiday table would carry a built-in expiry date. A rule engine
removes that for most countries, but not all: each calendar declares the years
it actually knows about (Sri Lanka's ends in 2026, and many start well after
1970), and outside that range the library returns *no holidays at all* rather
than complaining. Answering "yes, an ordinary working day" for Sinhala New Year
is worse than refusing, so `Calendar` checks coverage and refuses instead.

Every scan is bounded. These loops run synchronously inside a request handler,
so an unbounded one is a denial-of-service primitive, not just a slow path.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any

import holidays

from business_days_mcp.result import Invalid

DEFAULT_COUNTRY = "US"

# A working week is Mon-Fri here. Countries with Sun-Thu weeks (much of the Gulf)
# are wrong under this assumption; the tool listing descriptions say Monday-Friday so
# the limitation is stated rather than hidden.
_WEEKEND = {5, 6}

# Defence in depth for the scanning loops below. Reached only if a caller-facing
# bound is missing or wrong, so crossing it is a bug rather than a normal
# refusal — but it must still degrade rather than spin.
MAX_SCAN_DAYS = 20_000


@lru_cache(maxsize=1)
def _supported() -> dict[str, tuple[str, ...]]:
    """ISO 3166-1 alpha-2 code -> its subdivision codes. `list_supported_countries`
    also carries three-letter aliases; the tool listing advertises alpha-2, so only
    alpha-2 is accepted and the aliases are filtered out here."""
    return {
        code: tuple(subdivs)
        for code, subdivs in holidays.list_supported_countries().items()
        if len(code) == 2
    }


def is_supported_country(country: str) -> bool:
    return country in _supported()


def subdivisions_for(country: str) -> tuple[str, ...]:
    return _supported().get(country, ())


def today_utc() -> date:
    """Only ever used to bound accepted inputs, never in an answer — the tools
    themselves are pure functions of their arguments."""
    return datetime.now(UTC).date()


def is_weekend(day: date) -> bool:
    return day.weekday() in _WEEKEND


@lru_cache(maxsize=512)
def _holiday_set(country: str, subdivision: str | None) -> Any:
    """Cached because building one is not free and the same handful recur; the
    objects expand lazily for whatever year is asked about."""
    return holidays.country_holidays(country, subdiv=subdivision)


@dataclass(frozen=True)
class Calendar:
    """One country's (optionally one subdivision's) working calendar."""

    country: str
    subdivision: str | None = None

    @property
    def _holidays(self) -> Any:
        return _holiday_set(self.country, self.subdivision)

    def coverage(self) -> tuple[int, int]:
        """The first and last year this calendar actually knows about."""
        cal = self._holidays
        return int(cal.start_year), int(cal.end_year)

    def require_year(self, year: int) -> None:
        """Refuse a year the calendar cannot answer for. Outside its range the
        library reports no holidays, which would read as an ordinary working
        year."""
        first, last = self.coverage()
        if not first <= year <= last:
            raise Invalid(
                f"Holiday data for this country covers {first}-{last}; "
                "the requested date falls outside it."
            )

    def require_range(self, first_year: int, last_year: int) -> None:
        self.require_year(first_year)
        self.require_year(last_year)

    def holiday_name(self, day: date) -> str | None:
        """The name of the public holiday on this date, or None on a working day."""
        name = self._holidays.get(day)
        return str(name) if name else None

    def is_business_day(self, day: date) -> bool:
        return not is_weekend(day) and self.holiday_name(day) is None

    def shift(self, day: date, days: int) -> date:
        """Move `days` business days from `day`. Zero returns `day` untouched,
        even if it is not itself a business day."""
        if days == 0:
            return day
        step = timedelta(days=1 if days > 0 else -1)
        remaining = abs(days)
        current = day
        scanned = 0
        while remaining:
            current += step
            scanned += 1
            if scanned > MAX_SCAN_DAYS:
                raise Invalid("That range is too large to compute.")
            self.require_year(current.year)
            if self.is_business_day(current):
                remaining -= 1
        return current

    def next_business_day(self, day: date) -> date:
        """The first business day strictly after `day`."""
        return self.shift(day, 1)

    def previous_business_day(self, day: date) -> date:
        """The last business day strictly before `day`."""
        return self.shift(day, -1)

    def days_between(self, start: date, end: date) -> int:
        """Business days in the half-open range [start, end) — the same
        convention as subtracting two dates, so Monday to Tuesday is 1 and a day
        to itself is 0. Negative when `end` precedes `start`."""
        if start == end:
            return 0
        sign = 1 if end > start else -1
        first, last = (start, end) if sign == 1 else (end, start)
        if (last - first).days > MAX_SCAN_DAYS:
            raise Invalid("That range is too large to compute.")
        count = 0
        current = first
        while current < last:
            if self.is_business_day(current):
                count += 1
            current += timedelta(days=1)
        return count * sign

    def first_business_day_of_month(self, year: int, month: int) -> date:
        day = date(year, month, 1)
        while not self.is_business_day(day):
            day += timedelta(days=1)
        return day

    def last_business_day_of_month(self, year: int, month: int) -> date:
        day = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
        while not self.is_business_day(day):
            day -= timedelta(days=1)
        return day


def coverage_horizon_years(country: str = DEFAULT_COUNTRY) -> int:
    """How many years past today this calendar still answers for. Asserted in
    the suite so that a backing dataset quietly running short fails a test
    instead of a caller."""
    _, last = Calendar(country).coverage()
    return last - today_utc().year
