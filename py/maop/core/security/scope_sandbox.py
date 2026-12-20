"""OS-level sealed scope sandbox for read-only delegations (Linux).

The wrapper enters fresh user, mount, PID and network namespaces via
``unshare``. It exposes the (already read-only shadow) workdir at a private
path, remounts the root filesystem read-only, replaces /tmp with a small
tmpfs, and then executes the CLI. Writes to the workspace/root fail and there
is no network stack in the namespace.

This backend requires Linux ``unshare`` with unprivileged user namespaces.
Callers must fail closed when it is unavailable (the profile opt-in is
explicit; ``os_sandbox_unshare`` never silently falls back to the lighter
read-only shadow).

Known limits: filesystem *reads* outside the workspace remain possible, and
this does not hide the host's non-/run mount namespace. Treat it as one
defense layer, not a claim about a hostile root process.
"""

from __future__ import annotations

import contextlib
import shutil
import sys
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path


class SandboxUnavailableError(RuntimeError):
    """The requested OS-level sandbox cannot be constructed on this host."""


@dataclass(frozen=True)
class SealedScope:
    workdir: str


_ACTIVE: ContextVar[SealedScope | None] = ContextVar("maop_sealed_scope", default=None)


@contextlib.contextmanager
def sealed_scope(workdir: str) -> Iterator[None]:
    """Make driver calls in this async context use the OS sandbox."""
    token = _ACTIVE.set(SealedScope(workdir=workdir))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def active_sealed_scope() -> SealedScope | None:
    return _ACTIVE.get()


def sandbox_available() -> bool:
    return sys.platform.startswith("linux") and shutil.which("unshare") is not None


def _mount_parent(workdir: str) -> str | None:
    wd = Path(workdir).resolve()
    for candidate in ("/run", "/mnt", "/opt", "/srv", "/media"):
        try:
            root = Path(candidate).resolve()
        except OSError:  # silent-ok: platform-limitation — pathless platforms may not resolve /run
            continue
        if root.is_dir() and root != wd and root not in wd.parents:
            return str(root)
    return None


# This string is passed to the sandboxed shell via argv, not a host shell.
_SHELL_SCRIPT = (
    'mount --make-rprivate / && '
    'mount -t tmpfs tmpfs "$2" && '
    'mkdir -p "$2/workspace" && '
    'mount --bind "$1" "$2/workspace" && '
    'mount -o remount,bind,ro "$2/workspace" && '
    'mount -o remount,bind,ro / && '
    'mount -t tmpfs tmpfs /tmp && '
    'mkdir -p /tmp/home && export HOME=/tmp/home TMPDIR=/tmp && '
    'cd "$2/workspace" && shift 2 && exec "$@"'
)


def wrap_cli_command(argv: list[str], workdir: str) -> list[str]:
    """Wrap ``argv`` in the Linux namespace sandbox; fail closed if unavailable."""
    if not sys.platform.startswith("linux"):
        raise SandboxUnavailableError(
            "os_sandbox_unshare requires Linux user namespaces (this host is not Linux)"
        )
    unshare = shutil.which("unshare")
    if not unshare:
        raise SandboxUnavailableError(
            "os_sandbox_unshare requires the `unshare` binary from util-linux"
        )
    workdir_path = Path(workdir).resolve()
    if not workdir_path.is_dir():
        raise SandboxUnavailableError(f"sandbox workdir does not exist: {workdir}")
    mount_parent = _mount_parent(str(workdir_path))
    if mount_parent is None:
        raise SandboxUnavailableError(
            "could not find a mountpoint that does not contain the workdir"
        )
    return [
        unshare, "--user", "--map-root-user", "--mount", "--net", "--pid", "--fork",
        "--mount-proc", "sh", "-c", _SHELL_SCRIPT, "sh", str(workdir_path),
        mount_parent, *argv,
    ]


__all__ = [
    "SandboxUnavailableError",
    "SealedScope",
    "active_sealed_scope",
    "sandbox_available",
    "sealed_scope",
    "wrap_cli_command",
]
