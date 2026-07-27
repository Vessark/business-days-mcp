"""RFC 5545 recurrence rules (RRULE) — validate, explain, expand. Parsing only.

A bounded subset of RFC 5545 RRULEs: FREQ in DAILY/WEEKLY/MONTHLY/YEARLY with
INTERVAL, COUNT, UNTIL, BYDAY, BYMONTHDAY, and BYMONTH. Anything else —
sub-daily frequencies, BYSETPOS, WEEKLY ordinals, YEARLY BYDAY without BYMONTH
— is refused as unsupported rather than guessed at. Nothing here schedules,
persists, or executes anything.

Deliberate deviations from the RFC, chosen for a stateless calculator:

- The caller's `start` plays DTSTART's role, but the first occurrence is the
  first matching day AT OR AFTER `start` — the RFC's rule that DTSTART is
  always an occurrence even when it doesn't match the rule is not reproduced.
- COUNT counts the occurrences this tool returns, beginning with that first
  matching day.
- Weeks start on Monday (WKST is not accepted).

Expansion iterates periods (days, weeks, months, years), never scanning
minute-by-minute, and is bounded twice: the caller's count is capped and the
walk stops at a fixed horizon past the start.
"""

from __future__ import annotations

import calendar as _calendar
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from business_days_mcp import args
from business_days_mcp.result import Invalid, UtilityResult

MAX_RULE_CHARS = 400
MAX_OCCURRENCES = 60
DEFAULT_OCCURRENCES = 5
HORIZON_DAYS = 18300  # ~50 years
MAX_INTERVAL = 999
MAX_COUNT = 1000

_FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
_SUB_DAILY = ("SECONDLY", "MINUTELY", "HOURLY")
# RFC weekday codes in Python weekday() order (Monday = 0).
_WEEKDAY_CODES = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_WEEKDAY_DISPLAY = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTH_DISPLAY = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
_ORDINAL_DISPLAY = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}

_BYDAY_ITEM = re.compile(r"([+-]?\d)?(MO|TU|WE|TH|FR|SA|SU)")


@dataclass(frozen=True)
class Rule:
    freq: str
    interval: int = 1
    count: int | None = None
    until: date | None = None  # inclusive of its whole day
    until_time: time | None = None  # when UNTIL carried a time of day
    byday: tuple[tuple[int | None, int], ...] = ()  # (ordinal, python weekday)
    bymonthday: tuple[int, ...] = ()
    bymonth: tuple[int, ...] = ()


def _int_part(value: str, name: str, minimum: int, maximum: int) -> int:
    if not re.fullmatch(r"\d+", value):
        raise Invalid(f"{name} must be a whole number.")
    parsed = int(value)
    if not minimum <= parsed <= maximum:
        raise Invalid(f"{name} is out of range ({minimum}-{maximum}).")
    return parsed


def _parse_until(value: str) -> tuple[date, time | None]:
    # Both the RFC's basic format (20261231T000000Z) and extended ISO; a UTC
    # marker is tolerated and read as wall-clock, like every time here.
    text = value.upper().rstrip("Z")
    date_part, _, time_part = text.partition("T")
    try:
        day = date.fromisoformat(date_part)
        if not time_part:
            return day, None
        # An offset, like the Z, is read as wall-clock.
        return day, time.fromisoformat(time_part).replace(tzinfo=None)
    except ValueError:
        raise Invalid(
            "UNTIL is not a recognisable date, e.g. 20261231T000000Z or 2026-12-31."
        ) from None


def _parse_byday(value: str, freq: str, has_bymonth: bool) -> tuple[tuple[int | None, int], ...]:
    items: list[tuple[int | None, int]] = []
    for item in value.split(","):
        match = _BYDAY_ITEM.fullmatch(item)
        if match is None:
            raise Invalid("BYDAY entries must be weekday codes like MO, or ordinals like 2TU.")
        ordinal_text, code = match.groups()
        ordinal: int | None = None
        if ordinal_text is not None:
            ordinal = int(ordinal_text)
            if ordinal == 0 or abs(ordinal) > 5:
                raise Invalid("BYDAY ordinals must be between -5 and 5 and not zero.")
            if freq not in ("MONTHLY", "YEARLY"):
                raise Invalid("BYDAY ordinals are only supported with FREQ=MONTHLY or FREQ=YEARLY.")
        items.append((ordinal, _WEEKDAY_CODES.index(code)))
    if freq == "YEARLY" and not has_bymonth:
        raise Invalid("BYDAY with FREQ=YEARLY needs BYMONTH as well.")
    return tuple(items)


