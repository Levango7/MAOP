"""Delegate 端点钉测：spec 编译、审批前置、委托链持久化与查询。

验证治理控制平面的关键行为：
- scopes 非空（已声明权限）⇒ 直接执行并登记 completed + 产物归属；
- scopes 为空（未声明权限）⇒ pending_approval，不执行；approve 后执行；
- 委托链查询返回从根到当前的完整授权路径。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.routers import engine_router


class _FakeResult:
    def __init__(self) -> None:
        self.success = True
        self.trace_id = "t-delegate"
        self.steps = [SimpleNamespace(output="report-body", error="")]

    def model_dump(self) -> dict[str, Any]:
        return {"success": True, "trace_id": self.trace_id}


class _FakeEngine:
    def __init__(self) -> None:
        self.calls = 0

    async def run(self, **kwargs: Any) -> _FakeResult:
        self.calls += 1
        return _FakeResult()


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> tuple[TestClient, DelegationLedger, _FakeEngine]:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    engine = _FakeEngine()
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: engine)

    app = FastAPI()

    @app.middleware("http")
    async def _inject_admin(request, call_next):
        request.state.auth_roles = ["admin"]
        return await call_next(request)

    app.include_router(engine_router.router)
    return TestClient(app), ledger, engine


def _body(**kw: Any) -> dict[str, Any]:
    base = {
        "delegator": "zcode", "delegatee_app": "kilo",
        "task": "audit backends", "scopes": ["read"], "timeout": 300,
    }
    base.update(kw)
    return base


def test_delegate_with_scopes_executes_and_records(harness) -> None:
    client, ledger, engine = harness
    resp = client.post("/api/engine/delegate", json=_body())
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "ok"
    did = data["delegation_id"]
    row = ledger.get(did)
    assert row["status"] == "completed"
    assert row["artifact_owner"] == "kilo"
    assert row["artifact_id"] != ""
    assert row["approval_state"] == "not_required"
    assert engine.calls == 1


def test_delegate_without_scopes_pends_and_does_not_execute(harness) -> None:
    client, ledger, engine = harness
    resp = client.post("/api/engine/delegate", json=_body(scopes=[]))
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "pending_approval"
    did = data["delegation_id"]
    row = ledger.get(did)
    assert row["status"] == "compiled"
    assert row["approval_state"] == "pending"
    assert engine.calls == 0  # 未审批不得执行


def test_approve_then_execute(harness) -> None:
    client, ledger, engine = harness
    did = client.post("/api/engine/delegate", json=_body(scopes=[])).json()["delegation_id"]
    resp = client.post(f"/api/engine/delegate/{did}/approve")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ok"
    row = ledger.get(did)
    assert row["status"] == "completed"
    assert row["approval_state"] == "approved"
    assert engine.calls == 1


def test_delegation_chain_query(harness) -> None:
    client, ledger, _ = harness
    parent = ledger.record(DelegationSpec(
        delegator="zcode", delegatee_app="kilo", task="parent-task", scopes=["read"],
    ))
    resp = client.post("/api/engine/delegate", json=_body(parent_delegation_id=parent))
    did = resp.json()["delegation_id"]
    resp = client.get(f"/api/engine/delegations/{did}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["delegation"]["delegation_id"] == did
    tasks = [r["task"] for r in data["chain"]]
    assert tasks == ["parent-task", "audit backends"]


def test_delegation_not_found(harness) -> None:
    client, _, _ = harness
    resp = client.get("/api/engine/delegations/no-such-id")
    assert resp.status_code == 404


# ── 列表端点（委托链视图数据面）─────────────────────────────────


def test_delegation_list_empty(harness) -> None:
    client, _, _ = harness
    resp = client.get("/api/engine/delegations")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "ok"
    assert data["delegations"] == []
    assert data["count"] == 0


def test_delegation_list_returns_recorded_newest_first(harness) -> None:
    client, ledger, _ = harness
    first = ledger.record(DelegationSpec(
        delegator="zcode", delegatee_app="kilo", task="task-first", scopes=["read"],
    ))
    second = ledger.record(DelegationSpec(
        delegator="zcode", delegatee_app="cline", task="task-second", scopes=["read"],
    ))
    resp = client.get("/api/engine/delegations")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] == 2
    ids = [r["delegation_id"] for r in data["delegations"]]
    # list_recent 按 rowid 倒序：最新登记的在前
    assert ids == [second, first]
    # 行内含委托链视图所需字段
    row = data["delegations"][0]
    for field in ("delegator", "delegatee_app", "task", "status", "approval_state", "parent_delegation_id"):
        assert field in row


def test_delegation_list_limit_clamped(harness) -> None:
    client, ledger, _ = harness
    for i in range(3):
        ledger.record(DelegationSpec(
            delegator="zcode", delegatee_app="kilo", task=f"task-{i}", scopes=["read"],
        ))
    resp = client.get("/api/engine/delegations?limit=2")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2
    assert len(data["delegations"]) == 2


# ── 审批工作流闭环（reject + approve 状态机加固）─────────────────


def test_reject_pending_delegation(harness) -> None:
    client, ledger, engine = harness
    did = client.post("/api/engine/delegate", json=_body(scopes=[])).json()["delegation_id"]
    resp = client.post(f"/api/engine/delegate/{did}/reject")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "rejected"
    row = ledger.get(did)
    assert row["approval_state"] == "rejected"
    assert row["status"] == "canceled"
    assert engine.calls == 0  # 拒绝不执行


def test_reject_not_found(harness) -> None:
    client, _, _ = harness
    resp = client.post("/api/engine/delegate/no-such-id/reject")
    assert resp.status_code == 404


def test_reject_non_pending_conflict(harness) -> None:
    client, _, _ = harness
    did = client.post("/api/engine/delegate", json=_body()).json()["delegation_id"]
    resp = client.post(f"/api/engine/delegate/{did}/reject")
    assert resp.status_code == 409


def test_approve_non_pending_conflict(harness) -> None:
    client, _, engine = harness
    did = client.post("/api/engine/delegate", json=_body()).json()["delegation_id"]
    calls_before = engine.calls
    resp = client.post(f"/api/engine/delegate/{did}/approve")
    assert resp.status_code == 409
    assert engine.calls == calls_before  # 不得重复执行


def test_reject_then_approve_blocked(harness) -> None:
    client, _, engine = harness
    did = client.post("/api/engine/delegate", json=_body(scopes=[])).json()["delegation_id"]
    client.post(f"/api/engine/delegate/{did}/reject")
    resp = client.post(f"/api/engine/delegate/{did}/approve")
    assert resp.status_code == 409
    assert engine.calls == 0  # 拒绝后不得再批准执行
