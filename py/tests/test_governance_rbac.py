"""Governance actions are separate from the blanket admin role."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.security.governance_rbac import (
    GovernanceAction,
    governance_actions_for_roles,
    has_governance_action,
)
from maop.dashboard.routers import engine_router


def _app_with_roles(ledger: DelegationLedger) -> TestClient:
    app = FastAPI()

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        raw = request.headers.get("X-Test-Roles", "admin")
        request.state.auth_roles = [x.strip() for x in raw.split(",") if x.strip()]
        request.state.auth_identity = "gov-user"
        request.state.tenant_id = ""
        return await call_next(request)

    app.include_router(engine_router.router)
    return TestClient(app)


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
        return _FakeResult(kwargs.get("steps") or [])


def test_default_governance_role_map() -> None:
    assert has_governance_action(["viewer"], GovernanceAction.DELEGATION_READ)
    assert not has_governance_action(["viewer"], GovernanceAction.DELEGATION_SUBMIT)
    assert has_governance_action(["operator"], GovernanceAction.DELEGATION_SUBMIT)
    assert not has_governance_action(["operator"], GovernanceAction.DELEGATION_APPROVE)
    assert has_governance_action(["admin"], GovernanceAction.DELEGATION_APPROVE)
    assert has_governance_action(["superadmin"], GovernanceAction.DELEGATION_REJECT)
    actions = governance_actions_for_roles(["viewer", "operator"])
    assert GovernanceAction.DELEGATION_CANCEL in actions
    assert GovernanceAction.DAG_APPROVE not in actions


def test_governance_http_roles_are_limited_by_action(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _FakeEngine())
    monkeypatch.setattr("maop.core.run_events.record_run_event", lambda *a, **k: None)
    client = _app_with_roles(ledger)

    # Viewer can read, cannot submit.
    assert client.get("/api/engine/delegations", headers={"X-Test-Roles": "viewer"}).status_code == 200
    denied = client.post(
        "/api/engine/delegate",
        headers={"X-Test-Roles": "viewer"},
        json={"delegator": "z", "delegatee_app": "kilo", "task": "read", "scopes": ["write"]},
    )
    assert denied.status_code == 403
    assert "governance:delegation:submit" in denied.text
    assert ledger.list_recent() == []

    # Operator can submit a pending delegation and read it, but not approve.
    submitted = client.post(
        "/api/engine/delegate",
        headers={"X-Test-Roles": "operator"},
        json={"delegator": "z", "delegatee_app": "kilo", "task": "pending"},
    )
    assert submitted.status_code == 200, submitted.text
    did = submitted.json()["delegation_id"]
    assert ledger.get(did)["status"] == "compiled"
    assert client.get(f"/api/engine/delegations/{did}", headers={"X-Test-Roles": "operator"}).status_code == 200
    assert client.post(
        f"/api/engine/delegate/{did}/approve", headers={"X-Test-Roles": "operator"}
    ).status_code == 403
    assert client.post(
        f"/api/engine/delegate/{did}/approve", headers={"X-Test-Roles": "admin"}
    ).status_code == 200
    assert ledger.get(did)["status"] == "completed"