def parse(text: str) -> Rule:
    body = text.strip()
    if body.upper().startswith("RRULE:"):
        body = body[len("RRULE:") :]
    parts: dict[str, str] = {}
    for piece in body.split(";"):
        key, separator, value = piece.partition("=")
        key = key.strip().upper()
        if not separator or not key or not value:
            raise Invalid("A recurrence rule is KEY=VALUE parts separated by semicolons.")
        if key in parts:
            raise Invalid("A rule part appears more than once.")
        parts[key] = value.strip().upper()

    freq = parts.pop("FREQ", None)
    if freq is None:
        raise Invalid("FREQ is required, e.g. FREQ=WEEKLY.")
    if freq in _SUB_DAILY:
        raise Invalid("Sub-daily frequencies are not supported.")
    if freq not in _FREQUENCIES:
        raise Invalid("FREQ must be DAILY, WEEKLY, MONTHLY, or YEARLY.")

    interval = _int_part(parts.pop("INTERVAL", "1"), "INTERVAL", 1, MAX_INTERVAL)
    count = None
    if "COUNT" in parts:
        count = _int_part(parts.pop("COUNT"), "COUNT", 1, MAX_COUNT)
    until = until_time = None
    if "UNTIL" in parts:
        if count is not None:
            raise Invalid("COUNT and UNTIL cannot both be given.")
        until, until_time = _parse_until(parts.pop("UNTIL"))

    bymonth: tuple[int, ...] = ()
    if "BYMONTH" in parts:
        bymonth = tuple(
            sorted(_int_part(v, "BYMONTH", 1, 12) for v in parts.pop("BYMONTH").split(","))
        )
    bymonthday: tuple[int, ...] = ()
    if "BYMONTHDAY" in parts:
        values = []
        for v in parts.pop("BYMONTHDAY").split(","):
            if not re.fullmatch(r"[+-]?\d{1,2}", v) or int(v) == 0 or abs(int(v)) > 31:
                raise Invalid("BYMONTHDAY values must be between -31 and 31 and not zero.")
            values.append(int(v))
        bymonthday = tuple(values)
    byday: tuple[tuple[int | None, int], ...] = ()
    if "BYDAY" in parts:
        byday = _parse_byday(parts.pop("BYDAY"), freq, bool(bymonth))

    if byday and bymonthday:
        raise Invalid("BYDAY and BYMONTHDAY together are not supported.")
    if parts:
        raise Invalid("The rule uses a part this tool does not support.")
    return Rule(freq, interval, count, until, until_time, byday, bymonthday, bymonth)


# --- expansion ---


def _days_in_month(rule: Rule, year: int, month: int, default_day: int) -> list[int]:
    """The matching days of one month, resolved and sorted. An empty list means
    the month has no occurrence (a 31st in April, a 5th Friday that year)."""
    last = _calendar.monthrange(year, month)[1]
    if rule.bymonthday:
        days = {d if d > 0 else last + 1 + d for d in rule.bymonthday}
        return sorted(d for d in days if 1 <= d <= last)
    if rule.byday:
        days_set: set[int] = set()
        for ordinal, weekday in rule.byday:
            matching = [
                d for d in range(1, last + 1) if date(year, month, d).weekday() == weekday
            ]
            if ordinal is None:
                days_set.update(matching)
            elif 0 < ordinal <= len(matching):
                days_set.add(matching[ordinal - 1])
            elif ordinal < 0 and abs(ordinal) <= len(matching):
                days_set.add(matching[ordinal])
        return sorted(days_set)
    return [default_day] if default_day <= last else []


def _daily_days(rule: Rule, start: date, horizon: date) -> Iterator[date]:
    plain_weekdays = {w for o, w in rule.byday if o is None}
    day = start
    while day <= horizon:
        if (
            (not plain_weekdays or day.weekday() in plain_weekdays)
            and (not rule.bymonth or day.month in rule.bymonth)
            and (
                not rule.bymonthday
                or day.day in _days_in_month(rule, day.year, day.month, day.day)
            )
        ):
            yield day
        day += timedelta(days=rule.interval)


def _weekly_days(rule: Rule, start: date, horizon: date) -> Iterator[date]:
    weekdays = sorted({w for _, w in rule.byday}) or [start.weekday()]
    week = start - timedelta(days=start.weekday())  # Monday of the start's week
    while week <= horizon:
        for weekday in weekdays:
            day = week + timedelta(days=weekday)
            if day < start or day > horizon:
                continue
            if rule.bymonth and day.month not in rule.bymonth:
                continue
            yield day
        week += timedelta(days=7 * rule.interval)


def _monthly_days(rule: Rule, start: date, horizon: date) -> Iterator[date]:
    index = start.year * 12 + (start.month - 1)
    while True:
        year, month = divmod(index, 12)
        month += 1
        if date(year, month, 1) > horizon:
            return
        if not rule.bymonth or month in rule.bymonth:
            for day_number in _days_in_month(rule, year, month, start.day):
                day = date(year, month, day_number)
                if start <= day <= horizon:
                    yield day
        index += rule.interval


def _yearly_days(rule: Rule, start: date, horizon: date) -> Iterator[date]:
    months = rule.bymonth or (start.month,)
    year = start.year
    while year <= horizon.year:
        for month in months:
            for day_number in _days_in_month(rule, year, month, start.day):
                day = date(year, month, day_number)
                if start <= day <= horizon:
                    yield day
        year += rule.interval


