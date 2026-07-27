"""Recurrence-rule parsing at the pure computation seam.

A bounded subset of RFC 5545 RRULEs: FREQ in DAILY/WEEKLY/MONTHLY/YEARLY
with INTERVAL, COUNT, UNTIL, BYDAY, BYMONTHDAY, and BYMONTH. Occurrences begin
at the caller's `start` (the first matching day at or after it); nothing is
ever scheduled, persisted, or executed."""

import pytest

from business_days_mcp import invoke

VALID_RULES = [
    "FREQ=DAILY",
    "RRULE:FREQ=DAILY",
    "freq=daily",
    "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE",
    "FREQ=MONTHLY;BYDAY=-1FR",
    "FREQ=MONTHLY;BYMONTHDAY=15",
    "FREQ=YEARLY;BYMONTH=7;BYMONTHDAY=26",
    "FREQ=DAILY;COUNT=10",
    "FREQ=DAILY;UNTIL=2026-12-31",
    "FREQ=DAILY;UNTIL=20261231T000000Z",
]

INVALID_RULES = [
    "",
    "COUNT=5",
    "FREQ=SECONDLY",
    "FREQ=HOURLY",
    "FREQ=DAILY;COUNT=5;UNTIL=20261231",
    "FREQ=DAILY;INTERVAL=0",
    "FREQ=DAILY;BOGUS=1",
    "FREQ=DAILY;COUNT=0",
    "FREQ=DAILY;UNTIL=nonsense",
    "FREQ=DAILY;;COUNT=2",
    "FREQ=DAILY;FREQ=WEEKLY",
    "FREQ=MONTHLY;BYMONTHDAY=0",
    "FREQ=MONTHLY;BYMONTHDAY=32",
    "FREQ=WEEKLY;BYDAY=XX",
    "FREQ=MONTHLY;BYDAY=6MO",
    "FREQ=WEEKLY;BYDAY=2MO",  # ordinals only mean something monthly or yearly
    "FREQ=YEARLY;BYDAY=MO",  # yearly BYDAY needs BYMONTH to be bounded
    "FREQ=MONTHLY;BYDAY=MO;BYMONTHDAY=1",  # combination not supported
]


@pytest.mark.parametrize("rule", VALID_RULES)
def test_valid_rules_validate(rule: str) -> None:
    out = invoke("validate_recurrence_rule", {"rule": rule})
    assert out.is_error is False
    assert out.value["valid"] is True


@pytest.mark.parametrize("rule", INVALID_RULES)
def test_invalid_rules_report_a_problem(rule: str) -> None:
    out = invoke("validate_recurrence_rule", {"rule": rule})
    assert out.is_error is False, "an invalid rule is an answer, not an error"
    assert out.value["valid"] is False
    assert out.value["problem"]


def test_problem_messages_never_echo_the_rule() -> None:
    out = invoke("validate_recurrence_rule", {"rule": "FREQ=BANANA"})
    assert "BANANA" not in out.value["problem"]


def test_duplicate_part_message_never_echoes_the_part_name() -> None:
    out = invoke("validate_recurrence_rule", {"rule": "INJECTED TEXT=1;INJECTED TEXT=2"})
    assert out.value["valid"] is False
    assert "INJECTED" not in out.value["problem"]


EXPLANATIONS = [
    ("FREQ=DAILY", "Every day."),
    ("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE", "Every 2 weeks on Monday and Wednesday."),
    (
        "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        "Every week on Monday, Tuesday, Wednesday, Thursday and Friday.",
    ),
    ("FREQ=MONTHLY;BYDAY=-1FR", "Every month on the last Friday."),
    ("FREQ=MONTHLY;BYDAY=2TU", "Every month on the 2nd Tuesday."),
    ("FREQ=MONTHLY;BYMONTHDAY=15", "Every month on day 15."),
    ("FREQ=YEARLY;BYMONTH=7;BYMONTHDAY=26", "Every year in July on day 26."),
    ("FREQ=DAILY;COUNT=10", "Every day, 10 times in total."),
    ("FREQ=DAILY;UNTIL=2026-12-31", "Every day, until 2026-12-31."),
]


@pytest.mark.parametrize(("rule", "expected"), EXPLANATIONS)
def test_explanations(rule: str, expected: str) -> None:
    out = invoke("explain_recurrence_rule", {"rule": rule})
    assert out.is_error is False
    assert out.value["explanation"] == expected


def test_explaining_an_invalid_rule_is_an_error_outcome() -> None:
    out = invoke("explain_recurrence_rule", {"rule": "FREQ=SECONDLY"})
    assert out.is_error is True
    assert isinstance(out.value, str) and out.value


