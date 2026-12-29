"""B+C 钉测：委托链租户隔离（tenant_id）+ usage 成本快照（usage_json）。

B：认证上下文注入 ``request.state.tenant_id`` 后——委托的写/读/审批/列表全链
按租户过滤；跨租户 id 视为不存在（404）；幂等键租户内唯一；父链在租户边界
截断。个人版空串租户不参与过滤（既有行为不变，见 test_delegate_endpoint）。

C：单笔委托完成后把 ``MaopResult.usage`` 快照记进 ledger（usage_json）。
DAG 的 usage 是整单聚合、逐节点归属需 per-step usage 协议，暂留边界。
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.routers import engine_router


class _FakeResult:
    def __init__(self, steps: list[Any] | None = None, usage: dict[str, int] | None = None) -> None:
        self.success = True
        self.trace_id = "t-tenant"
        self.usage = usage
        self.model = "m1"
        self.steps = steps or [
            SimpleNamespace(id="step", output="report", error="", exit_code=0)
        ]

    def model_dump(self) -> dict[str, Any]:
        return {"success": True, "trace_id": self.trace_id, "usage": self.usage}


class _FakeEngine:
    def __init__(self, usage: dict[str, int] | None = None) -> None:
        self.calls = 0
        self.usage = usage

    async def run(self, **kwargs: Any) -> _FakeResult:
        self.calls += 1
        steps = kwargs.get("steps") or []
        # 真契约：usage 在 StepResult.usage 上（engine_router._execute_spec 读
        # step_result.usage）；model 由 _default_step_executor 并入 usage。
        step_usage = {**self.usage, "model": "m1"} if self.usage else None
        step_results = [
            SimpleNamespace(
                id=s.id, output=f"{s.id}-out", error="", exit_code=0, usage=step_usage,
            )
            for s in steps
        ]
        return _FakeResult(step_results, usage=self.usage)


@pytest.fixture
def harness(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> tuple[TestClient, DelegationLedger, _FakeEngine]:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    engine = _FakeEngine(
        usage={"total_tokens": 123, "input_tokens": 100, "output_tokens": 23}
    )
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: engine)

    app = FastAPI()

    @app.middleware("http")
    async def _inject_identity(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        # 测试从 header 注入租户（真实环境由认证中间件按凭据注入）。
        request.state.tenant_id = request.headers.get("X-Test-Tenant", "")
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


# ── B：租户隔离 ────────────────────────────────────────────────


def test_tenant_recorded_and_cross_tenant_is_404(harness) -> None:
    client, ledger, _ = harness
    resp = client.post(
        "/api/engine/delegate", json=_body(), headers={"X-Test-Tenant": "tenant-a"}
    )
    assert resp.status_code == 200, resp.text
    did = resp.json()["delegation_id"]
    assert ledger.get(did)["tenant_id"] == "tenant-a"
    # 同租户可见
    assert (
        client.get(
            f"/api/engine/delegations/{did}", headers={"X-Test-Tenant": "tenant-a"}
        ).status_code
        == 200
    )
    # 跨租户：详情/审批/拒绝全部 404（视为不存在）
    assert (
        client.get(
            f"/api/engine/delegations/{did}", headers={"X-Test-Tenant": "tenant-b"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/engine/delegate/{did}/reject", headers={"X-Test-Tenant": "tenant-b"}
        ).status_code
        == 404
    )


def test_tenant_list_isolation(harness) -> None:
    client, _, _ = harness
    client.post("/api/engine/delegate", json=_body(), headers={"X-Test-Tenant": "tenant-a"})
    a = client.get("/api/engine/delegations", headers={"X-Test-Tenant": "tenant-a"}).json()
    b = client.get("/api/engine/delegations", headers={"X-Test-Tenant": "tenant-b"}).json()
    assert a["count"] == 1
    assert b["count"] == 0


def test_idempotency_key_is_tenant_scoped(harness) -> None:
    client, _, engine = harness
    h_a = {"X-Test-Tenant": "tenant-a"}
    h_b = {"X-Test-Tenant": "tenant-b"}
    r1 = client.post("/api/engine/delegate", json=_body(idempotency_key="k1"), headers=h_a)
    r2 = client.post("/api/engine/delegate", json=_body(idempotency_key="k1"), headers=h_b)
    assert r1.json()["status"] == "ok"
    # 不同租户同键 ⇒ 各自独立（不 duplicate），两次都执行
    assert r2.json()["status"] == "ok"
    assert engine.calls == 2
    # 同租户重放 ⇒ duplicate，不执行
    r3 = client.post("/api/engine/delegate", json=_body(idempotency_key="k1"), headers=h_a)
    assert r3.json()["status"] == "duplicate"
    assert engine.calls == 2


def test_dag_tenant_isolation(harness) -> None:
    client, _, _ = harness
    h_a = {"X-Test-Tenant": "tenant-a"}
    body = {
        "delegator": "zcode",
        "nodes": [
            {"node_id": "plan", "delegatee_app": "kilo", "task": "plan", "scopes": ["read"]},
        ],
    }
    resp = client.post("/api/engine/delegate-dag", json=body, headers=h_a)
    assert resp.status_code == 200, resp.text
    dag_id = resp.json()["dag_id"]
    assert (
        client.get(f"/api/engine/delegate-dags/{dag_id}", headers=h_a).status_code == 200
    )
    assert (
        client.get(
            f"/api/engine/delegate-dags/{dag_id}", headers={"X-Test-Tenant": "tenant-b"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/engine/delegate-dag/{dag_id}/approve",
            headers={"X-Test-Tenant": "tenant-b"},
        ).status_code
        == 404
    )


def test_ledger_chain_stops_at_tenant_boundary(harness) -> None:
    """父链节点属别的租户时，链在边界截断（不跨租户回溯）。"""
    _, ledger, _ = harness
    root = DelegationSpec(delegator="a", delegatee_app="kilo", task="root")
    child = DelegationSpec(
        delegator="a", delegatee_app="kilo", task="child",
        parent_delegation_id=root.delegation_id,
    )
    ledger.record(root, tenant_id="tenant-a")
    ledger.record(child, tenant_id="tenant-b")
    chain = ledger.chain(child.delegation_id, tenant_id="tenant-b")
    assert [r["delegation_id"] for r in chain] == [child.delegation_id]
    # 无租户过滤（个人版）时链完整
    assert [r["delegation_id"] for r in ledger.chain(child.delegation_id)] == [
        root.delegation_id, child.delegation_id,
    ]


# ── C：usage 快照 ─────────────────────────────────────────────


def test_usage_snapshot_recorded_on_completion(harness) -> None:
    client, ledger, _ = harness
    resp = client.post(
        "/api/engine/delegate", json=_body(), headers={"X-Test-Tenant": "tenant-a"}
    )
    assert resp.status_code == 200, resp.text
    did = resp.json()["delegation_id"]
    row = ledger.get(did)
    assert row["status"] == "completed"
    usage = json.loads(row["usage_json"])
    assert usage["total_tokens"] == 123
    assert usage["input_tokens"] == 100


def test_usage_absent_keeps_column_empty(harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """引擎没回 usage 时不写空 JSON（NULL/空串都表示无快照，保持诚实空值）。"""
    client, ledger, _ = harness
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _FakeEngine(usage=None))
    resp = client.post("/api/engine/delegate", json=_body())
    assert resp.status_code == 200, resp.text
    row = ledger.get(resp.json()["delegation_id"])
    assert not row["usage_json"]


# ── C：detail 端点成本现算 ─────────────────────────────────────


def test_detail_exposes_cost_usd(harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """usage 快照带 model → detail 端点按定价现算 cost_usd。"""
    client, ledger, _ = harness
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry",
        lambda **kw: SimpleNamespace(
            get_model=lambda name: SimpleNamespace(
                cost_per_1k_input=0.001, cost_per_1k_output=0.002
            )
        ),
    )
    h = {"X-Test-Tenant": "tenant-a"}
    resp = client.post("/api/engine/delegate", json=_body(), headers=h)
    assert resp.status_code == 200, resp.text
    did = resp.json()["delegation_id"]
    usage = json.loads(ledger.get(did)["usage_json"])
    assert usage["model"] == "m1"  # 执行上下文模型随快照落链
    detail = client.get(f"/api/engine/delegations/{did}", headers=h).json()
    # 0.001*100/1000 + 0.002*23/1000 = 0.000146
    assert detail["cost_usd"] == pytest.approx(0.000146, abs=1e-9)


def test_detail_unpriced_when_model_missing(harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """模型不在定价表 ⇒ cost_usd 为 None（未计价，不是 $0）。"""
    client, _, _ = harness
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry",
        lambda **kw: SimpleNamespace(get_model=lambda name: None),
    )
    h = {"X-Test-Tenant": "tenant-a"}
    did = client.post("/api/engine/delegate", json=_body(), headers=h).json()["delegation_id"]
    detail = client.get(f"/api/engine/delegations/{did}", headers=h).json()
    assert detail["cost_usd"] is None


# ── 旧库升级（B+C 迁移）────────────────────────────────────────


def test_old_schema_upgrade_adds_columns_and_keeps_data(tmp_path: Any) -> None:
    """旧库（无 tenant_id/usage_json）打开后列补齐、旧数据保留、重复打开幂等。"""
    from maop.core.backends.db_utils import sqlite_connect

    db = tmp_path / "old.db"
    with sqlite_connect(str(db)) as conn:
        conn.executescript(
            """
            CREATE TABLE delegation_ledger (
              delegation_id TEXT PRIMARY KEY, parent_delegation_id TEXT, delegator TEXT,
              delegatee_app TEXT, delegatee_subagent TEXT, task TEXT, scopes TEXT,
              approval_state TEXT, status TEXT, artifact_id TEXT, artifact_owner TEXT,
              trace_id TEXT, timeout INT, depends_on TEXT, workdir TEXT, dag_id TEXT,
              node_id TEXT, idempotency_key TEXT,
              created TEXT DEFAULT (datetime('now')), updated TEXT DEFAULT (datetime('now'))
            );
            INSERT INTO delegation_ledger (delegation_id, status)
            VALUES ('legacy-1', 'completed');
            """
        )
    ledger = DelegationLedger(db)  # 打开即升级
    row = ledger.get("legacy-1")
    assert row is not None and row["status"] == "completed"  # 旧数据保留
    assert not row["tenant_id"]  # 旧数据 = 个人版空租户
    assert not row["usage_json"]
    # 再打开一次（迁移幂等，不重复 ALTER 报错）
    DelegationLedger(db)
    assert ledger.get("legacy-1")["status"] == "completed"
