"""Read-scope workspace shadow enforcement.

When every node in an execution requests only ``read``, run the external CLI
against a disposable shadow workdir with write bits removed. With an explicit
workdir the source is copied; without one an empty temporary workspace is used
instead of inheriting the process cwd. The original workdir is never writable
by the CLI; writes either fail or stay in the copy removed afterwards.

This is a cooperative workspace boundary, not a malicious-process sandbox:
absolute paths outside the workdir, network access and inherited environment
variables are not isolated. Calls with any scope other than only ``read``
remain admission-only and record that fact in ``run.policy``.
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

from maop.core.security.scope_sandbox import sealed_scope
from maop.core.tenant.context import tenant_context

logger = logging.getLogger(__name__)


class ScopeEnforcementError(RuntimeError):
    """Requested read-only scope could not be enforced (fail closed)."""


def _scope_sets(scopes_list: Iterable[Iterable[str] | None]) -> list[list[str]]:
    return [list(scopes or []) for scopes in scopes_list]


def read_only_request(scopes_list: Iterable[Iterable[str] | None]) -> bool:
    sets = _scope_sets(scopes_list)
    return bool(sets) and all(scopes and set(scopes) <= {"read"} for scopes in sets)


def _record_scope_policy(
    trace_id: str, scopes_list: list[list[str]], decision: str,
    workdir: str = "", detail: str = "",
) -> None:
    if not trace_id:
        return
    from maop.core.run_events import record_run_event

    payload: dict[str, Any] = {
        "gate": "scope",
        "decision": decision,
        "scopes": scopes_list,
        "workdir": workdir,
    }
    if detail:
        payload["detail"] = detail
    record_run_event(trace_id, "run.policy", status=decision, payload=payload)


def _chmod_tree(root: Path, *, writable: bool) -> None:
    for dirpath, _, filenames in os.walk(root, topdown=False):
        for name in filenames:
            path = Path(dirpath) / name
            mode = stat.S_IMODE(os.lstat(path).st_mode)
            os.chmod(path, mode | stat.S_IWUSR if writable else mode & ~0o222)
        directory = Path(dirpath)
        mode = stat.S_IMODE(os.lstat(directory).st_mode)
        os.chmod(directory, mode | stat.S_IWUSR if writable else mode & ~0o222)


@contextmanager
def readonly_workdir_shadow(
    workdir: str, scopes_list: list[list[str]], trace_id: str, tenant_id: str = "",
    *, os_sandbox: bool = False,
) -> Iterator[str]:
    """Yield an enforced read-only workdir copy, or the original (admission-only)."""
    shadow_eligible = read_only_request(scopes_list)
    if not shadow_eligible:
        _record_scope_policy(trace_id, scopes_list, "admission_only",
                             workdir, "requested scopes are not read-only")
        yield workdir
        return
    if not workdir:
        tmpdir = Path(tempfile.mkdtemp(prefix="maop-read-shadow-empty-"))
        root = tmpdir / "workspace"
        root.mkdir()
        _chmod_tree(root, writable=False)
        decision = "enforced_os_sandbox_unshare_empty" if os_sandbox else "enforced_readonly_empty_workspace"
        _record_scope_policy(trace_id, scopes_list, decision,
                             workdir, f"tenant={tenant_id}; no explicit workdir; shadow={root}")
        try:
            yield str(root)
        finally:
            _chmod_tree(root, writable=True)
            shutil.rmtree(tmpdir, ignore_errors=True)
        return

    source = Path(workdir).expanduser()
    if not source.is_dir():
        _record_scope_policy(trace_id, scopes_list, "deny_enforcement_unavailable",
                             workdir, "workdir does not exist or is not a directory")
        raise ScopeEnforcementError(
            f"read-scope workspace shadow requires an existing directory workdir: {workdir}"
        )

    tmpdir = Path(tempfile.mkdtemp(prefix="maop-read-shadow-"))
    root = tmpdir / "workspace"
    try:
        try:
            shutil.copytree(source, root, symlinks=False, dirs_exist_ok=False)
            _chmod_tree(root, writable=False)
        except OSError as exc:
            _record_scope_policy(trace_id, scopes_list, "deny_enforcement_unavailable",
                                 workdir, f"shadow copy failed: {exc}")
            raise ScopeEnforcementError(f"cannot create read-only workdir shadow: {exc}") from exc
        decision = "enforced_os_sandbox_unshare_copy" if os_sandbox else "enforced_readonly_workspace_copy"
        _record_scope_policy(trace_id, scopes_list, decision,
                             workdir, f"tenant={tenant_id}; shadow={root}")
        try:
            yield str(root)
        finally:
            _chmod_tree(root, writable=True)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _uses_os_sandbox_agents(agent_names: list[str]) -> bool:
    names = [str(name) for name in agent_names if name]
    if not names:
        return False
    from maop.core.agent.delegation.agent_card import load_agent_cards
    from maop.core.backends.db_utils import find_project_root

    cards = load_agent_cards(str(find_project_root() / "config" / "agents.yaml"))
    for name in names:
        card = cards.get(name)
        subagent = card.find_subagent("") if card is not None else None
        if subagent is None or getattr(subagent, "read_enforcement", "") != "os_sandbox_unshare":
            return False
    return True


@contextmanager
def scoped_execution(
    workdir: str,
    scopes_list: list[list[str]],
    trace_id: str,
    tenant_id: str = "",
    agent_names: list[str] | None = None,
) -> Iterator[str]:
    """Context manager form used by legacy DAG/bridge entry points."""
    os_sandbox = read_only_request(scopes_list) and _uses_os_sandbox_agents(agent_names or [])
    with readonly_workdir_shadow(
        workdir, scopes_list, trace_id, tenant_id, os_sandbox=os_sandbox
    ) as effective, sealed_scope(effective) if os_sandbox else nullcontext():
        yield effective


async def run_with_scope_enforcement(
    engine: Any,
    steps: list[Any],
    workdir: str,
    scopes_list: list[list[str]],
    trace_id: str,
    tenant_id: str = "",
) -> Any:
    """Invoke ``engine.run`` under read-scope workspace isolation when eligible."""
    from fastapi import HTTPException

    agent_names = [getattr(step, "agent", "") for step in steps]
    try:
        with scoped_execution(
            workdir, scopes_list, trace_id, tenant_id, agent_names=agent_names
        ) as effective, tenant_context(tenant_id):
            return await engine.run(
                steps=steps, context={}, workdir=effective, trace_id=trace_id
            )
    except ScopeEnforcementError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


__all__ = [
    "ScopeEnforcementError",
    "read_only_request",
    "readonly_workdir_shadow",
    "run_with_scope_enforcement",
    "scoped_execution",
]
