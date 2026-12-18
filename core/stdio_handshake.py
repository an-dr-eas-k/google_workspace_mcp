"""Serve stdio connections in the initialize-handshake protocol era only.

The MCP SDK lets the first request of a connection decide its protocol era,
once. A client that opens with a 2026-07-28 ``server/discover`` probe and then
falls back to ``initialize`` on the same connection (the GitHub Copilot runtime
does) gets ``-32022`` for that fallback, so the server shows up as failed.

Driving the connection with the SDK's handshake-only ``serve_loop`` answers the
probe with "method not found", which is the signal such a client needs to fall
back. This is opt-in (``WORKSPACE_MCP_STDIO_HANDSHAKE_ONLY``), applies to one
server instance, and leaves the streamable HTTP transport untouched. It can go
once the client or the SDK handles the fallback.
"""

from collections.abc import Mapping
from typing import Any

from fastmcp import FastMCP
from mcp.server.models import InitializationOptions
from mcp.server.runner import serve_loop

ENV_VAR = "WORKSPACE_MCP_STDIO_HANDSHAKE_ONLY"

_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}


def stdio_handshake_only_from_env(environ: Mapping[str, str]) -> bool:
    """Read the opt-in flag; an unrecognised value is an error, not a default."""
    value = environ.get(ENV_VAR, "").strip().lower()
    if not value or value in _FALSE:
        return False
    if value in _TRUE:
        return True
    raise ValueError(value)


def restrict_stdio_to_handshake(server: FastMCP) -> None:
    """Make ``server`` serve its stdio connection in the handshake era only."""
    low_level = server._mcp_server

    async def run(
        read_stream: Any,
        write_stream: Any,
        initialization_options: InitializationOptions,
        raise_exceptions: bool = False,
    ) -> None:
        async with low_level.lifespan(low_level) as lifespan_state:
            await serve_loop(
                low_level,
                read_stream,
                write_stream,
                lifespan_state=lifespan_state,
                init_options=initialization_options,
                raise_exceptions=raise_exceptions,
            )

    low_level.run = run
