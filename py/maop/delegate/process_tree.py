"""Process-group helpers for delegate drivers (timeout / cancellation cleanup)."""

from __future__ import annotations

import asyncio
import os
import signal
from typing import Any


def _spawn_group_kwargs() -> dict[str, bool]:
    """Put POSIX children in their own process group for tree termination.

    Windows uses ``taskkill /T`` by PID tree and needs no extra spawn kwarg.
    """
    return {"start_new_session": True} if os.name != "nt" else {}


async def _kill_process_tree(proc: Any) -> None:
    """Best-effort stop a subprocess tree without masking the original error."""
    if proc is None or proc.returncode is not None:
        return
    if os.name == "nt":
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/F", "/T", "/PID", str(proc.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=os.environ.copy(),
            )
            await killer.wait()
        except OSError:  # silent-ok: best-effort-cleanup — taskkill may fail; caller still kills/wait
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:  # silent-ok: best-effort-cleanup — process group may already be gone
            pass
    if proc.returncode is None:
        try:
            proc.kill()
        except OSError:  # silent-ok: best-effort-cleanup — process may already be reaped
            pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=10)
    except asyncio.TimeoutError:  # silent-ok: best-effort-cleanup — original error/timeout is re-raised by caller
        pass


__all__ = ["_kill_process_tree", "_spawn_group_kwargs"]
