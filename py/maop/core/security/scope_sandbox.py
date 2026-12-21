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
import os
import platform
import re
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


def is_wsl_environment() -> bool:
    """True when the current Linux kernel is running under Windows Subsystem for Linux."""
    return bool(
        os.environ.get("WSL_DISTRO_NAME")
        or os.environ.get("WSL_INTEROP")
        or "microsoft" in platform.release().lower()
    )


def _is_windows_interop_command(cli: str) -> bool:
    """Detect a CLI entrypoint that relies on WSL Windows drive/interop launching."""
    resolved = shutil.which(cli) or cli
    normalized = resolved.replace("\\", "/")
    if normalized.lower().endswith((".exe", ".cmd", ".bat")):
        return True
    return bool(re.match(r"^/mnt/[a-zA-Z]/", normalized))


def sandbox_unavailable_reason(cli: str = "") -> str | None:
    """Return why the OS sandbox cannot be used, or None when it looks viable.

    On WSL, an adapter installed under ``/mnt/<drive>/`` is usually a Windows
    interop shim. Such shims cannot launch inside the Linux namespace (observed
    with installed kilo: ``UtilConnectUnix`` / ``node.exe: Invalid argument``),
    so reject early with an actionable reason instead of a cryptic runtime error.
    """
    if not sys.platform.startswith("linux"):
        return "os_sandbox_unshare requires Linux user namespaces (this host is not Linux)"
    if shutil.which("unshare") is None:
        return "os_sandbox_unshare requires the `unshare` binary from util-linux"
    if cli and is_wsl_environment() and _is_windows_interop_command(cli):
        return (
            "os_sandbox_unshare cannot launch a Windows-interop CLI from /mnt on WSL; "
            "install a native Linux CLI or use readonly_workdir_shadow"
        )
    return None


def sandbox_available(cli: str = "") -> bool:
    return sandbox_unavailable_reason(cli) is None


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
    reason = sandbox_unavailable_reason(argv[0] if argv else "")
    if reason:
        raise SandboxUnavailableError(reason)
    unshare = shutil.which("unshare")
    if not unshare:
        raise SandboxUnavailableError("unshare not found on PATH")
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
    "is_wsl_environment",
    "sandbox_available",
    "sandbox_unavailable_reason",
    "sealed_scope",
    "wrap_cli_command",
]
