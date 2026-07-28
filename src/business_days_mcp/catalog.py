"""The tool listing: name, description, and JSON Schema for every tool.

Kept as data next to the handlers so `tools/list` and the docs cannot drift
apart from what `invoke` actually accepts. Every tool takes an optional
`country` (ISO 3166-1 alpha-2, default US) and `subdivision` (e.g. SCT for
Scotland) where a calendar applies. A working week is Monday to Friday.
"""

from __future__ import annotations

from typing import Any

_COUNTRY = {"type": "string", "description": "ISO 3166-1 alpha-2 country code. Defaults to US."}
_SUBDIVISION = {"type": "string", "description": "Optional subdivision code, e.g. SCT."}
_DATE = {"type": "string", "description": "Calendar date, YYYY-MM-DD."}
_CRON = {"type": "string", "description": "A five-field cron expression, e.g. '30 9 * * MON-FRI'."}
_RRULE = {"type": "string", "description": "An RFC 5545 recurrence rule, e.g. 'FREQ=WEEKLY;BYDAY=MO,WE'."}
_COUNT = {"type": "integer", "description": "How many occurrences to return, 1-60. Defaults to 5."}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "is_business_day",
        "description": (
            "Returns whether a date is a working day, accounting for weekends and "
            "public holidays in the given country or subdivision."
        ),
        "inputSchema": _schema(
            {"date": _DATE, "country": _COUNTRY, "subdivision": _SUBDIVISION}, ["date"]
        ),
    },
    {
        "name": "next_business_day",
        "description": (
            "Returns the first working day strictly after the given date, stepping over "
            "weekends and public holidays for the chosen country or subdivision. Read-only "
            "and idempotent. The date itself is never returned even if it is a working day — "
            "use is_business_day to test a single date, add_business_days to move a known "
            "number of working days, or previous_business_day to step backwards. Country "
            "defaults to US; subdivision narrows the holiday set (e.g. SCT for Scotland)."
        ),
        "inputSchema": _schema(
            {"date": _DATE, "country": _COUNTRY, "subdivision": _SUBDIVISION}, ["date"]
        ),
    },
    {
        "name": "previous_business_day",
        "description": (
            "Returns the last working day strictly before the given date, stepping back over "
            "weekends and public holidays for the chosen country or subdivision. Read-only "
            "and idempotent. The date itself is never returned even if it is a working day — "
            "use is_business_day to test a single date, add_business_days with a negative "
            "count to move several working days back, or next_business_day to step forwards. "
            "Country defaults to US; subdivision narrows the holiday set (e.g. SCT for "
            "Scotland)."
        ),
        "inputSchema": _schema(
            {"date": _DATE, "country": _COUNTRY, "subdivision": _SUBDIVISION}, ["date"]
        ),
    },
    {
        "name": "add_business_days",
        "description": (
            "Move a number of working days forward or backward from a date, skipping "
            "weekends and public holidays. Use a negative number to count backwards. "
            "Zero returns the date unchanged."
        ),
        "inputSchema": _schema(
            {
                "date": _DATE,
                "days": {
                    "type": "integer",
                    "description": "Working days to move; may be negative.",
                },
                "country": _COUNTRY,
                "subdivision": _SUBDIVISION,
            },
            ["date", "days"],
        ),
    },
    {
        "name": "business_days_between",
        "description": (
            "Counts the working days between two dates, excluding weekends and public "
            "holidays. The range is half-open — the start date counts and the end date "
            "does not — so Monday to Tuesday is one working day. The result is negative "
            "when the end precedes the start."
        ),
        "inputSchema": _schema(
            {
                "start_date": _DATE,
                "end_date": _DATE,
                "country": _COUNTRY,
                "subdivision": _SUBDIVISION,
            },
            ["start_date", "end_date"],
        ),
    },
    {
        "name": "first_business_day_of_month",
        "description": (
            "Returns the first working day of a calendar month, scanning forward from the "
            "1st past weekends and public holidays for the chosen country or subdivision. "
            "Read-only; nothing is scheduled. Use this for month-opening deadlines such as "
            "billing runs or reporting cut-offs; use last_business_day_of_month for the "
            "closing end of a month, and next_business_day to step relative to an arbitrary "
            "date rather than a month boundary. Country defaults to US; subdivision narrows "
            "the holiday set (e.g. SCT for Scotland), so the answer can differ between "
            "regions of the same country."
        ),
        "inputSchema": _schema(
            {
                "year": {"type": "integer", "description": "Four-digit calendar year."},
                "month": {"type": "integer", "description": "1-12."},
                "country": _COUNTRY,
                "subdivision": _SUBDIVISION,
            },
            ["year", "month"],
        ),
    },
    {
        "name": "last_business_day_of_month",
        "description": (
            "Returns the last working day of a calendar month, scanning backwards from the "
            "final calendar day past weekends and public holidays for the chosen country or "
            "subdivision. Read-only; nothing is scheduled. Use this for month-end deadlines "
            "such as payroll, invoicing or period close; use first_business_day_of_month for "
            "the opening end of a month, and previous_business_day to step relative to an "
            "arbitrary date rather than a month boundary. Country defaults to US; subdivision "
            "narrows the holiday set (e.g. SCT for Scotland), so the answer can differ "
            "between regions of the same country."
        ),
        "inputSchema": _schema(
            {
                "year": {"type": "integer", "description": "Four-digit calendar year."},
                "month": {"type": "integer", "description": "1-12."},
                "country": _COUNTRY,
                "subdivision": _SUBDIVISION,
            },
            ["year", "month"],
        ),
    },
    {
        "name": "sla_due_time",
        "description": (
            "Works out when a service-level agreement falls due, counting only business "
            "hours on working days. If the clock starts outside business hours it waits "
            "until the next working day opens. Business hours default to 09:00-17:00 "
            "and times are wall-clock in the calendar's own locality."
        ),
        "inputSchema": _schema(
            {
                "start": {
                    "type": "string",
                    "description": "When the clock starts, e.g. 2026-07-27T09:00.",
                },
                "business_hours": {
                    "type": "number",
                    "description": "How many business hours are allowed.",
                },
                "opens": {
                    "type": "string",
                    "description": "Opening time, HH:MM. Defaults to 09:00.",
                },
                "closes": {
                    "type": "string",
                    "description": "Closing time, HH:MM. Defaults to 17:00.",
                },
                "country": _COUNTRY,
                "subdivision": _SUBDIVISION,
            },
            ["start", "business_hours"],
        ),
    },
    {
        "name": "validate_cron_expression",
        "description": (
            "Checks whether a five-field cron expression is syntactically valid. "
            "Parsing only; nothing is scheduled or run."
        ),
        "inputSchema": _schema({"expression": _CRON}, ["expression"]),
    },
    {
        "name": "explain_cron_expression",
        "description": (
            "Translate a five-field cron expression into plain English. Supports "
            "ranges, lists, steps, and month or weekday names. This describes the "
            "expression; it never schedules or executes anything."
        ),
        "inputSchema": _schema({"expression": _CRON}, ["expression"]),
    },
    {
        "name": "next_cron_occurrences",
        "description": (
            "Computes when a five-field cron expression would next fire after a given "
            "start time, returning up to 60 timestamps. A pure calculation over the "
            "expression: no job is created, stored, or executed."
        ),
        "inputSchema": _schema(
            {
                "expression": _CRON,
                "start": {
                    "type": "string",
                    "description": "Occurrences are computed after this, e.g. 2026-07-27T09:00.",
                },
                "count": _COUNT,
            },
            ["expression", "start"],
        ),
    },
    {
        "name": "validate_recurrence_rule",
        "description": (
            "Check whether an iCalendar recurrence rule (RRULE) is valid and "
            "supported. Parsing only; nothing is scheduled."
        ),
        "inputSchema": _schema({"rule": _RRULE}, ["rule"]),
    },
    {
        "name": "explain_recurrence_rule",
        "description": (
            "Describes an iCalendar recurrence rule (RRULE) in plain English. Nothing "
            "is scheduled or executed."
        ),
        "inputSchema": _schema({"rule": _RRULE}, ["rule"]),
    },
    {
        "name": "next_recurrence_occurrences",
        "description": (
            "Expand an iCalendar recurrence rule (RRULE) into its next occurrences "
            "from a start date and time, honouring INTERVAL, COUNT, UNTIL, BYDAY, "
            "BYMONTHDAY, and BYMONTH. A pure calculation: it creates no schedule, "
            "stores nothing, and runs nothing."
        ),
        "inputSchema": _schema(
            {
                "rule": _RRULE,
                "start": {
                    "type": "string",
                    "description": "Occurrences begin at or after this, e.g. 2026-07-27T09:00.",
                },
                "count": _COUNT,
            },
            ["rule", "start"],
        ),
    },
]
