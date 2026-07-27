"""Argument parsing shared by every tool family.

Arguments arrive from a model, so these parsers assume nothing: every one
rejects rather than coerces, and every bound that drives a loop is checked here
rather than left to the handler.

No message echoes a caller-supplied value back, so an error can never be used
to relay text through this server into someone else's agent.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from business_days_mcp.calendars import (
    DEFAULT_COUNTRY,
    Calendar,
    is_supported_country,
    subdivisions_for,
    today_utc,
)
from business_days_mcp.result import Invalid

MIN_YEAR = 1970
MAX_YEAR_AHEAD = 50


def mapping(arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise Invalid("Arguments must be an object.")
    return arguments


def _check_year(year: int, field: str) -> None:
    if not MIN_YEAR <= year <= today_utc().year + MAX_YEAR_AHEAD:
        raise Invalid(f"'{field}' is outside the supported year range.")


def required_date(arguments: dict[str, Any], field: str = "date") -> date:
    raw = arguments.get(field)
    if not isinstance(raw, str) or not raw:
        raise Invalid(f"'{field}' is required and must be a string in YYYY-MM-DD form.")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        raise Invalid(f"'{field}' is not a valid calendar date. Expected YYYY-MM-DD.") from None
    _check_year(parsed.year, field)
    return parsed


def required_datetime(arguments: dict[str, Any], field: str) -> datetime:
    raw = arguments.get(field)
    if not isinstance(raw, str) or not raw:
        raise Invalid(f"'{field}' is required and must be a date and time, e.g. 2026-07-27T09:00.")
    if "T" not in raw:
        raise Invalid(f"'{field}' needs a time as well as a date, e.g. 2026-07-27T09:00.")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise Invalid(f"'{field}' is not a valid date and time.") from None
    if parsed.tzinfo is not None:
        # Business hours are wall-clock by nature. Silently dropping an offset
        # would answer for a different day than the caller meant.
        raise Invalid(f"'{field}' must not carry a UTC offset; business hours are local wall-clock.")
    _check_year(parsed.year, field)
    return parsed


def time_of_day(arguments: dict[str, Any], field: str, default: time) -> time:
    raw = arguments.get(field)
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise Invalid(f"'{field}' must be a time in HH:MM form.")
    try:
        parsed = time.fromisoformat(raw)
    except ValueError:
        raise Invalid(f"'{field}' is not a valid time. Expected HH:MM.") from None
    if parsed.tzinfo is not None:
        raise Invalid(f"'{field}' must not carry a UTC offset.")
    return parsed


def required_text(arguments: dict[str, Any], field: str, *, max_chars: int) -> str:
    raw = arguments.get(field)
    if not isinstance(raw, str) or not raw.strip():
        raise Invalid(f"'{field}' is required and must be a non-empty string.")
    if len(raw) > max_chars:
        raise Invalid(f"'{field}' is too long (limit {max_chars} characters).")
    return raw.strip()


def whole_number(arguments: dict[str, Any], field: str, *, minimum: int, maximum: int) -> int:
    raw = arguments.get(field)
    # bool is an int in Python, and `True` is never a sensible count.
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise Invalid(f"'{field}' is required and must be a whole number.")
    if not minimum <= raw <= maximum:
        raise Invalid(f"'{field}' is out of range.")
    return raw


def optional_whole_number(
    arguments: dict[str, Any], field: str, *, default: int, minimum: int, maximum: int
) -> int:
    if arguments.get(field) is None:  # absent, or an explicit JSON null
        return default
    return whole_number(arguments, field, minimum=minimum, maximum=maximum)


def number_of_hours(arguments: dict[str, Any], field: str, *, maximum: float) -> float:
    raw = arguments.get(field)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise Invalid(f"'{field}' is required and must be a number of hours.")
    if raw < 0:
        raise Invalid(f"'{field}' cannot be negative.")
    if raw > maximum:
        raise Invalid(f"'{field}' is out of range.")
    return float(raw)


def calendar(arguments: dict[str, Any]) -> Calendar:
    """The country/subdivision calendar a call applies to. Both are optional;
    the country defaults, and an unknown code is refused rather than silently
    falling back — a wrong calendar produces confidently wrong answers."""
    raw_country = arguments.get("country")
    if raw_country is None:  # absent, or an explicit JSON null
        country = DEFAULT_COUNTRY
    elif not isinstance(raw_country, str):
        raise Invalid("'country' must be a two-letter ISO 3166-1 alpha-2 code.")
    else:
        country = raw_country.upper()
        if not is_supported_country(country):
            raise Invalid("'country' is not a recognised ISO 3166-1 alpha-2 code.")

    raw_subdivision = arguments.get("subdivision")
    if raw_subdivision is None:
        return Calendar(country)
    if not isinstance(raw_subdivision, str):
        raise Invalid("'subdivision' must be a subdivision code.")
    code = raw_subdivision.upper()
    available = subdivisions_for(country)
    if code not in available:
        listed = ", ".join(available) if available else "none"
        raise Invalid(f"'subdivision' is not valid for this country. Available: {listed}.")
    return Calendar(country, code)


def year_and_month(arguments: dict[str, Any]) -> tuple[int, int]:
    year = whole_number(
        arguments, "year", minimum=MIN_YEAR, maximum=today_utc().year + MAX_YEAR_AHEAD
    )
    month = whole_number(arguments, "month", minimum=1, maximum=12)
    return year, month
