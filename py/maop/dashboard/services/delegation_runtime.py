"""In-process registry of delegation requests currently executing.

The registry lets the cancel endpoint signal the asyncio task that owns the
delegation, so the driver's CancelledError path can terminate the CLI process
tree. A watcher also polls the shared delegation ledger every 0.25s: a cancel
issued by another worker flips the ledger row and the executing worker notices
it. This assumes workers share the same ledger database.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

_ACTIVE: dict[str, asyncio.Task[Any]] = {}


async def _watch_cancellation(delegation_id: str, ledger: Any, interval: float) -> None:
    """Poll the shared ledger for a cancel done by another worker.

    A local cancel endpoint signals the task directly (cancel_signal=true).
    In a multi-worker deployment another worker only flips the ledger to
    canceled; this watcher notices it and cancels the task that owns the CLI.
    """
    while True:
        await asyncio.sleep(interval)
        row = ledger.get(delegation_id)
        status = (row or {}).get("status")
        if status == "canceled":
            task = _ACTIVE.get(delegation_id)
            if task is not None and not task.done():
                task.cancel()
            return
        if status in {"completed", "failed"}:
            return


@asynccontextmanager
async def active_delegation(
    delegation_id: str, ledger: Any | None = None, *,
    poll_interval: float = 0.25,
) -> AsyncIterator[None]:
    """Register the task and (when given a ledger) watch for remote cancel."""
    task = asyncio.current_task()
    if task is not None:
        _ACTIVE[delegation_id] = task
    watcher = (
        asyncio.create_task(_watch_cancellation(delegation_id, ledger, poll_interval))
        if ledger is not None else None
    )
    try:
        yield
    finally:
        if watcher is not None:
            watcher.cancel()
            try:
                await watcher
            except asyncio.CancelledError:  # silent-ok: interrupt — the execution is ending
                pass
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
