"""审批主体与治理事件归属钉测（G4）。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.dashboard.routers import engine_router


class _FakeResult:
    def __init__(self, steps: list[Any]) -> None:
        self.success = True
        self.trace_id = "t-actor"
        self.usage = None
        self.model = None
        self.steps = steps

    def model_dump(self) -> dict[str, Any]:
        return {"success": True, "trace_id": self.trace_id}


class _FakeEngine:
    async def run(self, **kwargs: Any) -> _FakeResult:
        steps = kwargs.get("steps") or []
        return _FakeResult([
            SimpleNamespace(id=s.id, output="ok", error="", exit_code=0, usage=None)
            for s in steps
        ])


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Any):
    ledger = DelegationLedger(tmp_path / "ledger.db")
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _FakeEngine())

    def _record(trace_id: str, kind: str, **kwargs: Any) -> None:
        events.append({"trace_id": trace_id, "kind": kind, **kwargs})

    monkeypatch.setattr("maop.core.run_events.record_run_event", _record)

    app = FastAPI()

    @app.middleware("http")
    async def _inject(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.auth_identity = request.headers.get("X-Test-Identity", "reviewer")
        request.state.auth_key_id = request.headers.get("X-Test-Key", "")
        request.state.tenant_id = request.headers.get("X-Test-Tenant", "")
        return await call_next(request)

    app.include_router(engine_router.router)
    return TestClient(app), ledger, events


def _pending_body(**kw: Any) -> dict[str, Any]:
    base = {"delegator": "zcode", "delegatee_app": "kilo", "task": "t", "scopes": []}
    base.update(kw)
    return base


def test_submit_and_approve_record_authenticated_actor(harness) -> None:
    client, ledger, events = harness
    resp = client.post(
        "/api/engine/delegate",
        json=_pending_body(),
        headers={"X-Test-Identity": "alice"},
    )
    assert resp.status_code == 200, resp.text
    did = resp.json()["delegation_id"]

    row = ledger.get(did)
    assert row["requested_by"] == "alice"
    assert row["decided_by"] == ""
    assert row["approval_state"] == "pending"

    resp = client.post(
        f"/api/engine/delegate/{did}/approve",
        headers={"X-Test-Identity": "bob"},
    )
    assert resp.status_code == 200, resp.text
    row = ledger.get(did)
    assert row["approval_state"] == "approved"
    assert row["decided_by"] == "bob"
    assert row["decided_at"]
    recorded = [e for e in events if e["kind"] == "approval_recorded"]
    assert recorded, "批准必须产生可审计事件"
    assert recorded[-1]["payload"]["decision"] == "approved"
    assert recorded[-1]["payload"]["actor"] == "bob"
    assert recorded[-1]["payload"]["delegation_id"] == did


def test_reject_records_actor_and_event(harness) -> None:
    client, ledger, events = harness
    did = client.post("/api/engine/delegate", json=_pending_body()).json()["delegation_id"]
    resp = client.post(
        f"/api/engine/delegate/{did}/reject",
        headers={"X-Test-Identity": "carol"},
    )
    assert resp.status_code == 200, resp.text
    row = ledger.get(did)
    assert row["approval_state"] == "rejected"
    assert row["decided_by"] == "carol"
    assert row["status"] == "canceled"
    recorded = [e for e in events if e["kind"] == "approval_recorded"]
    assert recorded[-1]["payload"]["decision"] == "rejected"
    assert recorded[-1]["payload"]["actor"] == "carol"


def test_dag_approve_records_actor_for_each_node(harness) -> None:
    client, ledger, events = harness
    body = {
        "delegator": "zcode",
        "nodes": [
            {"node_id": "n1", "delegatee_app": "kilo", "task": "t1", "scopes": []},
            {"node_id": "n2", "delegatee_app": "kilo", "task": "t2", "scopes": []},
        ],
    }
    resp = client.post(
        "/api/engine/delegate-dag", json=body, headers={"X-Test-Identity": "alice"}
    )
    assert resp.status_code == 200, resp.text
    dag_id = resp.json()["dag_id"]
    for row in ledger.list_by_dag(dag_id):
        assert row["requested_by"] == "alice"

    resp = client.post(
        f"/api/engine/delegate-dag/{dag_id}/approve",
        headers={"X-Test-Identity": "dave"},
    )
    assert resp.status_code == 200, resp.text
    for row in ledger.list_by_dag(dag_id):
        assert row["approval_state"] == "approved"
        assert row["decided_by"] == "dave"
    recorded = [e for e in events if e["kind"] == "approval_recorded"]
    assert {e["payload"]["delegation_id"] for e in recorded} == {
        r["delegation_id"] for r in ledger.list_by_dag(dag_id)
    }
    assert all(e["payload"]["actor"] == "dave" for e in recorded)


def test_suspended_tenant_is_blocked_when_submitting(harness, monkeypatch) -> None:
    client, ledger, _ = harness
    monkeypatch.setattr(
        engine_router, "_tenant_block_reason",
        lambda tenant_id: f"tenant '{tenant_id}' is suspended" if tenant_id == "t1" else None,
    )
    resp = client.post(
        "/api/engine/delegate",
        json=_pending_body(),
        headers={"X-Test-Tenant": "t1", "X-Test-Identity": "alice"},
    )
    assert resp.status_code == 403
    assert ledger.list_recent() == []

    resp = client.post(
        "/api/engine/delegate-dag",
        json={
            "delegator": "zcode",
            "nodes": [{"node_id": "n1", "delegatee_app": "kilo", "task": "t", "scopes": ["read"]}],
        },
        headers={"X-Test-Tenant": "t1", "X-Test-Identity": "alice"},
    )
    assert resp.status_code == 403
    assert ledger.list_recent() == []


def test_tenant_suspended_after_submit_blocks_approve(harness, monkeypatch) -> None:
    client, ledger, _ = harness
    state = {"blocked": False}
    monkeypatch.setattr(
        engine_router, "_tenant_block_reason",
        lambda tenant_id: "tenant is suspended" if state["blocked"] else None,
    )
    did = client.post(
        "/api/engine/delegate", json=_pending_body(), headers={"X-Test-Tenant": "t2"}
    ).json()["delegation_id"]
    state["blocked"] = True
    resp = client.post(
        f"/api/engine/delegate/{did}/approve", headers={"X-Test-Tenant": "t2"}
    )
    assert resp.status_code == 403
    assert ledger.get(did)["approval_state"] == "pending"
