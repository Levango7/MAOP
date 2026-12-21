"""Governance lifecycle events must land in the enterprise hash-chained audit store."""

from __future__ import annotations

import pytest

pytest.importorskip("maop.enterprise.audit", reason="enterprise audit store required")

from maop.config.edition import Edition, reset_edition, set_edition
from maop.core.agent.delegation.spec import DelegationSpec
from maop.dashboard.services.delegation_governance import emit_delegation_event


@pytest.fixture(autouse=True)
def _enterprise_edition():
    set_edition(Edition.ENTERPRISE)
    yield
    reset_edition()


def test_governance_event_is_mirrored_to_hash_chain(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
    from maop.dashboard.services import observability_service as obs

    monkeypatch.setattr(obs, "_enterprise_logger", None)
    spec = DelegationSpec(
        delegator="zcode", delegatee_app="kilo", task="t", scopes=["read"],
        trace_id="trace-audit", dag_id="dag-a", node_id="n1",
    )
    emit_delegation_event(
        spec, "approval_recorded", {"decision": "approved", "actor": "bob"},
        tenant_id="tenant-a",
    )

    audit = obs._enterprise_logger
    assert audit is not None
    events = [e for e in audit._events if e.category == "delegation"]
    assert len(events) == 1
    event = events[0]
    assert event.actor == "bob"
    assert event.tenant_id == "tenant-a"
    assert event.resource == spec.delegation_id
    assert event.detail == "approval_recorded"
    assert event.category == "delegation"
    assert "delegation" in event.tags
    assert event.metadata["delegation_id"] == spec.delegation_id
    assert event.metadata["decision"] == "approved"

    ok, message = audit._sqlite.verify_chain()
    assert ok, message


def test_enterprise_mirror_uses_rejected_failure_result(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
    from maop.dashboard.services import observability_service as obs

    monkeypatch.setattr(obs, "_enterprise_logger", None)
    spec = DelegationSpec(delegator="zcode", delegatee_app="kilo", task="t", scopes=[])
    emit_delegation_event(
        spec, "approval_recorded", {"decision": "rejected", "actor": "carol"},
        tenant_id="tenant-b",
    )
    event = next(e for e in obs._enterprise_logger._events if e.category == "delegation")
    assert event.result == "failure"
    assert event.tenant_id == "tenant-b"


def test_http_write_is_mirrored_to_hash_chain(monkeypatch, tmp_path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from maop.core.security.middleware import AuditMiddleware
    from maop.dashboard.services import observability_service as obs

    monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(obs, "_enterprise_logger", None)
    app = FastAPI()

    @app.post("/api/probe-write")
    async def _write() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/probe-read")
    async def _read() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(AuditMiddleware, enabled=True)

    @app.middleware("http")
    async def _state(request, call_next):
        request.state.auth_identity = "alice"
        request.state.auth_roles = ["operator"]
        request.state.tenant_id = "tenant-write"
        return await call_next(request)

    with TestClient(app) as client:
        assert client.post("/api/probe-write").status_code == 200
        assert client.get("/api/probe-read").status_code == 200

    audit = obs._enterprise_logger
    assert audit is not None
    events = [e for e in audit._events if e.category == "http_write"]
    assert len(events) == 1
    event = events[0]
    assert event.action.value == "api_call"
    assert event.actor == "alice"
    assert event.tenant_id == "tenant-write"
    assert event.resource == "/api/probe-write"
    assert event.metadata["http_method"] == "POST"
    assert event.metadata["status_code"] == 200
    assert "operator" in event.metadata["roles"]
    ok, message = audit._sqlite.verify_chain()
    assert ok, message
