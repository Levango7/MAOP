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
    def __init__(self, steps: list[Any] | None = None) -> None:
        self.success = True
        self.trace_id = "t-delegate"
        # 每步带 id + exit_code（_execute_dag 按 StepResult.id 映射回节点）。
        self.steps = steps or [SimpleNamespace(id="step", output="report", error="", exit_code=0)]

    def model_dump(self) -> dict[str, Any]:
        return {"success": True, "trace_id": self.trace_id}


class _FakeEngine:
    def __init__(self) -> None:
        self.calls = 0
        # 可选：让每个 executor 步骤带上 usage（逐节点成本测试用）。
        self.step_usage: dict[str, Any] | None = None

    async def run(self, **kwargs: Any) -> _FakeResult:
        self.calls += 1
        steps = kwargs.get("steps") or []
        step_results = [
            SimpleNamespace(
                id=s.id, output=f"{s.id}-out", error="", exit_code=0,
                usage=self.step_usage,
            )
            for s in steps
        ]
        return _FakeResult(step_results)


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


# ── 多步委托 DAG（切片6）──────────────────────────────────────


def _node(node_id: str, **kw: Any) -> dict[str, Any]:
    base = {
        "node_id": node_id, "delegatee_app": "kilo",
        "task": f"task-{node_id}", "scopes": ["read"],
    }
    base.update(kw)
    return base


