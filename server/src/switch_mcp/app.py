"""Shared MCP application object, client accessor, and tool-group gating.

Split out of server.py so the tool modules can import it without importing each
other, and so which groups are registered is decided in one place.

Why gate at all: this server exposes ~93 tools. Most MCP clients degrade well
before that — the model spends its attention picking from a menu instead of
doing the task, and the low-level debugger and cheat tools are irrelevant noise
for the common case of "look at the screen and press a button". Groups let a
session expose the ~30 tools it actually needs.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Awaitable, Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError

from .clients.base import SwitchClient
from .clients.factory import make_client

mcp = MCPServer("switch")

_client: SwitchClient | None = None


def client() -> SwitchClient:
    global _client
    if _client is None:
        _client = make_client()
    return _client


# --- tool groups --------------------------------------------------------------

# Group names, in rough order of how often a session needs them.
ALL_GROUPS = ("core", "fs", "apps", "system", "debug", "cheat", "hardware")

# What a session gets when SWITCH_MCP_TOOLS is unset. Deliberately excludes the
# deep-tier groups: they are powerful but narrow, and a session that needs them
# knows it and can ask.
DEFAULT_GROUPS = ("core", "fs", "apps", "system")


def enabled_groups() -> tuple[str, ...]:
    """Groups to register, from SWITCH_MCP_TOOLS.

    Accepts a comma-separated list, or "all". Unknown names are ignored rather
    than fatal — a typo should not leave the server with no tools at all.
    """
    raw = os.environ.get("SWITCH_MCP_TOOLS", "").strip().lower()
    if not raw:
        return DEFAULT_GROUPS
    if raw == "all":
        return ALL_GROUPS
    picked = tuple(g for g in (x.strip() for x in raw.split(",")) if g in ALL_GROUPS)
    return picked or DEFAULT_GROUPS


def _told_to_the_model(fn: Callable[..., Awaitable], error: type[Exception]) -> Callable[..., Awaitable]:
    """Pass the text of every failure on to the model.

    mcp 2 only does that for its own error classes, and hides the text of all
    others. Here the text says what to do next, and a destructive tool hands
    out its confirmation token in it.
    """

    @functools.wraps(fn)
    async def told(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except Exception as err:
            raise error(str(err)) from err

    return told


def resource(uri: str, mime_type: str):
    """Register a resource. Used exactly like `@mcp.resource()`."""
    return lambda fn: mcp.resource(uri, mime_type=mime_type)(_told_to_the_model(fn, ResourceError))


def tool(group: str):
    """Register an MCP tool, but only if its group is enabled.

    Used exactly like `@mcp.tool()`. When the group is off the function is left
    undecorated and simply never reaches the client, so there is no cost beyond
    the import.
    """

    def decorate(fn):
        if group in enabled_groups():
            return mcp.tool()(_told_to_the_model(fn, ToolError))
        return fn

    return decorate


def addr(a) -> int:
    """Accept an address as an int, a decimal string, or '0x...'."""
    if isinstance(a, int):
        return a
    return int(a, 16) if str(a).lower().startswith("0x") else int(a)
