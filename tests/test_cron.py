"""Cron parsing at the pure computation seam.

Table-driven over valid, invalid, and pathological expressions — parsing,
plain-English explanation, and bounded next-occurrence computation. Nothing is
ever scheduled or executed; the tests assert returned values only."""

import pytest

from business_days_mcp import invoke

VALID_EXPRESSIONS = [
    "* * * * *",
    "*/15 * * * *",
    "30 9 * * mon-fri",
    "0 9,17 * * *",
    "0 9-17/2 * * *",
    "0 0 * * 7",
    "59 23 31 12 SAT",
    "0 0 1,15 * *",
]

INVALID_EXPRESSIONS = [
    "",
    "* * * *",
    "* * * * * *",
    "60 * * * *",
    "* 24 * * *",
    "* * 0 * *",
    "* * 32 * *",
    "* * * 13 *",
    "* * * * 8",
    "*/0 * * * *",
    "5-1 * * * *",
    "1,,2 * * * *",
    "banana * * * *",
    "5/2 * * * *",
    "* * * * MON-",
    "0 0 * * " + ",".join(["1"] * 100),  # over the length cap
]


@pytest.mark.parametrize("expression", VALID_EXPRESSIONS)
def test_valid_expressions_validate(expression: str) -> None:
    out = invoke("validate_cron_expression", {"expression": expression})
    assert out.is_error is False
    assert out.value["valid"] is True


@pytest.mark.parametrize("expression", INVALID_EXPRESSIONS)
def test_invalid_expressions_report_a_problem(expression: str) -> None:
    out = invoke("validate_cron_expression", {"expression": expression})
    assert out.is_error is False, "an invalid expression is an answer, not an error"
    assert out.value["valid"] is False
    assert out.value["problem"]


def test_problem_messages_never_echo_the_expression() -> None:
    out = invoke("validate_cron_expression", {"expression": "banana * * * *"})
    assert "banana" not in out.value["problem"]


EXPLANATIONS = [
    ("* * * * *", "Every minute."),
    ("*/15 * * * *", "Every 15 minutes."),
    ("0 0 */2 * *", "At 00:00, every 2 days of the month."),
    ("30 9 * * 1-5", "At 09:30, on Monday through Friday."),
    ("30 * * * *", "At minute 30."),
    ("0 9,17 * * *", "At minute 0 past hours 9 and 17."),
    ("0 9-17/2 * * *", "At minute 0 past every 2 hours from 9 through 17."),
    ("0 0 1 1 *", "At 00:00, on day 1 of the month, in January."),
    ("0 0 13 * 5", "At 00:00, on day 13 of the month or on Friday."),
    ("0 0 * * 7", "At 00:00, on Sunday."),
]


@pytest.mark.parametrize(("expression", "expected"), EXPLANATIONS)
def test_explanations(expression: str, expected: str) -> None:
    out = invoke("explain_cron_expression", {"expression": expression})
    assert out.is_error is False
    assert out.value["explanation"] == expected


def test_step_inside_a_list_is_explained_not_crashed() -> None:
    out = invoke("explain_cron_expression", {"expression": "*/2,5 0 * * *"})
    assert out.is_error is False
    assert out.value["explanation"]


def test_explaining_an_invalid_expression_is_an_error_outcome() -> None:
    out = invoke("explain_cron_expression", {"expression": "not cron"})
    assert out.is_error is True
    assert isinstance(out.value, str) and out.value


# (expression, start, count, expected occurrences)
OCCURRENCE_CASES = [
    (
        "0 9 * * MON",
        "2026-07-26T00:00",
        3,
        ["2026-07-27T09:00:00", "2026-08-03T09:00:00", "2026-08-10T09:00:00"],
    ),
    (
        "*/15 * * * *",
        "2026-07-27T09:05",
        3,
        ["2026-07-27T09:15:00", "2026-07-27T09:30:00", "2026-07-27T09:45:00"],
    ),
    # Vixie OR: restricted day-of-month OR restricted day-of-week.
    (
        "0 0 13 * 5",
        "2026-07-26T00:00",
        4,
        [
            "2026-07-31T00:00:00",
            "2026-08-07T00:00:00",
            "2026-08-13T00:00:00",
            "2026-08-14T00:00:00",
        ],
    ),
    (
        "0 12 1 1 *",
        "2026-07-26T00:00",
        2,
        ["2027-01-01T12:00:00", "2028-01-01T12:00:00"],
    ),
    # As in Vixie, '*/2' in day-of-month is a star: it does not trigger the
    # dom/dow OR rule, so this is Mondays that fall on odd days, not
    # every-other-day-or-Monday.
    (
        "0 0 */2 * 1",
        "2026-07-26T00:00",
        2,
        ["2026-07-27T00:00:00", "2026-08-03T00:00:00"],
    ),
]


@pytest.mark.parametrize(("expression", "start", "count", "expected"), OCCURRENCE_CASES)
def test_next_occurrences(expression: str, start: str, count: int, expected: list[str]) -> None:
    out = invoke(
        "next_cron_occurrences", {"expression": expression, "start": start, "count": count}
    )
    assert out.is_error is False
    assert out.value["occurrences"] == expected


def test_occurrences_are_strictly_after_the_start() -> None:
    out = invoke(
        "next_cron_occurrences",
        {"expression": "0 9 * * *", "start": "2026-07-27T09:00", "count": 1},
    )
    assert out.value["occurrences"] == ["2026-07-28T09:00:00"]


def test_count_defaults_to_five() -> None:
    out = invoke("next_cron_occurrences", {"expression": "0 0 * * *", "start": "2026-07-26T00:00"})
    assert out.is_error is False
    assert len(out.value["occurrences"]) == 5


def test_sparse_expression_crosses_years_within_the_horizon() -> None:
    # Leap day exists only every fourth year; the five-year search horizon
    # yields exactly one occurrence and says where the search stopped.
    out = invoke(
        "next_cron_occurrences",
        {"expression": "0 0 29 2 *", "start": "2026-07-26T00:00", "count": 2},
    )
    assert out.is_error is False
    assert out.value["occurrences"] == ["2028-02-29T00:00:00"]
    assert out.value["note"]


def test_impossible_date_returns_an_empty_answer_not_an_error() -> None:
    out = invoke(
        "next_cron_occurrences",
        {"expression": "0 0 30 2 *", "start": "2026-07-26T00:00", "count": 3},
    )
    assert out.is_error is False
    assert out.value["occurrences"] == []
    assert out.value["note"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"start": "2026-07-26T00:00"},  # expression missing
        {"expression": 5, "start": "2026-07-26T00:00"},
        {"expression": "0 0 * * *"},  # start missing
        {"expression": "0 0 * * *", "start": "2026-07-26"},  # date without a time
        {"expression": "0 0 * * *", "start": "2026-07-26T00:00", "count": 0},
        {"expression": "0 0 * * *", "start": "2026-07-26T00:00", "count": 61},
        {"expression": "0 0 * * *", "start": "2026-07-26T00:00", "count": "5"},
        {"expression": "not cron", "start": "2026-07-26T00:00"},
    ],
)
def test_bad_arguments_are_typed_error_outcomes(arguments: dict) -> None:
    out = invoke("next_cron_occurrences", arguments)
    assert out.is_error is True
    assert isinstance(out.value, str) and out.value
