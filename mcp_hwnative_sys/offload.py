"""Run blocking tool bodies off the MCP event loop.

FastMCP invokes synchronous tools directly on the event loop, so a slow
subprocess, network call, or filesystem walk blocks every other request —
including progress notifications and cancellation. Decorating a tool with
``@offload_blocking`` below ``@mcp.tool()`` keeps the schema/signature intact
(``functools.wraps`` preserves annotations, which FastMCP introspects) while
executing the body in a worker thread.
"""

from __future__ import annotations

import asyncio
import functools
from typing import Any, Callable

ToolCallable = Callable[..., Any]


def offload_blocking(fn: ToolCallable) -> ToolCallable:
    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(fn, *args, **kwargs)

    return wrapper
