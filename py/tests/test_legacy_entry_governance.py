"""Legacy DAG/bridge entry points must honor scopes, tenant context and quota."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from maop.core.tenant.context import current_tenant


class _RecordingDispatcher:
    seen: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, config: Any = None) -> None:
        pass

    async def dispatch(self, **kwargs: Any) -> Any:
        _RecordingDispatcher.seen.append(
            {"tenant": current_tenant(), "kwargs": kwargs}
        )
        result = SimpleNamespace(
            stdout="ok", exit_code=0, error="", stderr="", ok=True,
            usage=None, model="",
        )
        return SimpleNamespace(result=result)


@pytest.fixture(autouse=True)
def _dispatcher(monkeypatch: pytest.MonkeyPatch):
    from maop.delegate import dispatch_core

    _RecordingDispatcher.seen = []
    monkeypatch.setattr(dispatch_core, "Dispatcher", _RecordingDispatcher)
    yield
    _RecordingDispatcher.seen = []


def _app() -> FastAPI:
    from maop.dashboard.routers import agent_proxy, dag

    app = FastAPI()

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.tenant_id = request.headers.get("X-Test-Tenant", "")
        return await call_next(request)

    app.include_router(dag.router)
    app.include_router(agent_proxy.router)
    return app


async def _post(app: FastAPI, path: str, payload: dict[str, Any], headers: dict[str, str] | None = None):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload, headers=headers or {})


def _dag_node(agent: str = "kilo") -> dict[str, Any]:
    return {"id": "n1", "type": "agent", "label": "step", "config": {"agent": agent}}


def test_legacy_dag_rejects_scope_outside_agent_card() -> None:
    import asyncio

    app = _app()
    resp = asyncio.run(_post(app, "/api/dag/execute", {
        "nodes": [_dag_node()], "edges": [], "scopes": ["admin"],
    }))
    assert resp.status_code == 403, resp.text
    assert "admin" in resp.text
    assert _RecordingDispatcher.seen == []


def test_legacy_dag_read_scope_uses_shadow_workdir(tmp_path) -> None:
    import asyncio

    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "a.txt").write_text("original", encoding="utf-8")
    app = _app()
    resp = asyncio.run(_post(app, "/api/dag/execute", {
        "nodes": [_dag_node()], "edges": [],
        "scopes": ["read"], "workdir": str(workdir),
    }))
    assert resp.status_code == 200, resp.text
    assert _RecordingDispatcher.seen
    seen = _RecordingDispatcher.seen[0]["kwargs"]["workdir"]
    assert seen != str(workdir)
    assert (workdir / "a.txt").read_text(encoding="utf-8") == "original"


def test_legacy_dag_unscoped_is_explicitly_recorded(monkeypatch, tmp_path) -> None:
    import asyncio

    from maop.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "legacy_scopes_required", False)
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: events.append({"kind": kind, **kw}),
    )
    resp = asyncio.run(_post(_app(), "/api/dag/execute", {
        "nodes": [_dag_node()], "edges": [],
    }))
    assert resp.status_code == 200, resp.text
    assert any(
        e.get("payload", {}).get("decision") == "legacy_unscoped" for e in events
    )


def test_bridge_populates_tenant_context_and_rejects_blocked_tenant(monkeypatch) -> None:
    import asyncio

    from maop.dashboard.services import tenant_service

    app = _app()
    resp = asyncio.run(_post(
        app, "/api/bridge/call",
        {"adapter": "kilo", "task": "review", "scopes": ["write"]},
        headers={"X-Test-Tenant": "acme"},
    ))
    assert resp.status_code == 200, resp.text
    assert _RecordingDispatcher.seen[0]["tenant"] == "acme"

    _RecordingDispatcher.seen = []
    monkeypatch.setattr(
        tenant_service, "execution_block_reason",
        lambda tenant_id: "tenant 'acme' is suspended",
    )
    denied = asyncio.run(_post(
        app, "/api/bridge/call",
        {"adapter": "kilo", "task": "review", "scopes": ["write"]},
        headers={"X-Test-Tenant": "acme"},
    ))
    assert denied.status_code == 403
    assert _RecordingDispatcher.seen == []


def test_bridge_rejects_unauthorized_scope_and_shadows_read(tmp_path) -> None:
    import asyncio

    app = _app()
    denied = asyncio.run(_post(
        app, "/api/bridge/call",
        {"adapter": "kilo", "task": "review", "scopes": ["admin"]},
    ))
    assert denied.status_code == 403, denied.text
    assert _RecordingDispatcher.seen == []

    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "a.txt").write_text("original", encoding="utf-8")
    allowed = asyncio.run(_post(
        app, "/api/bridge/call",
        {"adapter": "kilo", "task": "review", "scopes": ["read"],
         "kwargs": {"workdir": str(workdir)}},
    ))
    assert allowed.status_code == 200, allowed.text
    assert _RecordingDispatcher.seen[0]["kwargs"]["workdir"] != str(workdir)
    assert (workdir / "a.txt").read_text(encoding="utf-8") == "original"


def test_legacy_endpoints_are_covered_by_quota_patterns() -> None:
    pytest.importorskip("maop.enterprise.quota_middleware", reason="enterprise quota middleware required")
    from maop.dashboard._middleware_stack import _quota_path_patterns

    patterns = [(re.compile(p), r) for p, r in _quota_path_patterns()]
    for path in ("/api/dag/execute", "/api/bridge/call"):
        assert any(p.match(path) and r == "api_calls" for p, r in patterns), path
