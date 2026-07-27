"""The outcome type every tool returns, and the error it raises.

Separate from the package root so parsers, calendars, and handler families can
all depend on it without importing each other.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class UtilityResult:
    """The outcome of a tool call. `value` is a JSON-serialisable answer
    when `is_error` is False, and a caller-facing message when it is True."""

    value: Any
    is_error: bool = False


class Invalid(Exception):
    """Raised anywhere below `invoke` to reject a request with a readable
    reason. `invoke` turns it into an error outcome, so it never escapes the
    package — a tool must not be able to break a response.

    Messages must never echo caller-supplied values: a server that reflected
    its input would let anyone relay content into someone else's agent.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def invalid(message: str) -> UtilityResult:
    return UtilityResult(value=message, is_error=True)
