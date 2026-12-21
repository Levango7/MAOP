"""DB-level idempotency + DAG all-or-nothing registration."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.routers import engine_router


def test_unique_index_blocks_duplicate_idempotency_key(tmp_path) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    first = DelegationSpec(delegator="z", delegatee_app="kilo", task="a", scopes=["read"],
                           idempotency_key="same-key")
    second = DelegationSpec(delegator="z", delegatee_app="kilo", task="b", scopes=["read"],
                            idempotency_key="same-key")
    ledger.record(first)
    with pytest.raises(sqlite3.IntegrityError):
        ledger.record(second)
    assert ledger.find_by_idempotency_key("same-key")["delegation_id"] == first.delegation_id


def test_record_or_get_race_returns_single_winning_row(tmp_path) -> None:
    db = tmp_path / "ledger.db"
    ledger = DelegationLedger(db)
    specs = [
        DelegationSpec(delegator="z", delegatee_app="kilo", task=f"t{i}", scopes=["read"],
                       idempotency_key="race")
        for i in range(8)
    ]

    def _try(spec: DelegationSpec) -> tuple[bool, Any]:
        return DelegationLedger(db).record_or_get(spec)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_try, specs))
    winner_index = next(i for i, r in enumerate(results) if r[0])
    losers = [r for r in results if not r[0]]
    assert sum(1 for r in results if r[0]) == 1
    assert len(losers) == 7
    winning_id = specs[winner_index].delegation_id
    assert all(r[1]["delegation_id"] == winning_id for r in losers)
    assert len(ledger.list_recent(limit=10)) == 1


def test_dag_validation_failure_leaves_no_partial_nodes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    app = FastAPI()

    @app.middleware("http")
    async def _admin(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.auth_identity = "alice"
        request.state.tenant_id = ""
        return await call_next(request)

    app.include_router(engine_router.router)
    body = {
        "delegator": "z",
        "nodes": [
            {"node_id": "n1", "delegatee_app": "kilo", "task": "ok", "scopes": ["read"]},
            {"node_id": "n2", "delegatee_app": "not-a-real-app", "task": "bad", "scopes": ["read"]},
        ],
    }
    resp = TestClient(app).post("/api/engine/delegate-dag", json=body)
    assert resp.status_code == 400
    assert ledger.list_recent(limit=10) == []


def test_record_many_rolls_back_when_first_node_key_conflicts(tmp_path) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    prior = DelegationSpec(delegator="z", delegatee_app="kilo", task="prior", scopes=["read"],
                           idempotency_key="k1")
    ledger.record(prior)
    specs = [
        DelegationSpec(delegator="z", delegatee_app="kilo", task="new", scopes=["read"],
                       dag_id="d1", node_id="n1", idempotency_key="k1"),
        DelegationSpec(delegator="z", delegatee_app="kilo", task="new2", scopes=["read"],
                       dag_id="d1", node_id="n2"),
    ]
    created, existing = ledger.record_many_or_get(specs)
    assert created is False
    assert existing is not None and existing["delegation_id"] == prior.delegation_id
    assert ledger.list_by_dag("d1") == []
