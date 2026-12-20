"""In-process registry of delegation requests currently executing.

The registry lets the cancel endpoint signal the asyncio task that owns the
delegation, so the driver's CancelledError path can terminate the CLI process
tree. It is process-local: in a multi-worker deployment another worker cannot
signal this task; that needs a distributed cancellation mechanism and remains
a separate gap.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

_ACTIVE: dict[str, asyncio.Task[Any]] = {}


@asynccontextmanager
async def active_delegation(delegation_id: str) -> AsyncIterator[None]:
    """Register the current asyncio task for the duration of an execution."""
    task = asyncio.current_task()
    if task is not None:
        _ACTIVE[delegation_id] = task
    try:
        yield
    finally:
        if task is not None and _ACTIVE.get(delegation_id) is task:
            _ACTIVE.pop(delegation_id, None)


def request_cancel(delegation_id: str) -> bool:
    """Cancel the local task executing ``delegation_id``; True if one was found."""
    task = _ACTIVE.get(delegation_id)
    if task is None or task.done():
        return False
    task.cancel()
    return True


__all__ = ["active_delegation", "request_cancel"]
