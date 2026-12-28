"""Opt-in owner-only visibility for delegation/DAG read endpoints."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.routers import delegation_stats, engine_router


def _set_owner_only(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    from maop.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "governance_owner_only", enabled)


def _seed(
    ledger: DelegationLedger,
    did: str,
    *,
    who: str = "alice",
    tenant: str = "t1",
    status: str = "compiled",
    dag_id: str = "",
    node_id: str = "",
    parent: str = "",
) -> str:
    spec = DelegationSpec(
        delegation_id=did,
        parent_delegation_id=parent,
        delegator="z",
        delegatee_app="kilo",
        task=f"task-{did}",
        scopes=["read"],
        dag_id=dag_id,
        node_id=node_id,
    )
    return ledger.record(
        spec, status=status, tenant_id=tenant, requested_by=who,
    )


@pytest.fixture
def ledger(tmp_path: Any) -> DelegationLedger:
    return DelegationLedger(tmp_path / "ledger.db")


@pytest.fixture
def client(ledger: DelegationLedger, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    monkeypatch.setattr(delegation_stats, "get_delegation_ledger", lambda: ledger)
    app = FastAPI()

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        raw = request.headers.get("X-Test-Roles", "viewer")
        request.state.auth_roles = [x.strip() for x in raw.split(",") if x.strip()]
        request.state.auth_identity = request.headers.get("X-Test-Identity", "alice")
        request.state.auth_key_id = ""
        request.state.tenant_id = request.headers.get("X-Test-Tenant", "t1")
        return await call_next(request)

    app.include_router(engine_router.router)
    return TestClient(app)


def _h(role: str = "viewer", who: str = "alice", tenant: str = "t1") -> dict[str, str]:
    return {
        "X-Test-Roles": role,
        "X-Test-Identity": who,
        "X-Test-Tenant": tenant,
    }


def test_setting_defaults_off_and_env_can_enable(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config.settings import MAOPSettings

    monkeypatch.delenv("MAOP_GOVERNANCE_OWNER_ONLY", raising=False)
    assert MAOPSettings().governance_owner_only is False
    monkeypatch.setenv("MAOP_GOVERNANCE_OWNER_ONLY", "1")
    assert MAOPSettings().governance_owner_only is True


def test_default_off_keeps_tenant_wide_visibility(
    client: TestClient, ledger: DelegationLedger, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_owner_only(monkeypatch, False)
    _seed(ledger, "alice-d", who="alice", status="completed")
    _seed(ledger, "bob-d", who="bob", status="failed")

    listing = client.get("/api/engine/delegations", headers=_h())
    assert listing.status_code == 200, listing.text
    assert {r["delegation_id"] for r in listing.json()["delegations"]} == {"alice-d", "bob-d"}
    assert client.get("/api/engine/delegations/bob-d", headers=_h()).status_code == 200
    stats = client.get("/api/engine/delegations/stats", headers=_h())
    assert stats.status_code == 200 and stats.json()["total"] == 2


def test_owner_only_list_limit_and_stats_are_filtered_by_actor(
    client: TestClient, ledger: DelegationLedger, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_owner_only(monkeypatch, True)
    _seed(ledger, "alice-one", who="alice", status="completed")
    _seed(ledger, "bob-one", who="bob", status="completed")
    _seed(ledger, "bob-two", who="bob", status="failed")
    _seed(ledger, "no-owner", who="", status="failed")

    own = client.get("/api/engine/delegations?limit=1", headers=_h())
    assert own.status_code == 200, own.text
    assert [r["delegation_id"] for r in own.json()["delegations"]] == ["alice-one"]
    assert own.json()["count"] == 1
    own_stats = client.get("/api/engine/delegations/stats", headers=_h())
    assert own_stats.json() == {
        "total": 1, "completed": 1, "failed": 0, "dispatched": 0,
        "pending_approval": 0, "by_status": {"completed": 1},
    }

    bob = client.get("/api/engine/delegations", headers=_h(who="bob"))
    assert {r["delegation_id"] for r in bob.json()["delegations"]} == {"bob-one", "bob-two"}
    bob_stats = client.get("/api/engine/delegations/stats", headers=_h(who="bob"))
    assert bob_stats.json()["total"] == 2
    assert bob_stats.json()["failed"] == 1

    operator = client.get("/api/engine/delegations", headers=_h(role="operator"))
    assert operator.json()["count"] == 1
    admin = client.get("/api/engine/delegations?limit=10", headers=_h(role="admin"))
    assert admin.json()["count"] == 4
    assert client.get("/api/engine/delegations/stats", headers=_h(role="admin")).json()["total"] == 4
    superadmin = client.get("/api/engine/delegations", headers=_h(role="superadmin"))
    assert superadmin.json()["count"] == 4

    anonymous = client.get("/api/engine/delegations", headers=_h(who=""))
    assert anonymous.json()["count"] == 0
    anonymous_stats = client.get("/api/engine/delegations/stats", headers=_h(who=""))
    assert anonymous_stats.json()["total"] == 0


def test_owner_only_get_and_chain_hide_other_owners(
    client: TestClient, ledger: DelegationLedger, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_owner_only(monkeypatch, True)
    _seed(ledger, "bob-parent", who="bob", status="completed")
    _seed(ledger, "alice-child", who="alice", parent="bob-parent", status="completed")
    _seed(ledger, "bob-d", who="bob", status="completed")
    _seed(ledger, "no-owner", who="", status="failed")

    own = client.get("/api/engine/delegations/alice-child", headers=_h())
    assert own.status_code == 200, own.text
    assert [r["delegation_id"] for r in own.json()["chain"]] == ["alice-child"]
    assert own.json()["delegation"]["delegation_id"] == "alice-child"
    assert client.get("/api/engine/delegations/bob-d", headers=_h()).status_code == 404
    assert client.get("/api/engine/delegations/no-owner", headers=_h()).status_code == 404
    assert client.get(
        "/api/engine/delegations/alice-child", headers=_h(who="")
    ).status_code == 404

    admin = client.get("/api/engine/delegations/alice-child", headers=_h(role="admin"))
    assert admin.status_code == 200, admin.text
    assert [r["delegation_id"] for r in admin.json()["chain"]] == [
        "bob-parent", "alice-child",
    ]
    assert client.get("/api/engine/delegations/no-owner", headers=_h(role="admin")).status_code == 200
    assert client.get(
        "/api/engine/delegations/alice-child", headers=_h(tenant="t2")
    ).status_code == 404


def test_owner_only_dag_read_requires_all_nodes_visible(
    client: TestClient, ledger: DelegationLedger, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_owner_only(monkeypatch, True)
    _seed(ledger, "alice-n1", who="alice", dag_id="dag-a", node_id="n1")
    _seed(ledger, "bob-n1", who="bob", dag_id="dag-b", node_id="n1")
    _seed(ledger, "mixed-a", who="alice", dag_id="dag-mixed", node_id="n1")
    _seed(ledger, "mixed-b", who="bob", dag_id="dag-mixed", node_id="n2")

    own = client.get("/api/engine/delegate-dags/dag-a", headers=_h())
    assert own.status_code == 200, own.text
    assert [r["delegation_id"] for r in own.json()["nodes"]] == ["alice-n1"]
    assert client.get("/api/engine/delegate-dags/dag-b", headers=_h()).status_code == 404
    assert client.get("/api/engine/delegate-dags/dag-mixed", headers=_h()).status_code == 404

    admin = client.get("/api/engine/delegate-dags/dag-b", headers=_h(role="admin"))
    assert admin.status_code == 200, admin.text
    assert [r["delegation_id"] for r in admin.json()["nodes"]] == ["bob-n1"]
    mixed_admin = client.get("/api/engine/delegate-dags/dag-mixed", headers=_h(role="admin"))
    assert mixed_admin.status_code == 200, mixed_admin.text
    assert mixed_admin.json()["nodes"]


def test_ledger_filters_owner_before_limit_and_in_stats(ledger: DelegationLedger) -> None:
    _seed(ledger, "a1", who="alice", status="completed")
    _seed(ledger, "b1", who="bob", status="completed")
    _seed(ledger, "b2", who="bob", status="failed")

    rows = ledger.list_recent(limit=1, tenant_id="t1", requested_by="alice")
    assert [r["delegation_id"] for r in rows] == ["a1"]
    assert ledger.stats("t1", requested_by="alice")["total"] == 1
    assert ledger.stats("t1", requested_by="bob")["total"] == 2
    assert ledger.stats("t2", requested_by="alice")["total"] == 0
