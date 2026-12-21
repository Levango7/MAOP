"""Read-scope workspace shadow: original workdir must not be writable by the run."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.dashboard.routers import engine_router
from maop.dashboard.services.scope_enforcement import run_with_scope_enforcement


class _ProbeEngine:
    def __init__(self) -> None:
        self.saw_workdir = ""
        self.wrote_in_shadow = False
        self.read_text = ""

    async def run(self, **kwargs: Any) -> SimpleNamespace:
        workdir = Path(kwargs["workdir"])
        self.saw_workdir = str(workdir)
        self.read_text = (workdir / "a.txt").read_text(encoding="utf-8")
        try:
            (workdir / "new.txt").write_text("x", encoding="utf-8")
            self.wrote_in_shadow = True
        except OSError:
            self.wrote_in_shadow = False
        return SimpleNamespace(ok=True)


@pytest.mark.asyncio
async def test_read_scope_runs_in_readonly_shadow_and_preserves_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "work"
    source.mkdir()
    (source / "a.txt").write_text("original", encoding="utf-8")
    policies: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: policies.append({"kind": kind, **kw}),
    )
    probe = _ProbeEngine()
    result = await run_with_scope_enforcement(
        probe, [], str(source), [["read"]], "trace-shadow", "tenant-a"
    )
    assert result.ok is True
    assert probe.read_text == "original"
    assert Path(probe.saw_workdir) != source
    assert not (source / "new.txt").exists()
    assert (source / "a.txt").read_text(encoding="utf-8") == "original"
    if sys.platform != "win32" and hasattr(os, "geteuid") and os.geteuid() != 0:
        assert probe.wrote_in_shadow is False

    assert any(e["payload"]["decision"] == "enforced_readonly_workspace_copy" for e in policies)
    assert not Path(probe.saw_workdir).exists()


@pytest.mark.asyncio
async def test_write_scope_stays_on_original_workdir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "work"
    source.mkdir()
    (source / "a.txt").write_text("original", encoding="utf-8")
    policies: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: policies.append({"kind": kind, **kw}),
    )
    probe = _ProbeEngine()
    await run_with_scope_enforcement(
        probe, [], str(source), [["read", "write"]], "trace-write", "tenant-a"
    )
    assert Path(probe.saw_workdir) == source
    assert (source / "new.txt").exists()
    assert any(e["payload"]["decision"] == "admission_only" for e in policies)


@pytest.mark.asyncio
async def test_read_scope_missing_workdir_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    policies: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: policies.append({"kind": kind, **kw}),
    )
    probe = _ProbeEngine()
    with pytest.raises(HTTPException) as exc:
        await run_with_scope_enforcement(
            probe, [], str(tmp_path / "missing"), [["read"]], "trace-missing"
        )
    assert exc.value.status_code == 409
    assert any(e["payload"]["decision"] == "deny_enforcement_unavailable" for e in policies)


@pytest.mark.asyncio
async def test_read_scope_without_workdir_uses_empty_readonly_shadow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policies: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: policies.append({"kind": kind, **kw}),
    )

    class _EmptyProbe:
        async def run(self, **kwargs: Any) -> SimpleNamespace:
            workdir = Path(kwargs["workdir"])
            assert workdir.is_dir()
            assert not (workdir / "a.txt").exists()
            return SimpleNamespace(ok=True)

    await run_with_scope_enforcement(_EmptyProbe(), [], "", [["read"]], "trace-empty")
    assert any(e["payload"]["decision"] == "enforced_readonly_empty_workspace" for e in policies)


def test_read_scope_requires_adapter_enforcement_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.core.agent.delegation.agent_card import AgentCard, SubagentCard
    from maop.core.agent.delegation.spec import DelegationSpec
    from maop.dashboard.services.delegation_governance import validate_delegatee

    card = AgentCard(name="kilo", subagents=[SubagentCard(id="default", scopes=["read"])])
    monkeypatch.setattr(
        "maop.core.agent.delegation.agent_card.load_agent_cards",
        lambda path: {"kilo": card},
    )
    spec = DelegationSpec(delegator="z", delegatee_app="kilo", task="t", scopes=["read"])
    with pytest.raises(HTTPException) as exc:
        validate_delegatee(spec)
    assert exc.value.status_code == 403
    assert "read-only" in str(exc.value.detail)

    card.subagents[0].read_enforcement = "readonly_workdir_shadow"
    validate_delegatee(spec)  # explicitly enrolled adapter passes admission


def test_delegate_api_read_scope_does_not_modify_source_workdir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "work"
    source.mkdir()
    (source / "a.txt").write_text("original", encoding="utf-8")
    ledger = DelegationLedger(tmp_path / "ledger.db")
    probe = _ProbeEngine()

    class _FakeResult:
        success = True
        usage = None
        model = None

        def __init__(self, steps: list[Any]) -> None:
            self.steps = [
                SimpleNamespace(id=s.id, output="ok", error="", exit_code=0, usage=None)
                for s in steps
            ]

        def model_dump(self) -> dict[str, Any]:
            return {"success": True}

    class _FakeEngine:
        async def run(self, **kwargs: Any) -> _FakeResult:
            await probe.run(**kwargs)
            return _FakeResult(kwargs.get("steps") or [])

    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _FakeEngine())
    monkeypatch.setattr("maop.core.run_events.record_run_event", lambda *a, **k: None)
    app = FastAPI()

    @app.middleware("http")
    async def _admin(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.auth_identity = "alice"
        request.state.tenant_id = ""
        return await call_next(request)

    app.include_router(engine_router.router)
    resp = TestClient(app).post(
        "/api/engine/delegate",
        json={
            "delegator": "zcode", "delegatee_app": "kilo", "task": "read",
            "scopes": ["read"], "workdir": str(source),
        },
    )
    assert resp.status_code == 200, resp.text
    assert ledger.list_recent()[0]["status"] == "completed"
    assert probe.saw_workdir and Path(probe.saw_workdir) != source
    assert not (source / "new.txt").exists()
    assert (source / "a.txt").read_text(encoding="utf-8") == "original"
    if sys.platform != "win32" and hasattr(os, "geteuid") and os.geteuid() != 0:
        assert probe.wrote_in_shadow is False
