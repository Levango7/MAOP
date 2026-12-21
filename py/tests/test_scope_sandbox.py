"""OS-level read-scope sandbox (Linux user/mount/net/pid namespaces)."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from maop.core.security.scope_sandbox import (
    active_sealed_scope,
    sandbox_available,
    sealed_scope,
    wrap_cli_command,
)


def _probe_script() -> str:
    root_file = f"/etc/maop-sandbox-probe-{uuid.uuid4().hex}"
    tmp_file = f"/tmp/maop-sandbox-probe-{uuid.uuid4().hex}"
    return f"""import os, pathlib, socket
print('READ', pathlib.Path('a.txt').read_text())
try:
    pathlib.Path('a.txt').write_text('changed'); print('WRITE_OK')
except OSError: print('WRITE_ERR')
try:
    pathlib.Path({root_file!r}).write_text('x'); print('ROOT_WRITE_OK')
except OSError: print('ROOT_WRITE_ERR')
try:
    pathlib.Path({tmp_file!r}).write_text('x'); print('TMP_WRITE_OK')
except OSError: print('TMP_WRITE_ERR')
try:
    socket.create_connection(('1.1.1.1', 53), 1); print('NET_OK')
except OSError: print('NET_ERR')
"""


def _user_namespaces_available() -> bool:
    """Probe the actual userns capability; GitHub runners may block it even with unshare."""
    if not sandbox_available():
        return False
    try:
        probe = subprocess.run(
            ["unshare", "--user", "--map-root-user", "true"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0


@pytest.mark.skipif(
    not _user_namespaces_available(),
    reason="Linux unprivileged user namespaces unavailable in this runner",
)
def test_os_sandbox_blocks_workspace_root_and_network_writes(tmp_path: Path) -> None:
    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "a.txt").write_text("original", encoding="utf-8")
    wrapped = wrap_cli_command([sys.executable, "-c", _probe_script()], str(workdir))
    result = subprocess.run(
        wrapped, cwd=str(workdir), capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr[-1500:]
    assert "READ original" in result.stdout
    assert "WRITE_ERR" in result.stdout
    assert "ROOT_WRITE_ERR" in result.stdout
    assert "TMP_WRITE_OK" in result.stdout
    assert "NET_ERR" in result.stdout
    assert (workdir / "a.txt").read_text(encoding="utf-8") == "original"
    # The wrapper only runs the inner write attempts; cleanup any unexpected file
    # so a failed assertion never pollutes /etc.
    for line in result.stdout.splitlines():
        if line.startswith("ROOT_WRITE_OK"):
            pytest.fail("sandbox allowed a root filesystem write")


@pytest.mark.skipif(
    not _user_namespaces_available(),
    reason="Linux unprivileged user namespaces unavailable in this runner",
)
@pytest.mark.asyncio
async def test_cli_driver_uses_sealed_scope(tmp_path: Path) -> None:
    from maop.delegate.drivers import _run_cli
    from maop.delegate.models import AgentConfig

    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "a.txt").write_text("original", encoding="utf-8")
    (workdir / "probe.py").write_text(_probe_script(), encoding="utf-8")
    config = AgentConfig(
        name="sandbox-probe", cli=sys.executable, cli_args="probe.py",
        driver="cli", timeout_s=30,
    )
    with sealed_scope(str(workdir)):
        result = await _run_cli(config, "task", 20, str(workdir), "")
    assert result.exit_code == 0, result.error
    assert "READ original" in result.stdout
    assert "WRITE_ERR" in result.stdout
    assert "ROOT_WRITE_ERR" in result.stdout
    assert "NET_ERR" in result.stdout
    assert (workdir / "a.txt").read_text(encoding="utf-8") == "original"


@pytest.mark.asyncio
async def test_scope_runner_enters_os_sandbox_for_os_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from maop.core.agent.delegation.agent_card import AgentCard, SubagentCard
    from maop.dashboard.services.scope_enforcement import run_with_scope_enforcement

    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "a.txt").write_text("x", encoding="utf-8")
    card = AgentCard(
        name="kilo",
        subagents=[SubagentCard(
            id="default", scopes=["read"], read_enforcement="os_sandbox_unshare"
        )],
    )
    monkeypatch.setattr(
        "maop.core.agent.delegation.agent_card.load_agent_cards",
        lambda path: {"kilo": card},
    )
    policies: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: policies.append({"kind": kind, **kw}),
    )

    class _Engine:
        async def run(self, **kwargs: Any) -> SimpleNamespace:
            assert active_sealed_scope() is not None
            assert Path(kwargs["workdir"]) != workdir
            return SimpleNamespace(ok=True)

    await run_with_scope_enforcement(
        _Engine(), [SimpleNamespace(agent="kilo")], str(workdir), [["read"]], "trace-os"
    )
    assert any(
        e["payload"]["decision"] == "enforced_os_sandbox_unshare_copy" for e in policies
    )
    assert (workdir / "a.txt").read_text(encoding="utf-8") == "x"


@pytest.mark.skipif(
    not sandbox_available(),
    reason="Linux unshare binary required for WSL interop check",
)
def test_wsl_windows_interop_cli_is_rejected_early(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from maop.core.security import scope_sandbox as sandbox

    workdir = tmp_path / "work"
    workdir.mkdir()
    monkeypatch.setattr(sandbox, "is_wsl_environment", lambda: True)
    reason = sandbox.sandbox_unavailable_reason("/mnt/e/dev-data/npm-global/kilo")
    assert reason and "Windows-interop CLI" in reason
    assert sandbox.sandbox_unavailable_reason(sys.executable) is None
    with pytest.raises(sandbox.SandboxUnavailableError, match="Windows-interop CLI"):
        sandbox.wrap_cli_command(
            ["/mnt/e/dev-data/npm-global/kilo", "--version"], str(workdir)
        )
