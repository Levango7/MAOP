"""Agent Card 能力目录与委托统一事件钉测。

验证：agents.yaml 的 subagents 段加载、默认卡退化、能力校验（unknown app/
unknown subagent/unhealthy）、委托生命周期事件（spec_compiled/
approval_required/dispatched/artifact_recorded）写入 run_events。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.agent_card import load_agent_cards
from maop.core.agent.delegation.ledger import DelegationLedger
from maop.dashboard.routers import engine_router


def test_load_agent_cards_with_declared_subagents() -> None:
    from maop.core.backends.db_utils import find_project_root

    cards = load_agent_cards(str(find_project_root() / "config" / "agents.yaml"))
    assert "kilo" in cards
    kilo = cards["kilo"]
    assert kilo.runtime == "cli"
    assert kilo.cli == "kilo"
    default = kilo.find_subagent("")
    assert default is not None
    assert default.id == "default"
    assert default.free is True
    assert default.healthy is True
    assert "review" in default.capabilities
    # 未声明 subagents 段的应用退化为单默认卡
    other = cards.get("cloudbase")
    if other is not None:
        assert other.find_subagent("").id == "default"


def test_find_subagent_by_id_and_missing() -> None:
    from maop.core.backends.db_utils import find_project_root

    cards = load_agent_cards(str(find_project_root() / "config" / "agents.yaml"))
    kilo = cards["kilo"]
    assert kilo.find_subagent("default").id == "default"
    assert kilo.find_subagent("no-such") is None


# ── 端点：能力校验与统一事件 ─────────────────────────────────


class _FakeResult:
    def __init__(self) -> None:
        self.success = True
        self.trace_id = "t-card"
        self.steps = [SimpleNamespace(output="report", error="")]

    def model_dump(self) -> dict[str, Any]:
        return {"success": True}


class _FakeEngine:
    async def run(self, **kwargs: Any) -> _FakeResult:
        return _FakeResult()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _FakeEngine())
    # 事件隔离到临时库（不写共享 run_events）
    from maop.core import run_events as re_mod
    monkeypatch.setattr(re_mod, "get_db_path", lambda *a, **kw: tmp_path / "events.db")

    app = FastAPI()

    @app.middleware("http")
    async def _inject_admin(request, call_next):
        request.state.auth_roles = ["admin"]
        return await call_next(request)

    app.include_router(engine_router.router)
    return TestClient(app)


def _body(**kw: Any) -> dict[str, Any]:
    base = {"delegator": "zcode", "delegatee_app": "kilo", "task": "t", "scopes": ["read"]}
    base.update(kw)
    return base


def test_unknown_delegatee_app_rejected(client: TestClient) -> None:
    resp = client.post("/api/engine/delegate", json=_body(delegatee_app="no-such-app"))
    assert resp.status_code == 400


def test_unknown_subagent_rejected(client: TestClient) -> None:
    resp = client.post("/api/engine/delegate", json=_body(delegatee_subagent="no-such"))
    assert resp.status_code == 400


def test_delegate_emits_lifecycle_events(client: TestClient, tmp_path: Any) -> None:
    from maop.core.run_events import fetch_run_events

    resp = client.post("/api/engine/delegate", json=_body())
    assert resp.status_code == 200, resp.text
    events = fetch_run_events(resp.json()["delegation_id"])
    kinds = [e["kind"] for e in events]
    assert "spec_compiled" in kinds
    assert "dispatched" in kinds
    assert "artifact_recorded" in kinds


def test_pending_emits_approval_required(client: TestClient) -> None:
    from maop.core.run_events import fetch_run_events

    resp = client.post("/api/engine/delegate", json=_body(scopes=[]))
    assert resp.json()["status"] == "pending_approval"
    events = fetch_run_events(resp.json()["delegation_id"])
    kinds = [e["kind"] for e in events]
    assert "spec_compiled" in kinds
    assert "approval_required" in kinds
    assert "dispatched" not in kinds  # 未审批不得派发
