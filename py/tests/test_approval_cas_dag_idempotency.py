"""A+B 钉测：审批 CAS（唯一赢家）+ DAG 级幂等键。

A：approve/reject 从 get→check→set 改为 ledger.transition_if_pending 的
   ``UPDATE ... WHERE approval_state='pending'``——并发审批只有唯一赢家能执行。
   用**多线程压 CAS 层**（sqlite UPDATE 原子 + 进程内锁），端点串行复验 409。
B：DAG 提交支持 idempotency_key（与单笔对称）：同租户同键返回 duplicate +
   原 dag_id；跨租户同键各自独立（键存首节点列）。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.routers import engine_router


class _FakeResult:
    def __init__(self, steps: list[Any] | None = None) -> None:
        self.success = True
        self.trace_id = "t-cas"
        self.usage = None
        self.steps = steps or [
            SimpleNamespace(id="step", output="ok", error="", exit_code=0)
        ]

    def model_dump(self) -> dict[str, Any]:
        return {"success": True, "trace_id": self.trace_id, "usage": None}


class _FakeEngine:
    def __init__(self) -> None:
        self.calls = 0

    async def run(self, **kwargs: Any) -> _FakeResult:
        self.calls += 1
        steps = kwargs.get("steps") or []
        return _FakeResult(
            [
                SimpleNamespace(id=s.id, output=f"{s.id}-out", error="", exit_code=0)
                for s in steps
            ]
        )


@pytest.fixture
def harness(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> tuple[TestClient, DelegationLedger, _FakeEngine]:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    engine = _FakeEngine()
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: engine)

    app = FastAPI()

    @app.middleware("http")
    async def _inject(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.tenant_id = request.headers.get("X-Test-Tenant", "")
        return await call_next(request)

    app.include_router(engine_router.router)
    return TestClient(app), ledger, engine


def _pending_body(**kw: Any) -> dict[str, Any]:
    base = {"delegator": "zcode", "delegatee_app": "kilo", "task": "t", "scopes": []}
    base.update(kw)
    return base


# ── A：CAS 原子性 ────────────────────────────────────────────


def test_transition_if_pending_single_winner(harness) -> None:
    """多线程压 CAS：恰好 1 个线程赢得 pending→approved。"""
    _, ledger, _ = harness
    spec = DelegationSpec(delegator="zcode", delegatee_app="kilo", task="t")
    ledger.record(spec)
    with ThreadPoolExecutor(max_workers=8) as pool:
        wins = list(
            pool.map(
                lambda _: ledger.transition_if_pending(spec.delegation_id, "approved"),
                range(8),
            )
        )
    assert wins.count(True) == 1
    assert ledger.get(spec.delegation_id)["approval_state"] == "approved"


def test_transition_rejects_invalid_target(harness) -> None:
    _, ledger, _ = harness
    spec = DelegationSpec(delegator="zcode", delegatee_app="kilo", task="t")
    ledger.record(spec)
    with pytest.raises(ValueError):
        ledger.transition_if_pending(spec.delegation_id, "pending")


def test_approve_endpoint_second_call_is_409(harness) -> None:
    client, _, engine = harness
    resp = client.post("/api/engine/delegate", json=_pending_body())
    assert resp.status_code == 200 and resp.json()["status"] == "pending_approval"
    did = resp.json()["delegation_id"]
    assert client.post(f"/api/engine/delegate/{did}/approve").status_code == 200
    assert engine.calls == 1
    assert client.post(f"/api/engine/delegate/{did}/approve").status_code == 409
    assert engine.calls == 1


def test_approve_reject_cross_race(harness) -> None:
    """approve 赢后 reject 必须 409（不再可能把已批准覆盖成 rejected）。"""
    client, ledger, engine = harness
    did = client.post("/api/engine/delegate", json=_pending_body()).json()["delegation_id"]
    assert client.post(f"/api/engine/delegate/{did}/approve").status_code == 200
    assert client.post(f"/api/engine/delegate/{did}/reject").status_code == 409
    assert ledger.get(did)["approval_state"] == "approved"
    assert engine.calls == 1


# ── B：DAG 幂等 ─────────────────────────────────────────────


def _dag_body(**kw: Any) -> dict[str, Any]:
    base = {
        "delegator": "zcode",
        "nodes": [
            {"node_id": "n1", "delegatee_app": "kilo", "task": "t", "scopes": ["read"]}
        ],
    }
    base.update(kw)
    return base


def test_dag_idempotency_returns_same_dag(harness) -> None:
    client, _, engine = harness
    r1 = client.post("/api/engine/delegate-dag", json=_dag_body(idempotency_key="dk1"))
    assert r1.status_code == 200, r1.text
    first = r1.json()
    r2 = client.post("/api/engine/delegate-dag", json=_dag_body(idempotency_key="dk1"))
    assert r2.status_code == 200, r2.text
    second = r2.json()
    assert second["status"] == "duplicate"
    assert second["dag_id"] == first["dag_id"]
    assert engine.calls == 1  # 第二次没有执行


def test_dag_idempotency_tenant_scoped(harness) -> None:
    client, _, engine = harness
    h_a = {"X-Test-Tenant": "tenant-a"}
    h_b = {"X-Test-Tenant": "tenant-b"}
    r1 = client.post(
        "/api/engine/delegate-dag", json=_dag_body(idempotency_key="dk1"), headers=h_a
    )
    r2 = client.post(
        "/api/engine/delegate-dag", json=_dag_body(idempotency_key="dk1"), headers=h_b
    )
    assert r1.json()["status"] == "ok"
    assert r2.json()["status"] == "ok"  # 不同租户同键 → 独立
    assert r1.json()["dag_id"] != r2.json()["dag_id"]
    assert engine.calls == 2


def test_dag_approve_second_call_is_409(harness) -> None:
    """DAG 整链 CAS：批准后再次批准 409（唯一赢家执行）。"""
    client, _, engine = harness
    body = {
        "delegator": "zcode",
        "nodes": [
            {"node_id": "n1", "delegatee_app": "kilo", "task": "t", "scopes": []}
        ],
    }
    resp = client.post("/api/engine/delegate-dag", json=body)
    assert resp.json()["status"] == "pending_approval"
    dag_id = resp.json()["dag_id"]
    assert client.post(f"/api/engine/delegate-dag/{dag_id}/approve").status_code == 200
    assert client.post(f"/api/engine/delegate-dag/{dag_id}/approve").status_code == 409
    assert engine.calls == 1
