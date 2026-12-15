"""治理记分牌 stats 回归（2026-12-16）。

覆盖：
- ledger.stats 聚合（按状态计数 / 待审批 / 租户范围）；
- GET /api/engine/delegations/stats 端点；
- **路由顺序回归**：stats 注册在 ``/delegations/{delegation_id}`` 之前，
  否则 "stats" 会被路径参数捕获成 id（返回 404/明细而非统计）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.routers import engine_router


def _ledger(tmp_path: Path) -> DelegationLedger:
    return DelegationLedger(tmp_path / "ledger.db")


def _make(
    ledger: DelegationLedger,
    did: str,
    *,
    status: str = "completed",
    scopes: list[str] | None = None,
    tenant: str = "",
) -> str:
    """登记一笔委托；scopes 为空 ⇒ approval_state=pending（用于待审批计数）。"""
    spec = DelegationSpec(
        delegation_id=did,
        delegator="cli",
        delegatee_app="opencode",
        task="t",
        scopes=scopes if scopes is not None else ["read"],
        timeout=300,
    )
    return ledger.record(spec, status=status, tenant_id=tenant)


# ── ledger.stats ──────────────────────────────────────────────────────


def test_stats_counts_by_status_and_pending(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "c1", status="completed")
    _make(ledger, "c2", status="completed")
    _make(ledger, "c3", status="completed")
    _make(ledger, "f1", status="failed")
    _make(ledger, "d1", status="dispatched")
    _make(ledger, "p1", status="compiled", scopes=[])  # pending 审批

    s = ledger.stats()
    assert s["total"] == 6
    assert s["completed"] == 3
    assert s["failed"] == 1
    assert s["dispatched"] == 1
    assert s["pending_approval"] == 1
    assert s["by_status"] == {"completed": 3, "failed": 1, "dispatched": 1, "compiled": 1}


def test_stats_empty_ledger(tmp_path: Path) -> None:
    s = _ledger(tmp_path).stats()
    assert s == {
        "total": 0,
        "by_status": {},
        "completed": 0,
        "failed": 0,
        "dispatched": 0,
        "pending_approval": 0,
    }


def test_stats_tenant_scope(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "a1", status="completed", tenant="tenant-a")
    _make(ledger, "a2", status="completed", tenant="tenant-a")
    _make(ledger, "b1", status="failed", tenant="tenant-b")

    assert ledger.stats("tenant-a")["total"] == 2
    assert ledger.stats("tenant-a")["completed"] == 2
    assert ledger.stats("tenant-a")["failed"] == 0
    assert ledger.stats("tenant-b")["total"] == 1
    assert ledger.stats("tenant-b")["failed"] == 1
    # 空租户 = 个人版不过滤（全量）
    assert ledger.stats()["total"] == 3


# ── API：GET /api/engine/delegations/stats ─────────────────────────────


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> tuple[TestClient, DelegationLedger]:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    # stats handler 直接走 services 工厂（不经过 engine_router._get_ledger）。
    from maop.dashboard.routers import delegation_stats

    monkeypatch.setattr(delegation_stats, "get_delegation_ledger", lambda: ledger)

    app = FastAPI()

    @app.middleware("http")
    async def _inject_admin(request, call_next):
        request.state.auth_roles = ["admin"]
        return await call_next(request)

    app.include_router(engine_router.router)  # router 自带 prefix=/api/engine
    return TestClient(app), ledger


def test_stats_endpoint_returns_aggregate(harness: tuple[TestClient, DelegationLedger]) -> None:
    client, ledger = harness
    _make(ledger, "c1", status="completed")
    _make(ledger, "f1", status="failed")
    _make(ledger, "p1", status="compiled", scopes=[])

    resp = client.get("/api/engine/delegations/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert body["completed"] == 1
    assert body["failed"] == 1
    assert body["pending_approval"] == 1


def test_stats_route_is_not_captured_as_delegation_id(
    harness: tuple[TestClient, DelegationLedger],
) -> None:
    """路由顺序回归：若 {id} 抢先注册，"stats" 会被当 id ⇒ 404。"""
    client, _ = harness
    resp = client.get("/api/engine/delegations/stats")
    assert resp.status_code == 200
    assert "total" in resp.json()
