"""The business-day and SLA tools at the pure computation seam.

This is what the tool descriptions actually claim, so correctness here is what
matters most. Cases are table-driven and deliberately dwell on
the boundaries that make calendar code wrong: substituted holidays, holidays
that differ by country and subdivision, month ends that fall on a weekend, and
SLA clocks that start outside business hours.
"""

from datetime import UTC, date, datetime

import pytest

from business_days_mcp import invoke
from business_days_mcp.calendars import coverage_horizon_years

# ---------------------------------------------------------------- predicates

NEXT_BUSINESS_DAY = [
    ("2026-07-24", "US", "2026-07-27"),  # Friday -> Monday
    ("2026-07-27", "US", "2026-07-28"),  # Monday -> Tuesday
    ("2026-07-02", "US", "2026-07-06"),  # Thu -> Fri is observed Independence Day
    ("2026-07-02", "DE", "2026-07-03"),  # ...but an ordinary Friday in Germany
    ("2026-12-24", "GB", "2026-12-29"),  # Christmas, Boxing Day, weekend, substitute
]


@pytest.mark.parametrize(("day", "country", "expected"), NEXT_BUSINESS_DAY)
def test_next_business_day(day: str, country: str, expected: str) -> None:
    out = invoke("next_business_day", {"date": day, "country": country})
    assert out.is_error is False
    assert out.value["next_business_day"] == expected


PREVIOUS_BUSINESS_DAY = [
    ("2026-07-27", "US", "2026-07-24"),  # Monday -> Friday
    ("2026-07-06", "US", "2026-07-02"),  # back across the observed holiday
    ("2026-12-29", "GB", "2026-12-24"),
]


@pytest.mark.parametrize(("day", "country", "expected"), PREVIOUS_BUSINESS_DAY)
def test_previous_business_day(day: str, country: str, expected: str) -> None:
    out = invoke("previous_business_day", {"date": day, "country": country})
    assert out.is_error is False
    assert out.value["previous_business_day"] == expected


def test_next_and_previous_are_strict() -> None:
    # A business day's "next" is never itself, or SLA maths silently stalls.
    out = invoke("next_business_day", {"date": "2026-07-27", "country": "US"})
    assert out.value["next_business_day"] != "2026-07-27"


# ------------------------------------------------------------------ addition

ADD_BUSINESS_DAYS = [
    ("2026-07-24", 1, "2026-07-27"),
    ("2026-07-24", 0, "2026-07-24"),
    ("2026-07-24", -1, "2026-07-23"),
    ("2026-07-27", 5, "2026-08-03"),
    ("2026-07-02", 1, "2026-07-06"),  # skips the observed holiday
]


@pytest.mark.parametrize(("day", "days", "expected"), ADD_BUSINESS_DAYS)
def test_add_business_days(day: str, days: int, expected: str) -> None:
    out = invoke("add_business_days", {"date": day, "days": days, "country": "US"})
    assert out.is_error is False
    assert out.value["result_date"] == expected


# ------------------------------------------------------------------- between

BUSINESS_DAYS_BETWEEN = [
    ("2026-07-24", "2026-07-27", 1),  # half-open: Friday counts, weekend does not
    ("2026-07-27", "2026-07-27", 0),  # same day
    ("2026-07-27", "2026-07-24", -1),  # reversed is negative
    ("2026-07-27", "2026-08-03", 5),  # a full week
    ("2026-07-02", "2026-07-06", 1),  # observed holiday not counted
]


@pytest.mark.parametrize(("start", "end", "expected"), BUSINESS_DAYS_BETWEEN)
def test_business_days_between(start: str, end: str, expected: int) -> None:
    out = invoke(
        "business_days_between", {"start_date": start, "end_date": end, "country": "US"}
    )
    assert out.is_error is False
    assert out.value["business_days"] == expected


# ------------------------------------------------------------ month boundary


def test_last_business_day_of_month_skips_a_weekend_month_end() -> None:
    out = invoke("last_business_day_of_month", {"year": 2026, "month": 5, "country": "US"})
    assert out.value["last_business_day"] == "2026-05-29"  # 31st is a Sunday


def test_first_business_day_of_month_skips_a_holiday() -> None:
    out = invoke("first_business_day_of_month", {"year": 2026, "month": 1, "country": "US"})
    assert out.value["first_business_day"] == "2026-01-02"  # 1st is New Year's Day


# ------------------------------------------------------------ subdivisions


def test_subdivisions_differ_from_the_national_calendar() -> None:
    # 2 Jan is a bank holiday in Scotland but a working day in England.
    scotland = invoke(
        "is_business_day", {"date": "2026-01-02", "country": "GB", "subdivision": "SCT"}
    )
    england = invoke(
        "is_business_day", {"date": "2026-01-02", "country": "GB", "subdivision": "ENG"}
    )
    assert scotland.value["is_business_day"] is False
    assert england.value["is_business_day"] is True


def test_unknown_subdivision_is_an_error() -> None:
    out = invoke("is_business_day", {"date": "2026-07-27", "country": "GB", "subdivision": "XX"})
    assert out.is_error is True


# -------------------------------------------------------------------- SLA


SLA_CASES = [
    # start, business hours, expected due
    ("2026-07-24T16:30:00", 4, "2026-07-27T12:30:00"),  # spills over the weekend
    ("2026-07-27T09:00:00", 1, "2026-07-27T10:00:00"),  # entirely within one day
    ("2026-07-27T07:00:00", 1, "2026-07-27T10:00:00"),  # before opening: clock waits
    ("2026-07-25T12:00:00", 1, "2026-07-27T10:00:00"),  # starts on a Saturday
    ("2026-07-27T17:00:00", 1, "2026-07-28T10:00:00"),  # exactly at close
    ("2026-07-02T16:00:00", 2, "2026-07-06T10:00:00"),  # across an observed holiday
]