# (rule, start, count, expected occurrences)
OCCURRENCE_CASES = [
    # start (a Monday) matches, so it is the first occurrence.
    (
        "FREQ=WEEKLY;BYDAY=MO,WE",
        "2026-07-27T09:00",
        4,
        [
            "2026-07-27T09:00:00",
            "2026-07-29T09:00:00",
            "2026-08-03T09:00:00",
            "2026-08-05T09:00:00",
        ],
    ),
    # INTERVAL anchors to the week containing the start.
    (
        "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO",
        "2026-07-27T09:00",
        3,
        ["2026-07-27T09:00:00", "2026-08-10T09:00:00", "2026-08-24T09:00:00"],
    ),
    # start does not match; the first occurrence is the next matching day.
    (
        "FREQ=WEEKLY;BYDAY=FR",
        "2026-07-27T09:00",
        2,
        ["2026-07-31T09:00:00", "2026-08-07T09:00:00"],
    ),
    # months without the day are skipped, as in RFC 5545.
    (
        "FREQ=MONTHLY;BYMONTHDAY=31",
        "2026-01-31T12:00",
        4,
        [
            "2026-01-31T12:00:00",
            "2026-03-31T12:00:00",
            "2026-05-31T12:00:00",
            "2026-07-31T12:00:00",
        ],
    ),
    (
        "FREQ=MONTHLY",
        "2026-01-31T00:00",
        3,
        ["2026-01-31T00:00:00", "2026-03-31T00:00:00", "2026-05-31T00:00:00"],
    ),
    (
        "FREQ=MONTHLY;BYDAY=-1FR",
        "2026-07-26T09:00",
        2,
        ["2026-07-31T09:00:00", "2026-08-28T09:00:00"],
    ),
    (
        "FREQ=YEARLY",
        "2026-07-26T10:00",
        3,
        ["2026-07-26T10:00:00", "2027-07-26T10:00:00", "2028-07-26T10:00:00"],
    ),
]


@pytest.mark.parametrize(("rule", "start", "count", "expected"), OCCURRENCE_CASES)
def test_next_occurrences(rule: str, start: str, count: int, expected: list[str]) -> None:
    out = invoke("next_recurrence_occurrences", {"rule": rule, "start": start, "count": count})
    assert out.is_error is False
    assert out.value["occurrences"] == expected


def test_rule_count_ends_the_series() -> None:
    out = invoke(
        "next_recurrence_occurrences",
        {"rule": "FREQ=DAILY;COUNT=3", "start": "2026-07-27T08:00", "count": 10},
    )
    assert out.is_error is False
    assert out.value["occurrences"] == [
        "2026-07-27T08:00:00",
        "2026-07-28T08:00:00",
        "2026-07-29T08:00:00",
    ]
    # A series that genuinely ended is a complete answer, not a truncated one.
    assert "note" not in out.value


def test_until_is_inclusive_of_its_day() -> None:
    out = invoke(
        "next_recurrence_occurrences",
        {"rule": "FREQ=DAILY;UNTIL=2026-07-29", "start": "2026-07-27T08:00", "count": 10},
    )
    assert out.value["occurrences"] == [
        "2026-07-27T08:00:00",
        "2026-07-28T08:00:00",
        "2026-07-29T08:00:00",
    ]


def test_until_with_a_utc_offset_is_read_as_wall_clock() -> None:
    # An offset on UNTIL must not be able to crash expansion; it is read as
    # wall-clock, like every time in this server.
    out = invoke(
        "next_recurrence_occurrences",
        {
            "rule": "FREQ=DAILY;UNTIL=2026-07-28T09:00:00+02:00",
            "start": "2026-07-27T10:00",
            "count": 5,
        },
    )
    assert out.is_error is False
    assert out.value["occurrences"] == ["2026-07-27T10:00:00"]


def test_impossible_rule_returns_an_empty_answer_not_an_error() -> None:
    out = invoke(
        "next_recurrence_occurrences",
        {"rule": "FREQ=MONTHLY;BYMONTH=2;BYMONTHDAY=31", "start": "2026-07-26T00:00", "count": 3},
    )
    assert out.is_error is False
    assert out.value["occurrences"] == []
    assert out.value["note"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"start": "2026-07-26T00:00"},  # rule missing
        {"rule": 5, "start": "2026-07-26T00:00"},
        {"rule": "FREQ=DAILY"},  # start missing
        {"rule": "FREQ=DAILY", "start": "2026-07-26T00:00", "count": 0},
        {"rule": "FREQ=DAILY", "start": "2026-07-26T00:00", "count": 61},
        {"rule": "FREQ=SECONDLY", "start": "2026-07-26T00:00"},
    ],
)
def test_bad_arguments_are_typed_error_outcomes(arguments: dict) -> None:
    out = invoke("next_recurrence_occurrences", arguments)
    assert out.is_error is True
    assert isinstance(out.value, str) and out.value
