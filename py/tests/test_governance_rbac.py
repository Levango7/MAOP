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
        request.state.auth_identity = request.headers.get("X-Test-Identity", "gov-submitter")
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
    self_approved = client.post(
        f"/api/engine/delegate/{did}/approve",
        headers={"X-Test-Roles": "admin", "X-Test-Identity": "gov-submitter"},
    )
    assert self_approved.status_code == 403
    assert "separation of duties" in self_approved.text
    assert client.post(
        f"/api/engine/delegate/{did}/approve",
        headers={"X-Test-Roles": "admin", "X-Test-Identity": "gov-approver"},
    ).status_code == 200
    assert ledger.get(did)["status"] == "completed"


def _seed(
    ledger: DelegationLedger, did: str, *, requested_by: str,
    status: str = "compiled", scopes: list[str] | None = None,
    dag_id: str = "", node_id: str = "",
) -> None:
    from maop.core.agent.delegation.spec import DelegationSpec

    spec = DelegationSpec(
        delegation_id=did, delegator="cli", delegatee_app="opencode",
        task="t", scopes=[] if scopes is None else scopes,
        dag_id=dag_id, node_id=node_id,
    )
    ledger.record(spec, status=status, requested_by=requested_by)


def test_operator_can_cancel_only_own_dispatched_and_admin_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    _seed(ledger, "alice-d", requested_by="alice", status="dispatched", scopes=["read"])
    client = _app_with_roles(ledger)

    denied = client.post(
        "/api/engine/delegate/alice-d/cancel",
        headers={"X-Test-Roles": "operator", "X-Test-Identity": "bob"},
    )
    assert denied.status_code == 403
    assert "object ownership" in denied.text
    assert ledger.get("alice-d")["status"] == "dispatched"

    allowed = client.post(
        "/api/engine/delegate/alice-d/cancel",
        headers={"X-Test-Roles": "operator", "X-Test-Identity": "alice"},
    )
    assert allowed.status_code == 200, allowed.text
    assert ledger.get("alice-d")["status"] == "canceled"

    _seed(ledger, "alice-d2", requested_by="alice", status="dispatched", scopes=["read"])
    admin = client.post(
        "/api/engine/delegate/alice-d2/cancel",
        headers={"X-Test-Roles": "admin", "X-Test-Identity": "bob"},
    )
    assert admin.status_code == 200, admin.text


def test_submitter_cannot_approve_or_reject_own_delegation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    _seed(ledger, "self-approve", requested_by="alice")
    client = _app_with_roles(ledger)
    for action in ("approve", "reject"):
        resp = client.post(
            f"/api/engine/delegate/self-approve/{action}",
            headers={"X-Test-Roles": "admin", "X-Test-Identity": "alice"},
        )
        assert resp.status_code == 403, resp.text
        assert "separation of duties" in resp.text
    assert ledger.get("self-approve")["approval_state"] == "pending"


def test_dag_submitter_cannot_approve_own_dag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _FakeEngine())
    _seed(ledger, "dag-n1", requested_by="alice", dag_id="dag-self", node_id="n1")
    _seed(ledger, "dag-n2", requested_by="alice", dag_id="dag-self", node_id="n2")
    client = _app_with_roles(ledger)
    resp = client.post(
        "/api/engine/delegate-dag/dag-self/approve",
        headers={"X-Test-Roles": "admin", "X-Test-Identity": "alice"},
    )
    assert resp.status_code == 403, resp.text
    assert "separation of duties" in resp.text
    assert all(r["approval_state"] == "pending" for r in ledger.list_by_dag("dag-self"))
