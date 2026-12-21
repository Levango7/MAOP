"""stale dispatched 收敛回归（2026-12-15）。

背景：执行器死亡（进程被杀 / 协程被取消）后委托永远停在 dispatched，且仍占着
idempotency_key（同键重试被 duplicate 永久阻塞）。三个收敛入口：

- ``cancel_dispatched``            人工取消（CAS：dispatched→canceled）
- ``reconcile_dispatched_on_startup``  重启对账（单进程模型下执行上下文已消失）
- ``sweep_stale_dispatched``       周期清扫（updated + timeout + grace 已过）

共同契约：只动 status='dispatched'（pending_approval / compiled / 终态不动）；
收敛后清空 idempotency_key。
"""

from __future__ import annotations

import sqlite3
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
    status: str = "dispatched",
    key: str = "k1",
    timeout: int = 300,
    tenant: str = "",
    scopes: list[str] | None = None,
) -> str:
    """登记一条指定 status 的委托（scopes 非空 ⇒ approval not_required）。"""
    spec = DelegationSpec(
        delegation_id=did,
        delegator="cli",
        delegatee_app="opencode",
        task="t",
        scopes=["read"] if scopes is None else scopes,
        timeout=timeout,
        idempotency_key=key,
    )
    return ledger.record(spec, status=status, tenant_id=tenant)


def _age_updated(ledger: DelegationLedger, did: str, seconds_ago: int) -> None:
    """把 updated 改为 N 秒前（模拟执行已开始 N 秒）。"""
    with sqlite3.connect(str(ledger._db_path)) as conn:
        conn.execute(
            "UPDATE delegation_ledger SET updated = datetime('now', ?) "
            "WHERE delegation_id = ?",
            (f"-{seconds_ago} seconds", did),
        )


# ── cancel_dispatched（CAS 人工取消）──────────────────────────────────


def test_cancel_dispatched_wins_and_clears_idempotency_key(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "d1")
    assert ledger.cancel_dispatched("d1") is True
    row = ledger.get("d1")
    assert row["status"] == "canceled"
    assert row["idempotency_key"] == ""
    # 同键重试不再被 duplicate 阻塞
    assert ledger.find_by_idempotency_key("k1") is None


def test_cancel_dispatched_second_call_loses(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "d1")
    assert ledger.cancel_dispatched("d1") is True
    assert ledger.cancel_dispatched("d1") is False  # 终态不可再迁移


def test_cancel_dispatched_rejects_terminal_and_pending(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "done", status="completed")
    _make(ledger, "fail", status="failed", key="k2")
    _make(ledger, "wait", status="compiled", key="k3")  # 等审批是合法长期态
    for did in ("done", "fail", "wait"):
        assert ledger.cancel_dispatched(did) is False, did


def test_cancel_dispatched_respects_tenant(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "d1", tenant="tenant-a")
    assert ledger.cancel_dispatched("d1", "tenant-b") is False
    assert ledger.cancel_dispatched("d1", "tenant-a") is True


# ── reconcile_dispatched_on_startup（重启对账）─────────────────────────


def test_reconcile_only_dispatched(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "orphan", key="k1")
    _make(ledger, "wait", status="compiled", key="k2")
    _make(ledger, "done", status="completed", key="k3")
    assert ledger.reconcile_dispatched_on_startup() == 1
    assert ledger.get("orphan")["status"] == "failed"
    assert ledger.get("orphan")["idempotency_key"] == ""
    assert ledger.get("wait")["status"] == "compiled"
    assert ledger.get("done")["status"] == "completed"
    assert ledger.find_by_idempotency_key("k1") is None


def test_reconcile_is_idempotent(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "orphan")
    assert ledger.reconcile_dispatched_on_startup() == 1
    assert ledger.reconcile_dispatched_on_startup() == 0


def test_reconcile_ready_on_startup_recovers_post_approval_crash(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "notreq", status="compiled", key="k1")
    _make(ledger, "approved", status="compiled", key="k2", scopes=[])
    assert ledger.transition_if_pending("approved", "approved", "", actor="alice")
    _make(ledger, "waiting", status="compiled", key="k3", scopes=[])
    _make(ledger, "rejected", status="compiled", key="k6", scopes=[])
    assert ledger.transition_if_pending("rejected", "rejected", "", actor="bob")
    _make(ledger, "running", status="dispatched", key="k4")
    _make(ledger, "done", status="completed", key="k5")
    assert ledger.reconcile_ready_on_startup() == 3
    for did in ("notreq", "approved"):
        assert ledger.get(did)["status"] == "failed"
        assert ledger.get(did)["idempotency_key"] == ""
    assert ledger.get("waiting")["status"] == "compiled"
    assert ledger.get("waiting")["idempotency_key"] == "k3"
    assert ledger.get("rejected")["status"] == "canceled"
    assert ledger.get("rejected")["idempotency_key"] == ""
    assert ledger.get("running")["status"] == "dispatched"
    assert ledger.get("done")["status"] == "completed"


