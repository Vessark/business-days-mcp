"""The `invoke` seam's guarantees, which every tool inherits.

The load-bearing property is that `invoke` NEVER raises. Whatever a caller
sends — wrong type, missing key, nonsense string — comes back as an error
outcome the server can render, because one bad call must not break the server.
"""

import builtins
import json
import socket
from typing import Any

import pytest

from business_days_mcp import HANDLERS, UtilityResult, invoke
from business_days_mcp.catalog import TOOLS

# One known-good call per tool; the coverage test below keeps this complete.
REPRESENTATIVE: dict[str, dict[str, Any]] = {
    "is_business_day": {"date": "2026-07-27", "country": "US"},
    "next_business_day": {"date": "2026-07-24", "country": "GB", "subdivision": "SCT"},
    "previous_business_day": {"date": "2026-07-27"},
    "add_business_days": {"date": "2026-07-27", "days": 10},
    "business_days_between": {"start_date": "2026-07-01", "end_date": "2026-07-31"},
    "first_business_day_of_month": {"year": 2026, "month": 8},
    "last_business_day_of_month": {"year": 2026, "month": 8},
    "sla_due_time": {"start": "2026-07-27T16:00", "business_hours": 8},
    "validate_cron_expression": {"expression": "30 9 * * MON-FRI"},
    "explain_cron_expression": {"expression": "0 9,17 * * 1-5"},
    "next_cron_occurrences": {"expression": "0 9 * * MON", "start": "2026-07-27T00:00"},
    "validate_recurrence_rule": {"rule": "FREQ=WEEKLY;BYDAY=MO,WE"},
    "explain_recurrence_rule": {"rule": "FREQ=MONTHLY;BYDAY=-1FR"},
    "next_recurrence_occurrences": {"rule": "FREQ=DAILY;COUNT=3", "start": "2026-07-27T09:00"},
}

_MARKER = "zqx1injected7token"


def test_catalog_and_handlers_agree() -> None:
    # A tool listed but not implemented would answer "not available" forever;
    # a tool implemented but not listed is invisible.
    assert {t["name"] for t in TOOLS} == set(HANDLERS)


def test_every_tool_has_a_representative_call() -> None:
    assert set(REPRESENTATIVE) == set(HANDLERS)


def test_unknown_tool_is_an_error_not_an_exception() -> None:
    out = invoke("no_such_tool", {})
    assert out.is_error is True


@pytest.mark.parametrize("name", sorted(REPRESENTATIVE))
def test_representative_calls_succeed_and_serialise(name: str) -> None:
    out = invoke(name, REPRESENTATIVE[name])
    assert out.is_error is False
    assert json.loads(json.dumps(out.value)) == out.value


def test_every_tool_survives_junk_arguments() -> None:
    for name in HANDLERS:
        for junk in (None, {}, "x", [1, 2], {"unexpected": object()}):
            out = invoke(name, junk)
            assert isinstance(out, UtilityResult)
            if out.is_error:
                assert isinstance(out.value, str) and out.value


@pytest.mark.parametrize("name", sorted(REPRESENTATIVE))
def test_input_is_never_reflected_back(name: str) -> None:
    # An error message that echoed its input would let this server relay text
    # into someone else's agent.
    for field in REPRESENTATIVE[name]:
        out = invoke(name, {**REPRESENTATIVE[name], field: _MARKER})
        blob = out.value if isinstance(out.value, str) else json.dumps(out.value)
        assert _MARKER not in blob, f"{name} reflected {field!r}"


def test_no_network_access(monkeypatch) -> None:
    attempts: list[str] = []

    def deny(label: str):
        def _denied(*args: Any, **kwargs: Any) -> Any:
            attempts.append(label)
            raise OSError("this server does not use the network")

        return _denied

    monkeypatch.setattr(socket, "getaddrinfo", deny("getaddrinfo"))
    monkeypatch.setattr(socket, "create_connection", deny("create_connection"))
    monkeypatch.setattr(socket.socket, "connect", deny("connect"))

    for name, arguments in REPRESENTATIVE.items():
        assert invoke(name, arguments).is_error is False, name
    assert attempts == []


def test_nothing_is_written(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    writes: list[str] = []
    real_open = builtins.open

    def spy(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if any(flag in mode for flag in "wax+"):
            writes.append(str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    for name, arguments in REPRESENTATIVE.items():
        assert invoke(name, arguments).is_error is False, name
    assert writes == []
    assert list(tmp_path.iterdir()) == []
