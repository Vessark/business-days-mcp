"""Cron expressions — validate, explain, and compute occurrences. Parsing only.

An agent handed a cron expression can check it, get it explained in plain
English, and see the next N times it would fire. Nothing here schedules,
persists, or executes anything: no timers, no jobs, no stored state. If you
want something *run* on a schedule, this is not that tool, deliberately.

The dialect is classic five-field Vixie cron: `*`, lists, ranges, `*/step` and
`a-b/step`, month and weekday names, day-of-week 0-7 with both 0 and 7 meaning
Sunday, and the Vixie rule that a restricted day-of-month and a restricted
day-of-week match as OR — where, as in Vixie, a field beginning with `*` (even
`*/2`) counts as unrestricted. Steps require a range (`5/2` is rejected), and
ranges do not wrap.

Occurrence search walks days, not minutes, so a sparse expression (a leap day)
costs the same as a dense one. It is bounded twice: the caller's count is
capped, and the scan stops at a fixed horizon past the start.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from business_days_mcp import args
from business_days_mcp.result import Invalid, UtilityResult

MAX_EXPRESSION_CHARS = 120
MAX_OCCURRENCES = 60
DEFAULT_OCCURRENCES = 5
HORIZON_DAYS = 1830  # ~5 years; enough to cross any leap-year gap

FIVE_FIELDS = "minute, hour, day of month, month, and day of week"

_MONTH_NAMES = {
    name: i + 1
    for i, name in enumerate(
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    )
}
# Cron numbering: 0 (and 7) are Sunday.
_DOW_NAMES = {name: i for i, name in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])}

_MONTH_DISPLAY = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]  # fmt: skip
_DOW_DISPLAY = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


# One parsed comma-separated item, kept for explanation; the value sets below
# are what matching uses.
#   ("any",) | ("any_step", step, min, max) | ("value", v) | ("range", a, b)
#   | ("range_step", a, b, step)
Token = tuple[Any, ...]


@dataclass(frozen=True)
class _FieldSpec:
    name: str
    minimum: int
    maximum: int
    names: dict[str, int]


_SPECS = (
    _FieldSpec("minute", 0, 59, {}),
    _FieldSpec("hour", 0, 23, {}),
    _FieldSpec("day-of-month", 1, 31, {}),
    _FieldSpec("month", 1, 12, _MONTH_NAMES),
    _FieldSpec("day-of-week", 0, 7, _DOW_NAMES),
)


@dataclass(frozen=True)
class Cron:
    """A parsed expression: value sets for matching, tokens for explanation."""

    values: tuple[frozenset[int], ...]  # minute, hour, dom, month, dow (dow 0-6, 0=Sunday)
    tokens: tuple[tuple[Token, ...], ...]
    restricted: tuple[bool, ...]

    def matches_date(self, day: date) -> bool:
        _, _, dom, months, dow = self.values
        if day.month not in months:
            return False
        in_dom = day.day in dom
        in_dow = (day.weekday() + 1) % 7 in dow  # python Monday=0 -> cron Sunday=0
        _, _, dom_r, _, dow_r = self.restricted
        if dom_r and dow_r:
            return in_dom or in_dow  # the Vixie OR rule
        return in_dom and in_dow

    def times(self) -> list[tuple[int, int]]:
        return sorted((h, m) for h in self.values[1] for m in self.values[0])


def _atom(text: str, spec: _FieldSpec) -> int:
    named = spec.names.get(text.upper())
    if named is not None:
        return named
    if not re.fullmatch(r"\d{1,2}", text):
        raise Invalid(f"The {spec.name} field is malformed.")
    value = int(text)
    if not spec.minimum <= value <= spec.maximum:
        raise Invalid(
            f"The {spec.name} field has a value out of range ({spec.minimum}-{spec.maximum})."
        )
    return value


def _step(text: str, spec: _FieldSpec) -> int:
    if not re.fullmatch(r"\d{1,2}", text) or int(text) == 0:
        raise Invalid(f"The {spec.name} field has an invalid step.")
    return int(text)


def _parse_field(text: str, spec: _FieldSpec) -> tuple[frozenset[int], tuple[Token, ...], bool]:
    values: set[int] = set()
    tokens: list[Token] = []
    items = text.split(",")
    if "*" in items and len(items) > 1:
        raise Invalid(f"The {spec.name} field mixes '*' with other values.")
    for item in items:
        if not item:
            raise Invalid(f"The {spec.name} field has an empty list entry.")
        body, _, step_text = item.partition("/")
        step = _step(step_text, spec) if step_text or "/" in item else 1
        if body == "*":
            a, b = spec.minimum, spec.maximum
            tokens.append(("any_step", step, a, b) if step > 1 or step_text else ("any",))
        elif "-" in body:
            a_text, _, b_text = body.partition("-")
            if not a_text or not b_text:
                raise Invalid(f"The {spec.name} field has an incomplete range.")
            a, b = _atom(a_text, spec), _atom(b_text, spec)
            if a > b:
                raise Invalid(f"The {spec.name} field has a reversed range.")
            if step > 1:
                tokens.append(("range_step", a, b, step))
            else:
                tokens.append(("range", a, b))
        else:
            if step_text or "/" in item:
                raise Invalid(f"The {spec.name} field uses a step without a range.")
            a = b = _atom(body, spec)
            tokens.append(("value", a))
        values.update(range(a, b + 1, step))

    # Vixie treats a field that begins with '*' as a star even with a step, so
    # '*/2' in day-of-month does not trigger the dom/dow OR rule.
    restricted = not (len(tokens) == 1 and tokens[0][0] in ("any", "any_step"))
    if spec.name == "day-of-week":
        values = {v % 7 for v in values}
    return frozenset(values), tuple(tokens), restricted


def parse(expression: str) -> Cron:
    fields = expression.split()
    if len(fields) != 5:
        raise Invalid(f"A cron expression must have exactly five fields: {FIVE_FIELDS}.")
    parsed = [_parse_field(text, spec) for text, spec in zip(fields, _SPECS, strict=True)]
    return Cron(
        values=tuple(p[0] for p in parsed),
        tokens=tuple(p[1] for p in parsed),
        restricted=tuple(p[2] for p in parsed),
    )


# --- plain English ---


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _item_phrases(tokens: tuple[Token, ...], render: Callable[[int], str]) -> list[str]:
    phrases = []
    for token in tokens:
        if token[0] == "value":
            phrases.append(render(token[1]))
        elif token[0] == "range":
            phrases.append(f"{render(token[1])} through {render(token[2])}")
        elif token[0] == "range_step":
            phrases.append(f"every {token[3]} from {render(token[1])} through {render(token[2])}")
        else:  # any_step inside a list — rare; spelled out over its whole span
            phrases.append(f"every {token[1]} from {render(token[2])} through {render(token[3])}")
    return phrases


def _unit_phrase(tokens: tuple[Token, ...], singular: str, plural: str) -> str:
    """e.g. 'every minute', 'every 15 minutes', 'hour 9', 'hours 9 and 17',
    'every 2 hours from 9 through 17'."""
    if tokens == (("any",),):
        return f"every {singular}"
    if len(tokens) == 1 and tokens[0][0] == "any_step":
        return f"every {tokens[0][1]} {plural}"
    if len(tokens) == 1 and tokens[0][0] == "range_step":
        _, a, b, step = tokens[0]
        return f"every {step} {plural} from {a} through {b}"
    noun = singular if len(tokens) == 1 and tokens[0][0] == "value" else plural
    return f"{noun} {_join(_item_phrases(tokens, str))}"


def _mentioned(tokens: tuple[Token, ...]) -> bool:
    return tokens != (("any",),)


def explain(cron: Cron) -> str:
    minute_t, hour_t, dom_t, month_t, dow_t = cron.tokens
    _, _, dom_r, _, dow_r = cron.restricted

    single_minute = len(minute_t) == 1 and minute_t[0][0] == "value"
    single_hour = len(hour_t) == 1 and hour_t[0][0] == "value"
    if single_minute and single_hour:
        time_part = f"at {hour_t[0][1]:02d}:{minute_t[0][1]:02d}"
    else:
        time_part = _unit_phrase(minute_t, "minute", "minutes")
        if time_part[:5] != "every":
            time_part = "at " + time_part
        if hour_t != (("any",),):
            time_part += " past " + _unit_phrase(hour_t, "hour", "hours")

    parts = [time_part]

    dom_part = None
    if _mentioned(dom_t):
        if len(dom_t) == 1 and dom_t[0][0] == "any_step":
            dom_part = f"every {dom_t[0][1]} days of the month"
        else:
            noun = "day" if len(dom_t) == 1 and dom_t[0][0] == "value" else "days"
            dom_part = f"on {noun} {_join(_item_phrases(dom_t, str))} of the month"
    dow_part = None
    if _mentioned(dow_t):

        def render_dow(v: int) -> str:
            return _DOW_DISPLAY[v % 7]

        if len(dow_t) == 1 and dow_t[0][0] == "any_step":
            dow_part = f"every {dow_t[0][1]} days of the week"
        else:
            dow_part = f"on {_join(_item_phrases(dow_t, render_dow))}"
    if dom_part and dow_part and dom_r and dow_r:
        parts.append(f"{dom_part} or {dow_part}")  # the Vixie OR rule, spelled out
    else:
        parts.extend(p for p in (dom_part, dow_part) if p)

    if _mentioned(month_t):

        def render_month(v: int) -> str:
            return _MONTH_DISPLAY[v - 1]

        if len(month_t) == 1 and month_t[0][0] == "any_step":
            parts.append(f"every {month_t[0][1]} months")
        else:
            parts.append(f"in {_join(_item_phrases(month_t, render_month))}")

    sentence = ", ".join(parts) + "."
    return sentence[0].upper() + sentence[1:]


# --- occurrences ---


def occurrences(cron: Cron, start: datetime, count: int) -> tuple[list[datetime], date]:
    """The next `count` occurrences strictly after `start`, and the date the
    search stopped at. Walks days and applies the precomputed times, so cost is
    bounded by the horizon regardless of how sparse the expression is."""
    times = cron.times()
    horizon = start.date() + timedelta(days=HORIZON_DAYS)
    found: list[datetime] = []
    day = start.date()
    while day <= horizon and len(found) < count:
        if cron.matches_date(day):
            for hour, minute in times:
                candidate = datetime.combine(day, time(hour, minute))
                if candidate > start:
                    found.append(candidate)
                    if len(found) == count:
                        break
        day += timedelta(days=1)
    return found, horizon


# --- handlers ---


def _expression(arguments: Any) -> Cron:
    a = args.mapping(arguments)
    return parse(args.required_text(a, "expression", max_chars=MAX_EXPRESSION_CHARS))


def validate_cron_expression(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    raw = a.get("expression")
    if not isinstance(raw, str):
        raise Invalid("'expression' is required and must be a string.")
    # Content problems — empty, too long, unparseable — are the answer this
    # tool exists to give, not a malformed request.
    try:
        if len(raw) > MAX_EXPRESSION_CHARS:
            raise Invalid(f"The expression is too long (limit {MAX_EXPRESSION_CHARS} characters).")
        parse(raw.strip())
    except Invalid as bad:
        return UtilityResult(value={"valid": False, "problem": bad.message})
    return UtilityResult(value={"valid": True})


def explain_cron_expression(arguments: Any) -> UtilityResult:
    return UtilityResult(value={"explanation": explain(_expression(arguments))})


def next_cron_occurrences(arguments: Any) -> UtilityResult:
    a = args.mapping(arguments)
    cron = _expression(a)
    start = args.required_datetime(a, "start")
    count = args.optional_whole_number(
        a, "count", default=DEFAULT_OCCURRENCES, minimum=1, maximum=MAX_OCCURRENCES
    )
    found, horizon = occurrences(cron, start, count)
    value: dict[str, Any] = {
        "start": start.isoformat(),
        "count": count,
        "occurrences": [d.isoformat() for d in found],
    }
    if len(found) < count:
        value["note"] = (
            f"No further occurrences on or before {horizon.isoformat()}; "
            "the search stops there."
        )
    return UtilityResult(value=value)


HANDLERS: dict[str, Callable[[Any], UtilityResult]] = {
    "validate_cron_expression": validate_cron_expression,
    "explain_cron_expression": explain_cron_expression,
    "next_cron_occurrences": next_cron_occurrences,
}