_GENERATORS: dict[str, Callable[[Rule, date, date], Iterator[date]]] = {
    "DAILY": _daily_days,
    "WEEKLY": _weekly_days,
    "MONTHLY": _monthly_days,
    "YEARLY": _yearly_days,
}


@dataclass
class Expansion:
    occurrences: list[datetime] = field(default_factory=list)
    series_ended: bool = False  # COUNT or UNTIL finished the series


def occurrences(rule: Rule, start: datetime, want: int) -> tuple[Expansion, date]:
    """Up to `want` occurrences beginning with the first matching day at or
    after `start`, at `start`'s time of day."""
    horizon = start.date() + timedelta(days=HORIZON_DAYS)
    out = Expansion()
    for day in _GENERATORS[rule.freq](rule, start.date(), horizon):
        if rule.until is not None and day > rule.until:
            out.series_ended = True
            break
        moment = datetime.combine(day, start.time())
        if rule.until_time is not None and day == rule.until and moment.time() > rule.until_time:
            out.series_ended = True
            break
        out.occurrences.append(moment)
        if rule.count is not None and len(out.occurrences) == rule.count:
            out.series_ended = True
            break
        if len(out.occurrences) == want:
            break
    return out, horizon


# --- plain English ---


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _byday_phrase(byday: tuple[tuple[int | None, int], ...]) -> str:
    phrases = []
    for ordinal, weekday in sorted(byday, key=lambda item: (item[0] is not None, item[1])):
        name = _WEEKDAY_DISPLAY[weekday]
        if ordinal is None:
            phrases.append(name)
        elif ordinal == -1:
            phrases.append(f"the last {name}")
        elif ordinal < 0:
            phrases.append(f"the {_ORDINAL_DISPLAY[-ordinal]} from last {name}")
        else:
            phrases.append(f"the {_ORDINAL_DISPLAY[ordinal]} {name}")
    return _join(phrases)


def _bymonthday_phrase(bymonthday: tuple[int, ...]) -> str:
    phrases = []
    for value in sorted(bymonthday, key=lambda v: (v < 0, abs(v))):
        if value == -1:
            phrases.append("the last day")
        elif value < 0:
            phrases.append(f"day {-value} from the end")
        else:
            phrases.append(f"day {value}")
    return _join(phrases)


def explain(rule: Rule) -> str:
    singular, plural = {
        "DAILY": ("day", "days"),
        "WEEKLY": ("week", "weeks"),
        "MONTHLY": ("month", "months"),
        "YEARLY": ("year", "years"),
    }[rule.freq]
    sentence = f"every {singular}" if rule.interval == 1 else f"every {rule.interval} {plural}"
    if rule.bymonth:
        sentence += " in " + _join([_MONTH_DISPLAY[m - 1] for m in rule.bymonth])
    if rule.byday:
        sentence += " on " + _byday_phrase(rule.byday)
    elif rule.bymonthday:
        sentence += " on " + _bymonthday_phrase(rule.bymonthday)
    if rule.count is not None:
        sentence += f", {rule.count} times in total"
    if rule.until is not None:
        when = rule.until.isoformat()
        if rule.until_time is not None:
            when += "T" + rule.until_time.isoformat(timespec="seconds")
        sentence += f", until {when}"
    return sentence[0].upper() + sentence[1:] + "."


# --- handlers ---


def _rule(arguments: Any) -> Rule:
    a = args.mapping(arguments)
    return parse(args.required_text(a, "rule", max_chars=MAX_RULE_CHARS))


def validate_recurrence_rule(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    raw = a.get("rule")
    if not isinstance(raw, str):
        raise Invalid("'rule' is required and must be a string.")
    # Content problems — empty, too long, unparseable — are the answer this
    # tool exists to give, not a malformed request.
    try:
        if len(raw) > MAX_RULE_CHARS:
            raise Invalid(f"The rule is too long (limit {MAX_RULE_CHARS} characters).")
        parse(raw)
    except Invalid as bad:
        return UtilityResult(value={"valid": False, "problem": bad.message})
    return UtilityResult(value={"valid": True})


def explain_recurrence_rule(arguments: Any) -> UtilityResult:
    return UtilityResult(value={"explanation": explain(_rule(arguments))})


def next_recurrence_occurrences(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    rule = _rule(a)
    start = args.required_datetime(a, "start")
    want = args.optional_whole_number(
        a, "count", default=DEFAULT_OCCURRENCES, minimum=1, maximum=MAX_OCCURRENCES
    )
    expansion, horizon = occurrences(rule, start, want)
    value: dict[str, Any] = {
        "start": start.isoformat(),
        "count": want,
        "occurrences": [d.isoformat() for d in expansion.occurrences],
    }
    if len(expansion.occurrences) < want and not expansion.series_ended:
        value["note"] = (
            f"No further occurrences on or before {horizon.isoformat()}; "
            "the search stops there."
        )
    return UtilityResult(value=value)


HANDLERS: dict[str, Callable[[Any], UtilityResult]] = {
    "validate_recurrence_rule": validate_recurrence_rule,
    "explain_recurrence_rule": explain_recurrence_rule,
    "next_recurrence_occurrences": next_recurrence_occurrences,
}
