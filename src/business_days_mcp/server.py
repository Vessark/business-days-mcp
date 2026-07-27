"""The MCP server — a thin adapter over `invoke`.

Speaks MCP over stdio using the official Python SDK, which is the transport
every desktop MCP client expects. All the logic lives in the tool modules and
is tested directly; this file only translates.

Run it with `business-days-mcp`, or `python -m business_days_mcp.server`.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from business_days_mcp import invoke
from business_days_mcp.catalog import TOOLS

server: Server = Server("business-days-mcp")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name=tool["name"],
            description=tool["description"],
            inputSchema=tool["inputSchema"],
        )
        for tool in TOOLS
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any] | None) -> list[TextContent]:
    outcome = invoke(name, arguments or {})
    if outcome.is_error:
        # A readable refusal, not an exception: the model can correct itself
        # and try again, which a transport-level error would not allow.
        raise ValueError(str(outcome.value))
    text = (
        outcome.value
        if isinstance(outcome.value, str)
        else json.dumps(outcome.value, ensure_ascii=False)
    )
    return [TextContent(type="text", text=text)]


async def run() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    import asyncio

    asyncio.run(run())


if __name__ == "__main__":
    main()
