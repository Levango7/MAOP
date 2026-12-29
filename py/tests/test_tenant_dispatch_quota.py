"""Per-tenant dispatch quota gate (QuotaManager resource ``dispatches``)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from maop.core.security.tenant_quota import (
    DISPATCH_QUOTA_RESOURCE,
    tenant_dispatch_quota_block_reason,
)
from maop.core.tenant.context import tenant_context


def _settings(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    from maop.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "tenant_quota_enforce", enabled)


def _enterprise(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("maop.config.edition.has_feature", lambda flag: True)


def _fake_consume(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, int]]:
    from maop.dashboard.services import billing_service

    calls: list[tuple[str, str, int]] = []

    def _consume(tenant_id: str, resource: str, amount: int = 1) -> dict[str, Any]:
        calls.append((tenant_id, resource, amount))
        return {"allowed": True}

    monkeypatch.setattr(billing_service, "consume_quota", _consume)
    return calls


def test_setting_defaults_off_and_env_can_enable(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config.settings import MAOPSettings

    monkeypatch.delenv("MAOP_TENANT_QUOTA_ENFORCE", raising=False)
    assert MAOPSettings().tenant_quota_enforce is False
    monkeypatch.setenv("MAOP_TENANT_QUOTA_ENFORCE", "1")
    assert MAOPSettings().tenant_quota_enforce is True


def test_disabled_is_noop_and_does_not_consume(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.dashboard.services import billing_service

    _settings(monkeypatch, False)
    _enterprise(monkeypatch)
    monkeypatch.setattr(
        billing_service, "consume_quota",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not consume")),
    )
    with tenant_context("t1"):
        assert tenant_dispatch_quota_block_reason(agent="kilo") is None


def test_enabled_consumes_dispatches_for_tenant_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    calls = _fake_consume(monkeypatch)
    with tenant_context("t1"):
        assert tenant_dispatch_quota_block_reason(agent="kilo") is None
    assert calls == [("t1", DISPATCH_QUOTA_RESOURCE, 1)]
    assert DISPATCH_QUOTA_RESOURCE == "dispatches"


def test_denied_quota_records_run_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.dashboard.services import billing_service

    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    monkeypatch.setattr(
        billing_service, "consume_quota",
        lambda tenant_id, resource, amount=1: {
            "allowed": False, "reason": "dispatches hard limit reached",
        },
    )
    recorded: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        "maop.core.security.dispatch_gate._record_policy",
        lambda *args, **kwargs: recorded.append((*args, kwargs)),
    )
    with tenant_context("t1"):
        reason = tenant_dispatch_quota_block_reason(
            agent="kilo", trace_id="trace-q", routing_key="rk",
        )
    assert reason == "dispatches hard limit reached"
    assert recorded and recorded[0][0:5] == (
        "trace-q", "kilo", "tenant_quota", "deny", reason,
    )


def test_missing_tenant_context_and_quota_error_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.dashboard.services import billing_service

    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    calls: list[Any] = []
    monkeypatch.setattr(
        billing_service, "consume_quota",
        lambda *a, **k: calls.append(a) or {"allowed": True},
    )
    with tenant_context(""):
        reason = tenant_dispatch_quota_block_reason(agent="kilo")
    assert reason and "tenant context" in reason
    assert calls == []

    def _boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("quota db down")

    monkeypatch.setattr(billing_service, "consume_quota", _boom)
    with tenant_context("t1"):
        reason = tenant_dispatch_quota_block_reason(agent="kilo")
    assert reason and "fail-closed" in reason


def _spy_dispatch_impl(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    from maop.core.reliability.error_schema import new_result
    from maop.delegate.dispatch_core import Dispatcher, DispatchResult

    reached: list[tuple[str, str]] = []

    async def _impl(self: Any, agent: str, task: str, **kwargs: Any) -> Any:
        reached.append((agent, task))
        return DispatchResult(result=new_result(agent=agent, task=task, exit_code=0, stdout="ran"))

    monkeypatch.setattr(Dispatcher, "_dispatch_impl", _impl)
    return reached


def test_dispatch_quota_blocks_before_dispatch_impl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.dashboard.services import billing_service
    from maop.delegate.dispatch_core import Dispatcher

    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    reached = _spy_dispatch_impl(monkeypatch)
    calls: list[tuple[str, str, int]] = []

    def _consume(tenant_id: str, resource: str, amount: int = 1) -> dict[str, Any]:
        calls.append((tenant_id, resource, amount))
        return {"allowed": len(calls) == 1, "reason": "quota exhausted"}

    monkeypatch.setattr(billing_service, "consume_quota", _consume)
    with tenant_context("t1"):
        first = asyncio.run(Dispatcher(priority_queue=None).dispatch(agent="kilo", task="t"))
        second = asyncio.run(Dispatcher(priority_queue=None).dispatch(agent="kilo", task="t"))
    assert first.result.exit_code == 0
    assert reached == [("kilo", "t")]
    assert second.result.exit_code == 126
    assert "quota exhausted" in (second.result.error or "")
    assert calls == [("t1", "dispatches", 1), ("t1", "dispatches", 1)]


def test_real_quota_manager_counts_and_enforces_dispatches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any,
) -> None:
    pytest.importorskip("maop.enterprise.quota", reason="enterprise quota manager required")
    from maop.enterprise.quota import QuotaManager

    from maop.dashboard.services import billing_service

    monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
    _settings(monkeypatch, True)
    _enterprise(monkeypatch)
    qm = QuotaManager(tmp_path / "quota.db", cache_ttl_s=0.0)
    qm.set_quota("t1", DISPATCH_QUOTA_RESOURCE, hard_limit=2)
    monkeypatch.setattr(billing_service, "_quota_manager", qm)

    with tenant_context("t1"):
        assert tenant_dispatch_quota_block_reason(agent="kilo") is None
        assert tenant_dispatch_quota_block_reason(agent="kilo") is None
        denied = tenant_dispatch_quota_block_reason(agent="kilo")
    assert denied and "dispatches" in denied
    assert qm.get_usage("t1", DISPATCH_QUOTA_RESOURCE).used == 2
