"""Manual cancel must signal the owning asyncio task (so the CLI tree gets killed)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.dashboard.routers import engine_router


@pytest.mark.asyncio
async def test_cancel_signals_the_executing_task(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class _HangingEngine:
        async def run(self, **kwargs: Any) -> SimpleNamespace:
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            raise AssertionError("engine should have been cancelled")

    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _HangingEngine())
    app = FastAPI()

    @app.middleware("http")
    async def _admin(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.auth_identity = request.headers.get("X-Test-Identity", "alice")
        request.state.tenant_id = ""
        return await call_next(request)

    app.include_router(engine_router.router)
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    async with client:
        resp = await client.post(
            "/api/engine/delegate",
            json={"delegator": "zcode", "delegatee_app": "kilo", "task": "t", "scopes": []},
        )
        assert resp.status_code == 200, resp.text
        did = resp.json()["delegation_id"]

        approve_task = asyncio.create_task(client.post(
            f"/api/engine/delegate/{did}/approve", headers={"X-Test-Identity": "bob"},
        ))
        await asyncio.wait_for(started.wait(), timeout=10)
        cancel = await client.post(f"/api/engine/delegate/{did}/cancel")
        assert cancel.status_code == 200, cancel.text
        assert cancel.json()["status"] == "canceled"
        assert cancel.json()["cancel_signal"] is True

        try:
            await approve_task
        except (asyncio.CancelledError, RuntimeError):
            # BaseHTTPMiddleware turns a cancelled downstream task into
            # "No response returned"; either way the request was interrupted.
            pass
        else:  # pragma: no cover - cancellation should interrupt the request
            raise AssertionError("approve request should be interrupted by cancel")
        await asyncio.wait_for(cancelled.wait(), timeout=10)
        assert ledger.get(did)["status"] == "canceled"
        # The active-task registry must be cleaned up when the execution ends.
        from maop.dashboard.services.delegation_runtime import request_cancel

        assert request_cancel(did) is False


@pytest.mark.asyncio
async def test_foreign_worker_cancel_is_detected_via_ledger(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Another worker only flips the shared ledger; the executing worker notices it."""
    ledger = DelegationLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(engine_router, "_get_ledger", lambda: ledger)
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class _HangingEngine:
        async def run(self, **kwargs: Any) -> SimpleNamespace:
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            raise AssertionError("engine should have been cancelled")

    monkeypatch.setattr(engine_router, "_get_engine", lambda **kw: _HangingEngine())
    app = FastAPI()

    @app.middleware("http")
    async def _admin(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.auth_identity = request.headers.get("X-Test-Identity", "alice")
        request.state.tenant_id = ""
        return await call_next(request)

    app.include_router(engine_router.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/engine/delegate",
            json={"delegator": "zcode", "delegatee_app": "kilo", "task": "t", "scopes": []},
        )
        did = resp.json()["delegation_id"]
        approve_task = asyncio.create_task(client.post(
            f"/api/engine/delegate/{did}/approve", headers={"X-Test-Identity": "bob"},
        ))
        await asyncio.wait_for(started.wait(), timeout=10)

        # Simulate another worker that has no in-process task registry entry.
        assert ledger.cancel_dispatched(did) is True
        try:
            await asyncio.wait_for(approve_task, timeout=10)
        except (asyncio.CancelledError, RuntimeError):
            pass
        else:  # pragma: no cover
            raise AssertionError("ledger cancel should interrupt the executing request")
        await asyncio.wait_for(cancelled.wait(), timeout=10)
        assert ledger.get(did)["status"] == "canceled"