def _dag_body(nodes: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    base = {"delegator": "zcode", "nodes": nodes}
    base.update(kw)
    return base


def test_delegate_dag_pending_when_any_node_needs_approval(harness) -> None:
    client, ledger, engine = harness
    resp = client.post("/api/engine/delegate-dag", json=_dag_body([
        _node("a", scopes=["read"]),
        _node("b", scopes=[]),  # 未声明权限 → 整链需审批
    ]))
    data = resp.json()
    assert data["status"] == "pending_approval"
    assert len(data["nodes"]) == 2
    assert engine.calls == 0
    rows = ledger.list_by_dag(data["dag_id"])
    assert all(r["status"] == "compiled" for r in rows)
    assert [r["approval_state"] for r in rows] == ["not_required", "pending"]


def test_delegate_dag_executes_when_all_scoped(harness) -> None:
    client, ledger, engine = harness
    resp = client.post("/api/engine/delegate-dag", json=_dag_body([
        _node("plan"),
        _node("exec", depends_on=["plan"]),
    ]))
    data = resp.json()
    assert data["status"] == "ok", data
    assert engine.calls == 1  # 整个 DAG 一次 engine.run
    rows = ledger.list_by_dag(data["dag_id"])
    assert [r["node_id"] for r in rows] == ["plan", "exec"]
    assert all(r["status"] == "completed" for r in rows)
    assert all(r["artifact_owner"] == "kilo" for r in rows)
    assert rows[0]["artifact_id"] != ""  # 产物 hash 已登记


def test_delegate_dag_duplicate_node_rejected(harness) -> None:
    client, _, _ = harness
    resp = client.post("/api/engine/delegate-dag", json=_dag_body([_node("a"), _node("a")]))
    assert resp.status_code == 400


def test_delegate_dag_unknown_dependency_rejected(harness) -> None:
    client, _, _ = harness
    resp = client.post("/api/engine/delegate-dag", json=_dag_body([
        _node("a", depends_on=["ghost"]),
    ]))
    assert resp.status_code == 400


def test_delegate_dag_unknown_agent_rejected(harness) -> None:
    client, _, _ = harness
    resp = client.post("/api/engine/delegate-dag", json=_dag_body([
        _node("a", delegatee_app="no-such-app"),
    ]))
    assert resp.status_code == 400


def test_delegate_dag_approve_executes(harness) -> None:
    client, ledger, engine = harness
    dag_id = client.post(
        "/api/engine/delegate-dag", json=_dag_body([_node("a", scopes=[])])
    ).json()["dag_id"]
    assert engine.calls == 0
    resp = client.post(f"/api/engine/delegate-dag/{dag_id}/approve")
    data = resp.json()
    assert data["status"] == "ok", data
    assert engine.calls == 1
    rows = ledger.list_by_dag(dag_id)
    assert rows[0]["status"] == "completed"
    assert rows[0]["approval_state"] == "approved"


def test_delegate_dag_records_per_node_usage_and_cost(harness, monkeypatch) -> None:
    """逐节点 usage 落链 + DAG GET 现算 cost_usd（无 usage 时保持未计价）。"""
    import json as _json

    client, ledger, engine = harness
    engine.step_usage = {"model": "priced-model", "prompt_tokens": 1000}
    monkeypatch.setattr(
        "maop.core.agent.delegation.pricing.usage_cost_usd",
        lambda usage: 0.002 if usage.get("model") == "priced-model" else None,
    )
    dag_id = client.post(
        "/api/engine/delegate-dag", json=_dag_body([_node("a", scopes=["read"])])
    ).json()["dag_id"]
    row = ledger.list_by_dag(dag_id)[0]
    assert row["status"] == "completed"
    assert _json.loads(row["usage_json"])["model"] == "priced-model"

    resp = client.get(f"/api/engine/delegate-dags/{dag_id}")
    assert resp.status_code == 200, resp.text
    node = resp.json()["nodes"][0]
    assert node["usage"]["prompt_tokens"] == 1000
    assert node["cost_usd"] == pytest.approx(0.002)


def test_delegate_dag_node_without_usage_is_unpriced(harness) -> None:
    """没有 usage 的节点 cost_usd=None（未计价），不能显示成 $0。"""
    client, _, engine = harness
    engine.step_usage = None
    dag_id = client.post(
        "/api/engine/delegate-dag", json=_dag_body([_node("a", scopes=["read"])])
    ).json()["dag_id"]
    node = client.get(f"/api/engine/delegate-dags/{dag_id}").json()["nodes"][0]
    assert node["usage"] == {}
    assert node["cost_usd"] is None


def test_delegate_single_records_step_usage(harness) -> None:
    """单笔委托的 usage_json 必须落账。

    2026-12-29 修：``_execute_spec`` 此前读 ``getattr(result, "usage")`` ——
    ``EngineResult`` 没有 usage/model 字段，单笔委托的 usage_json 恒为空
    （狗粮 usage_missing 的硬因）。现改为取步骤结果的 ``step_result.usage``。
    """
    import json as _json

    client, ledger, engine = harness
    engine.step_usage = {
        "model": "priced-model", "prompt_tokens": 1000, "completion_tokens": 500,
    }
    resp = client.post("/api/engine/delegate", json=_body())
    assert resp.status_code == 200, resp.text
    row = ledger.get(resp.json()["delegation_id"])
    usage = _json.loads(row["usage_json"])
    assert usage["prompt_tokens"] == 1000
    assert usage["model"] == "priced-model"


def test_delegate_dag_approve_rejected_node_is_409(harness) -> None:
    """单节点拒绝后，dag approve 不得执行该被拒节点（审批状态机不可绕过）。"""
    client, ledger, engine = harness
    dag_id = client.post(
        "/api/engine/delegate-dag", json=_dag_body([
            _node("a", scopes=[]),
            _node("b", scopes=[]),
        ])
    ).json()["dag_id"]
    rows = ledger.list_by_dag(dag_id)
    by_node = {r["node_id"]: r["delegation_id"] for r in rows}
    # 拒绝节点 a
    resp = client.post(f"/api/engine/delegate/{by_node['a']}/reject")
    assert resp.status_code == 200, resp.text
    # 整链审批必须拒绝执行（被拒节点仍在 DAG 中）
    resp = client.post(f"/api/engine/delegate-dag/{dag_id}/approve")
    assert resp.status_code == 409, resp.text
    assert engine.calls == 0
    # 被拒节点保持 canceled，未被派发
    row_a = ledger.get(by_node["a"])
    assert row_a["status"] == "canceled"
    assert row_a["approval_state"] == "rejected"


def test_execute_dag_refuses_pending_node(harness) -> None:
    """_execute_dag 对未批准节点直接 409，不执行任何节点。"""
    from fastapi import HTTPException

    client, ledger, engine = harness
    dag_id = client.post(
        "/api/engine/delegate-dag", json=_dag_body([_node("a", scopes=[])])
    ).json()["dag_id"]
    # 不走 approve，直接调用 _execute_dag
    from maop.dashboard.routers import engine_router

    with pytest.raises(HTTPException) as exc_info:
        import asyncio

        asyncio.run(engine_router._execute_dag(dag_id, ledger, ""))
    assert exc_info.value.status_code == 409
    assert engine.calls == 0


def test_delegate_dag_query(harness) -> None:
    client, _, _ = harness
    dag_id = client.post("/api/engine/delegate-dag", json=_dag_body([_node("a")])).json()["dag_id"]
    resp = client.get(f"/api/engine/delegate-dags/{dag_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["dag_id"] == dag_id
    assert len(data["nodes"]) == 1


def test_delegate_dag_not_found(harness) -> None:
    client, _, _ = harness
    resp = client.get("/api/engine/delegate-dags/no-such-dag")
    assert resp.status_code == 404


# ── scope 强制语义（切片8：委托 scopes 必须是 subagent 可授权范围的子集）──


def test_delegate_rejects_unauthorized_scope(harness) -> None:
    client, _, engine = harness
    # kilo 授权 read/write/exec，但没有 admin；请求 admin 应被拒绝（403），且不执行
    resp = client.post(
        "/api/engine/delegate", json=_body(delegatee_app="kilo", scopes=["admin"])
    )
    assert resp.status_code == 403, resp.text
    assert engine.calls == 0


def test_delegate_allows_declared_scope(harness) -> None:
    client, _, engine = harness
    # kilo 授权 read/write/exec；请求 write 应放行并执行
    resp = client.post(
        "/api/engine/delegate", json=_body(delegatee_app="kilo", scopes=["write"])
    )
    assert resp.status_code == 200, resp.text
    assert engine.calls == 1


def test_delegate_dag_rejects_unauthorized_scope(harness) -> None:
    client, _, engine = harness
    resp = client.post("/api/engine/delegate-dag", json=_dag_body([
        _node("a", delegatee_app="kilo", scopes=["admin"]),
    ]))
    assert resp.status_code == 403
    assert engine.calls == 0


# ── 委托幂等（切片9：同 idempotency_key 重复提交不重复执行）─────────


def test_delegate_idempotent_replay(harness) -> None:
    client, _, engine = harness
    d1 = client.post("/api/engine/delegate", json=_body(idempotency_key="k1")).json()
    d2 = client.post("/api/engine/delegate", json=_body(idempotency_key="k1")).json()
    assert d1["status"] == "ok"
    assert d2["status"] == "duplicate"
    assert d2["delegation_id"] == d1["delegation_id"]
    assert engine.calls == 1  # 只真正执行一次


def test_delegate_different_idempotency_key(harness) -> None:
    client, _, engine = harness
    d1 = client.post("/api/engine/delegate", json=_body(idempotency_key="k1")).json()
    d2 = client.post("/api/engine/delegate", json=_body(idempotency_key="k2")).json()
    assert d1["delegation_id"] != d2["delegation_id"]
    assert engine.calls == 2


def test_delegate_without_idempotency_key(harness) -> None:
    client, _, engine = harness
    d1 = client.post("/api/engine/delegate", json=_body()).json()
    d2 = client.post("/api/engine/delegate", json=_body()).json()
    assert d1["delegation_id"] != d2["delegation_id"]
    assert engine.calls == 2
