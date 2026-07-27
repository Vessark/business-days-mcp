"""The business-day and SLA family — the wedge this server is listed on.

Support, billing and service teams live on this arithmetic, which is why it is
this server of a platform that claims to serve them. Everything here is a pure
function of its arguments over bundled data.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Any

from business_days_mcp import args
from business_days_mcp.calendars import Calendar
from business_days_mcp.result import Invalid, UtilityResult

# Generous enough that no honest caller meets them, small enough that no
# anonymous one can buy meaningful CPU on a public endpoint.
MAX_BUSINESS_HOURS = 2000
MAX_SHIFT_DAYS = 2600  # ~10 working years
MAX_SPAN_DAYS = 3660  # ~10 calendar years

DEFAULT_OPENS = time(9, 0)
DEFAULT_CLOSES = time(17, 0)
# A working day shorter than this makes the SLA walk absurdly many days to
# consume its hours. Without a floor, `closes` a millisecond after `opens` is a
# denial-of-service primitive costing the caller one small request.
MIN_BUSINESS_WINDOW = timedelta(minutes=15)


def _place(calendar: Calendar) -> dict[str, Any]:
    return {"country": calendar.country, "subdivision": calendar.subdivision}


def is_business_day(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    day = args.required_date(a)
    cal = args.calendar(a)
    cal.require_year(day.year)

    if not cal.is_business_day(day):
        reason = "weekend" if day.weekday() in (5, 6) else f"holiday: {cal.holiday_name(day)}"
    else:
        reason = "business day"

    return UtilityResult(
        value={
            "date": day.isoformat(),
            **_place(cal),
            "is_business_day": reason == "business day",
            "reason": reason,
        }
    )


def next_business_day(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    day = args.required_date(a)
    cal = args.calendar(a)
    cal.require_year(day.year)
    return UtilityResult(
        value={
            "date": day.isoformat(),
            **_place(cal),
            "next_business_day": cal.next_business_day(day).isoformat(),
        }
    )


def previous_business_day(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    day = args.required_date(a)
    cal = args.calendar(a)
    cal.require_year(day.year)
    return UtilityResult(
        value={
            "date": day.isoformat(),
            **_place(cal),
            "previous_business_day": cal.previous_business_day(day).isoformat(),
        }
    )


def add_business_days(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    day = args.required_date(a)
    days = args.whole_number(a, "days", minimum=-MAX_SHIFT_DAYS, maximum=MAX_SHIFT_DAYS)
    cal = args.calendar(a)
    cal.require_year(day.year)
    return UtilityResult(
        value={
            "date": day.isoformat(),
            "days": days,
            **_place(cal),
            "result_date": cal.shift(day, days).isoformat(),
        }
    )


def business_days_between(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    start = args.required_date(a, "start_date")
    end = args.required_date(a, "end_date")
    if abs((end - start).days) > MAX_SPAN_DAYS:
        raise Invalid("The range between 'start_date' and 'end_date' is too large.")
    cal = args.calendar(a)
    cal.require_range(min(start.year, end.year), max(start.year, end.year))
    return UtilityResult(
        value={
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            **_place(cal),
            "business_days": cal.days_between(start, end),
        }
    )


def first_business_day_of_month(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    year, month = args.year_and_month(a)
    cal = args.calendar(a)
    cal.require_year(year)
    return UtilityResult(
        value={
            "year": year,
            "month": month,
            **_place(cal),
            "first_business_day": cal.first_business_day_of_month(year, month).isoformat(),
        }
    )


def last_business_day_of_month(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    year, month = args.year_and_month(a)
    cal = args.calendar(a)
    cal.require_year(year)
    return UtilityResult(
        value={
            "year": year,
            "month": month,
            **_place(cal),
            "last_business_day": cal.last_business_day_of_month(year, month).isoformat(),
        }
    )


def sla_due_time(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    start = args.required_datetime(a, "start")
    hours = args.number_of_hours(a, "business_hours", maximum=MAX_BUSINESS_HOURS)
    opens = args.time_of_day(a, "opens", DEFAULT_OPENS)
    closes = args.time_of_day(a, "closes", DEFAULT_CLOSES)
    window = datetime.combine(date.min, closes) - datetime.combine(date.min, opens)
    if window < MIN_BUSINESS_WINDOW:
        raise Invalid("'closes' must be at least 15 minutes after 'opens'.")
    cal = args.calendar(a)
    cal.require_year(start.year)

    def opening_on(day: date) -> datetime:
        return datetime.combine(day, opens)

    started_within = cal.is_business_day(start.date()) and opens <= start.time() < closes

    if started_within:
        cursor = start
    elif cal.is_business_day(start.date()) and start.time() < opens:
        cursor = opening_on(start.date())  # the clock waits for the day to open
    else:
        cursor = opening_on(cal.next_business_day(start.date()))

    remaining = timedelta(hours=hours)
    while remaining > timedelta(0):
        available = datetime.combine(cursor.date(), closes) - cursor
        if available >= remaining:
            cursor += remaining
            remaining = timedelta(0)
        else:
            remaining -= available
            cursor = opening_on(cal.next_business_day(cursor.date()))

    return UtilityResult(
        value={
            "start": start.isoformat(),
            "business_hours": hours,
            **_place(cal),
            "opens": opens.isoformat(timespec="minutes"),
            "closes": closes.isoformat(timespec="minutes"),
            "started_within_business_hours": started_within,
            "due": cursor.isoformat(),
        }
    )


HANDLERS: dict[str, Callable[[Any], UtilityResult]] = {
    "is_business_day": is_business_day,
    "next_business_day": next_business_day,
    "previous_business_day": previous_business_day,
    "add_business_days": add_business_days,
    "business_days_between": business_days_between,
    "first_business_day_of_month": first_business_day_of_month,
    "last_business_day_of_month": last_business_day_of_month,
    "sla_due_time": sla_due_time,
}
