"""stdio proxy for clients that launch a local command.

Forwards the session to the studio that is already running. This command
does not start a second PasteIt.
"""

from __future__ import annotations

import os

import anyio

DEFAULT_URL = "http://127.0.0.1:8000/mcp"


def studio_url() -> str:
    """Where the running studio publishes MCP. Override for a non-default port."""
    return os.environ.get("PASTEIT_MCP_URL", DEFAULT_URL)


async def bridge(stdio_read, stdio_write, http_read, http_write) -> None:
    """Copy MCP messages both ways until either side closes."""
    async with anyio.create_task_group() as group:
        group.start_soon(_pump, stdio_read, http_write)
        group.start_soon(_pump, http_read, stdio_write)


async def _pump(source, dest) -> None:
    async for message in source:
        if isinstance(message, Exception):
            continue
        await dest.send(message)


async def run(url: str | None = None) -> None:
    from mcp.client.streamable_http import streamable_http_client
    from mcp.server.stdio import stdio_server

    target = url or studio_url()
    async with stdio_server() as (stdio_read, stdio_write):
        async with streamable_http_client(target) as (http_read, http_write):
            await bridge(stdio_read, stdio_write, http_read, http_write)


def main() -> None:
    anyio.run(run)