def test_sweep_stale_ready_respects_timeout_and_pending(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "old-notreq", status="compiled", key="k1", timeout=300)
    _make(ledger, "old-approved", status="compiled", key="k2", timeout=300, scopes=[])
    assert ledger.transition_if_pending("old-approved", "approved", "", actor="alice")
    _make(ledger, "old-pending", status="compiled", key="k3", timeout=300, scopes=[])
    _make(ledger, "old-rejected", status="compiled", key="k5", timeout=300, scopes=[])
    assert ledger.transition_if_pending("old-rejected", "rejected", "", actor="bob")
    _make(ledger, "fresh-notreq", status="compiled", key="k4", timeout=300)
    for did in ("old-notreq", "old-approved", "old-pending", "old-rejected"):
        _age_updated(ledger, did, 600)
    _age_updated(ledger, "fresh-notreq", 60)
    assert ledger.sweep_stale_ready(grace_seconds=60) == 3
    for did in ("old-notreq", "old-approved"):
        assert ledger.get(did)["status"] == "failed"
        assert ledger.get(did)["idempotency_key"] == ""
    assert ledger.get("old-pending")["status"] == "compiled"
    assert ledger.get("old-pending")["idempotency_key"] == "k3"
    assert ledger.get("old-rejected")["status"] == "canceled"
    assert ledger.get("old-rejected")["idempotency_key"] == ""
    assert ledger.get("fresh-notreq")["status"] == "compiled"


# ── sweep_stale_dispatched（timeout + grace 推算）──────────────────────


def test_sweep_reaps_only_past_timeout_plus_grace(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "stale", key="k1", timeout=300)      # 300+60=360s 后算 stale
    _make(ledger, "fresh", key="k2", timeout=300)
    _make(ledger, "short", key="k3", timeout=10)        # 10+60=70s
    _age_updated(ledger, "stale", 600)                  # 10 分钟前 → 应回收
    _age_updated(ledger, "fresh", 60)                   # 1 分钟前 → 不动
    _age_updated(ledger, "short", 120)                  # 2 分钟前 → 应回收

    assert ledger.sweep_stale_dispatched(grace_seconds=60) == 2
    assert ledger.get("stale")["status"] == "failed"
    assert ledger.get("stale")["idempotency_key"] == ""
    assert ledger.get("fresh")["status"] == "dispatched"
    assert ledger.get("fresh")["idempotency_key"] == "k2"
    assert ledger.get("short")["status"] == "failed"


def test_sweep_ignores_pending_and_terminal(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _make(ledger, "wait", status="compiled", key="k1")
    _make(ledger, "done", status="completed", key="k2")
    _age_updated(ledger, "wait", 10_000)
    _age_updated(ledger, "done", 10_000)
    assert ledger.sweep_stale_dispatched(grace_seconds=60) == 0


# ── API: POST /api/engine/delegate/{id}/cancel ─────────────────────────


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> tuple[TestClient, DelegationLedger]:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)

    app = FastAPI()

    @app.middleware("http")
    async def _inject_admin(request, call_next):
        request.state.auth_roles = ["admin"]
        return await call_next(request)

    app.include_router(engine_router.router)  # router 自带 prefix=/api/engine
    return TestClient(app), ledger


def test_cancel_endpoint_dispatched_200_then_409(harness: tuple[TestClient, DelegationLedger]) -> None:
    client, ledger = harness
    _make(ledger, "d1")
    resp = client.post("/api/engine/delegate/d1/cancel")
    assert resp.status_code == 200
    assert resp.json()["status"] == "canceled"
    assert ledger.get("d1")["status"] == "canceled"
    # 重复取消 → 409（终态）
    assert client.post("/api/engine/delegate/d1/cancel").status_code == 409


def test_cancel_endpoint_unknown_404(harness: tuple[TestClient, DelegationLedger]) -> None:
    client, _ = harness
    assert client.post("/api/engine/delegate/nope/cancel").status_code == 404


def test_cancel_endpoint_completed_409(harness: tuple[TestClient, DelegationLedger]) -> None:
    client, ledger = harness
    _make(ledger, "done", status="completed")
    assert client.post("/api/engine/delegate/done/cancel").status_code == 409