@pytest.mark.parametrize(("start", "hours", "expected"), SLA_CASES)
def test_sla_due_time(start: str, hours: int, expected: str) -> None:
    out = invoke("sla_due_time", {"start": start, "business_hours": hours, "country": "US"})
    assert out.is_error is False, out.value
    assert out.value["due"] == expected


def test_sla_respects_custom_business_hours() -> None:
    out = invoke(
        "sla_due_time",
        {
            "start": "2026-07-27T08:00:00",
            "business_hours": 2,
            "opens": "08:00",
            "closes": "16:00",
            "country": "US",
        },
    )
    assert out.value["due"] == "2026-07-27T10:00:00"


def test_sla_reports_whether_the_clock_started_immediately() -> None:
    inside = invoke("sla_due_time", {"start": "2026-07-27T10:00:00", "business_hours": 1})
    outside = invoke("sla_due_time", {"start": "2026-07-25T10:00:00", "business_hours": 1})
    assert inside.value["started_within_business_hours"] is True
    assert outside.value["started_within_business_hours"] is False


def test_zero_hour_sla_is_due_when_the_clock_starts() -> None:
    out = invoke("sla_due_time", {"start": "2026-07-25T10:00:00", "business_hours": 0})
    assert out.value["due"] == "2026-07-27T09:00:00"


SLA_BAD = [
    {"start": "2026-07-27", "business_hours": 1},  # a date, not a datetime
    {"start": "2026-07-27T09:00:00"},  # no duration
    {"start": "2026-07-27T09:00:00", "business_hours": -1},
    {"start": "2026-07-27T09:00:00", "business_hours": "four"},
    {"start": "2026-07-27T09:00:00", "business_hours": 1, "opens": "25:00"},
    {"start": "2026-07-27T09:00:00", "business_hours": 1, "opens": "17:00", "closes": "09:00"},
    {"start": "2026-07-27T09:00:00", "business_hours": 100000},  # absurd, must be bounded
]


@pytest.mark.parametrize("arguments", SLA_BAD)
def test_bad_sla_arguments_error_rather_than_hang(arguments: dict) -> None:
    out = invoke("sla_due_time", arguments)
    assert out.is_error is True
    assert isinstance(out.value, str)


# ------------------------------------------------------------------ coverage


def test_a_country_whose_data_has_run_out_refuses_rather_than_guesses() -> None:
    # Sri Lanka's calendar ends in 2026. Outside a calendar's range the backing
    # library reports no holidays at all, so Sinhala New Year would come back as
    # an ordinary working day. Confidently wrong is worse than refusing.
    out = invoke("is_business_day", {"date": "2027-04-14", "country": "LK"})
    assert out.is_error is True
    assert "covers" in out.value


def test_a_year_before_a_calendar_begins_refuses() -> None:
    out = invoke("is_business_day", {"date": "1975-12-25", "country": "DE"})
    assert out.is_error is True


def test_three_letter_country_aliases_are_refused() -> None:
    # The tool listing advertises ISO 3166-1 alpha-2; accepting USA/LKA too would
    # mean echoing back a code we never documented.
    assert invoke("is_business_day", {"date": "2026-07-27", "country": "USA"}).is_error is True
    assert invoke("is_business_day", {"date": "2026-07-27", "country": "US"}).is_error is False


def test_a_hair_thin_business_day_is_refused_not_walked() -> None:
    # `closes` a millisecond after `opens` used to walk thousands of years of
    # calendar, burning seconds of CPU per call on a public endpoint — a
    # denial-of-service primitive costing the caller one small request.
    out = invoke(
        "sla_due_time",
        {
            "start": "2026-07-27T09:00:00",
            "business_hours": 1,
            "opens": "09:00",
            "closes": "09:00:00.001",
        },
    )
    assert out.is_error is True


def test_sla_rejects_an_offset_rather_than_silently_dropping_it() -> None:
    out = invoke("sla_due_time", {"start": "2026-07-27T09:00:00+05:00", "business_hours": 1})
    assert out.is_error is True
    assert "offset" in out.value


LEAP_AND_YEAR_BOUNDARY = [
    ("2028-02-29", "US", True),  # leap day, a Tuesday
    ("2028-02-28", "US", True),
    ("2026-12-31", "US", True),  # year boundary, a Thursday
    ("2027-01-01", "US", False),  # New Year's Day
]


@pytest.mark.parametrize(("day", "country", "expected"), LEAP_AND_YEAR_BOUNDARY)
def test_leap_days_and_year_boundaries(day: str, country: str, expected: bool) -> None:
    out = invoke("is_business_day", {"date": day, "country": country})
    assert out.is_error is False
    assert out.value["is_business_day"] is expected


def test_business_days_across_a_year_boundary() -> None:
    out = invoke(
        "business_days_between",
        {"start_date": "2026-12-30", "end_date": "2027-01-04", "country": "US"},
    )
    # Wed 30th, Thu 31st count; Fri 1st is New Year's Day; weekend follows.
    assert out.value["business_days"] == 2


def test_holiday_coverage_extends_well_past_today() -> None:
    # A hand-written holiday table would carry a built-in expiry date. This
    # fails a year before coverage would ever lapse, so such a deadline cannot
    # arrive unnoticed.
    assert coverage_horizon_years() >= 5, (
        "holiday coverage is within a year of lapsing — this server is about "
        "to start erroring in production"
    )


def test_a_far_future_date_still_answers() -> None:
    far = date(datetime.now(UTC).year + 5, 6, 15).isoformat()
    out = invoke("is_business_day", {"date": far, "country": "US"})
    assert out.is_error is False
