"""Business-day, SLA, cron and recurrence tools for MCP.

`invoke` is the one seam every tool sits behind. Its contract is deliberately
narrow, because this server is meant to be safe to run unattended and safe to
expose:

- **Deterministic.** Same arguments, same answer, always.
- **No network.** Nothing here fetches a URL, resolves a name, or checks
  reachability on a caller's behalf.
- **No stored caller data.** Nothing a caller sends is written anywhere.
- **No model calls.** The answers are computed, not generated.
- **Bounded.** Every argument that drives a loop is range-checked, so no caller
  can buy an expensive computation with a short request.
- **Never raises.** Whatever arrives — wrong type, missing key, nonsense —
  comes back as an error outcome the server renders as an ordinary result.
- **Never reflects.** No message echoes a caller-supplied value, so this server
  cannot be used to relay text into someone else's agent.

Tool families live in their own modules and register here; a family is plain
functions over parsed arguments, with no MCP knowledge at all — which is why
they are testable directly, and why the test suite is mostly tables.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from business_days_mcp import business_days, cron, recurrence
from business_days_mcp.result import Invalid, UtilityResult, invalid

__all__ = ["HANDLERS", "UtilityResult", "invoke"]

# tool name -> implementation
HANDLERS: dict[str, Callable[[Any], UtilityResult]] = {
    **business_days.HANDLERS,
    **cron.HANDLERS,
    **recurrence.HANDLERS,
}


def invoke(handler: str, arguments: Any) -> UtilityResult:
    """Run a tool. Never raises: an unknown name, bad arguments, or a bug
    inside a handler all become an error outcome, because one bad call must not
    be able to break the server.

    A successful result's `value` is always JSON-serialisable — serialisation is
    checked here, inside the guard, so a handler returning something exotic
    degrades to an error instead of failing in the transport layer."""
    fn = HANDLERS.get(handler)
    if fn is None:
        return invalid("This tool is not available.")
    try:
        outcome = fn(arguments)
        if not outcome.is_error and not isinstance(outcome.value, str):
            json.dumps(outcome.value, ensure_ascii=False)
        return outcome
    except Invalid as bad:
        return invalid(bad.message)
    except Exception:  # noqa: BLE001 — a handler bug must degrade, never crash
        return invalid("The request could not be processed.")
