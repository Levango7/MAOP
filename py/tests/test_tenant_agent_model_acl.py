"""Per-tenant agent/model ACL: policy service, admin API, dispatcher hooks."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.tenant.context import current_tenant, tenant_context
from maop.dashboard.services import tenant_service


class _StubTenant:
    def __init__(self, tenant_id: str, metadata: Any) -> None:
        self.tenant_id = tenant_id
        self.metadata = metadata

    def model_dump(self) -> dict[str, Any]:
        return {"tenant_id": self.tenant_id, "metadata": self.metadata}


class _StubManager:
    def __init__(self, tenants: dict[str, _StubTenant]) -> None:
        self.tenants = tenants

    def get_tenant(self, tenant_id: str) -> _StubTenant | None:
        return self.tenants.get(tenant_id)

    def update_tenant(self, tenant_id: str, **kwargs: Any) -> _StubTenant:
        tenant = self.tenants[tenant_id]
        tenant.metadata = kwargs["metadata"]
        return tenant

    def list_tenants(self) -> list[_StubTenant]:
        return list(self.tenants.values())


def _settings(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    from maop.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "tenant_acl_enforce", enabled)


def _enterprise(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "maop.config.edition.has_feature", lambda flag: True
    )


def _manager(monkeypatch: pytest.MonkeyPatch, metadata: Any) -> _StubManager:
    mgr = _StubManager({"t1": _StubTenant("t1", metadata)})
    monkeypatch.setattr(tenant_service, "try_get_manager", lambda: mgr)
    return mgr


def _agent_policy(monkeypatch: pytest.MonkeyPatch, **metadata: Any) -> None:
    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    _manager(monkeypatch, metadata)


def test_setting_defaults_off_and_env_can_enable(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config.settings import MAOPSettings

    monkeypatch.delenv("MAOP_TENANT_ACL_ENFORCE", raising=False)
    assert MAOPSettings().tenant_acl_enforce is False
    monkeypatch.setenv("MAOP_TENANT_ACL_ENFORCE", "1")
    assert MAOPSettings().tenant_acl_enforce is True


def test_policy_check_is_noop_when_ui_disabled_or_not_enterprise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _settings(monkeypatch, False)
    _enterprise(monkeypatch)
    _manager(monkeypatch, {"allowed_agents": ["kilo"]})
    assert tenant_service.tenant_policy_block_reason("t1", "blocked") is None

    _settings(monkeypatch, True)
    monkeypatch.setattr("maop.config.edition.has_feature", lambda flag: False)
    assert tenant_service.tenant_policy_block_reason("t1", "blocked") is None


def test_agent_allowlist_blocks_unlisted_agents(monkeypatch: pytest.MonkeyPatch) -> None:
    _agent_policy(monkeypatch, allowed_agents=[" kilo "])
    assert tenant_service.tenant_policy_block_reason("t1", "kilo") is None
    denied = tenant_service.tenant_policy_block_reason("t1", "other")
    assert denied and "other" in denied and "allowed" in denied

    _agent_policy(monkeypatch)
    assert tenant_service.tenant_policy_block_reason("t1", "anything") is None
    _agent_policy(monkeypatch, allowed_agents=[])
    assert tenant_service.tenant_policy_block_reason("t1", "anything") is None


def test_model_allowlist_blocks_unlisted_and_unknown_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _agent_policy(monkeypatch, allowed_agents=["kilo"], allowed_models=["m1"])
    assert tenant_service.tenant_policy_block_reason("t1", "kilo", "m1") is None
    assert tenant_service.tenant_policy_block_reason("t1", "kilo", None) is None
    denied = tenant_service.tenant_policy_block_reason("t1", "kilo", "m2")
    assert denied and "m2" in denied
    unknown = tenant_service.tenant_policy_block_reason("t1", "kilo", "")
    assert unknown and "unknown" in unknown

    _agent_policy(monkeypatch, allowed_models=[])
    assert tenant_service.tenant_policy_block_reason("t1", "kilo", "any") is None


def test_acl_fails_closed_for_missing_context_registry_tenant_or_bad_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    _manager(monkeypatch, {})
    assert "context" in (tenant_service.tenant_policy_block_reason("", "kilo") or "")
    assert "not registered" in (tenant_service.tenant_policy_block_reason("ghost", "kilo") or "")

    _manager(monkeypatch, {"allowed_agents": "kilo"})
    assert "invalid" in (tenant_service.tenant_policy_block_reason("t1", "kilo") or "")
    _manager(monkeypatch, {"allowed_models": ["m1", 3]})
    assert "invalid" in (tenant_service.tenant_policy_block_reason("t1", "kilo", "m1") or "")

    _manager(monkeypatch, None)
    assert "invalid metadata" in (tenant_service.tenant_policy_block_reason("t1", "kilo") or "")
    monkeypatch.setattr(tenant_service, "try_get_manager", lambda: None)
    assert "unavailable" in (tenant_service.tenant_policy_block_reason("t1", "kilo") or "")


def test_update_tenant_policy_normalizes_and_preserves_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mgr = _StubManager({"t1": _StubTenant("t1", {"note": "keep"})})
    monkeypatch.setattr(tenant_service, "_get_manager", lambda: mgr)

    result = tenant_service.update_tenant_policy(
        "t1", [" kilo ", "kilo", "", "cline"], ["m1", "m1", " m2 "]
    )
    assert result["tenant"]["metadata"] == {
        "note": "keep", "allowed_agents": ["kilo", "cline"],
        "allowed_models": ["m1", "m2"],
    }

    tenant_service.update_tenant_policy("t1", allowed_models=["m3"])
    assert mgr.tenants["t1"].metadata["allowed_agents"] == ["kilo", "cline"]
    tenant_service.update_tenant_policy("t1", allowed_agents=[])
    assert mgr.tenants["t1"].metadata["allowed_agents"] == []
    with pytest.raises(KeyError):
        tenant_service.update_tenant_policy("ghost", [])
    with pytest.raises(TypeError):
        tenant_service.update_tenant_policy("t1", allowed_agents=["x", 3])  # type: ignore[list-item]


def test_policy_route_is_admin_only_and_roundtrips_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.dashboard.routers import tenant as tenant_router

    mgr = _StubManager({"t1": _StubTenant("t1", {"note": "keep"})})
    monkeypatch.setattr(tenant_service, "_get_manager", lambda: mgr)
    monkeypatch.setattr(tenant_router, "has_feature", lambda flag: True)
    app = FastAPI()

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        raw = request.headers.get("X-Test-Roles", "")
        request.state.auth_roles = [x.strip() for x in raw.split(",") if x.strip()]
        return await call_next(request)

    app.include_router(tenant_router.router)
    client = TestClient(app)
    body = {"allowed_agents": ["kilo"], "allowed_models": ["m1"]}
    denied = client.put("/api/tenant/t1/policy", json=body)
    assert denied.status_code == 403
    allowed = client.put("/api/tenant/t1/policy", json=body, headers={"X-Test-Roles": "admin"})
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["tenant"]["metadata"] == {
        "note": "keep", "allowed_agents": ["kilo"], "allowed_models": ["m1"],
    }
    missing = client.put(
        "/api/tenant/ghost/policy", json=body, headers={"X-Test-Roles": "admin"}
    )
    assert missing.status_code == 404


def _spy_dispatch_impl(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    from maop.core.reliability.error_schema import new_result
    from maop.delegate.dispatch_core import Dispatcher, DispatchResult

    reached: list[tuple[str, str]] = []

    async def _impl(self: Any, agent: str, task: str, **kwargs: Any) -> Any:
        reached.append((agent, task))
        return DispatchResult(result=new_result(agent=agent, task=task, exit_code=0, stdout="ran"))

    monkeypatch.setattr(Dispatcher, "_dispatch_impl", _impl)
    return reached


def test_dispatch_agent_acl_blocks_before_dispatch_impl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.delegate.dispatch_core import Dispatcher

    _agent_policy(monkeypatch, allowed_agents=["kilo"], allowed_models=[])
    reached = _spy_dispatch_impl(monkeypatch)
    with tenant_context("t1"):
        denied = asyncio.run(Dispatcher(priority_queue=None).dispatch(agent="other", task="t"))
    assert denied.result.exit_code == 126
    assert "tenant 't1'" in (denied.result.error or "")
    assert reached == []

    with tenant_context("t1"):
        allowed = asyncio.run(Dispatcher(priority_queue=None).dispatch(agent="kilo", task="t"))
    assert allowed.result.exit_code == 0
    assert reached == [("kilo", "t")]


def test_dispatch_model_acl_blocks_after_model_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.delegate.dispatch_core import Dispatcher

    _agent_policy(monkeypatch, allowed_agents=["kilo"], allowed_models=["m1"])
    dispatcher = Dispatcher(priority_queue=None)
    monkeypatch.setattr(
        dispatcher, "_resolve_agent",
        lambda agent: SimpleNamespace(model="m2", capabilities=[]),
    )
    with tenant_context("t1"):
        denied = asyncio.run(
            dispatcher._dispatch_impl_inner("kilo", "t", trace_id="", routing_key="")
        )
    assert denied.result.exit_code == 126
    assert "m2" in (denied.result.error or "")


def test_scope_enforcement_propagates_tenant_context_to_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.dashboard.services import scope_enforcement

    seen: list[str] = []
    engine = SimpleNamespace()

    async def _run(**kwargs: Any) -> str:
        seen.append(current_tenant())
        return "ok"

    engine.run = _run
    monkeypatch.setattr(scope_enforcement, "_record_scope_policy", lambda *a, **k: None)
    with tenant_context("outer"):
        result = asyncio.run(
            scope_enforcement.run_with_scope_enforcement(engine, [], "", [], "tr", "t1")
        )
        assert current_tenant() == "outer"
    assert result == "ok"
    assert seen == ["t1"]
