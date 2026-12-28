"""`/api/bridge/call` 必须走统一 Dispatcher，不得直接 CLIAdapter.execute。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.dashboard.routers import agent_proxy as agent_proxy_router


@pytest.fixture
def app_client(monkeypatch: pytest.MonkeyPatch):
    app = FastAPI()

    @app.middleware("http")
    async def _inject(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        return await call_next(request)

    app.include_router(agent_proxy_router.router)
    return TestClient(app)


def test_bridge_call_uses_governed_dispatcher(app_client, monkeypatch) -> None:
    from maop.config import loader as loader_mod
    from maop.delegate import dispatch_core as dc_mod

    seen: dict[str, Any] = {}

    class _FakeDispatcher:
        def __init__(self, config: Any = None) -> None:
            seen["config"] = config

        async def dispatch(self, **kwargs: Any) -> Any:
            seen.update(kwargs)
            return SimpleNamespace(
                result=SimpleNamespace(ok=True, stdout="bridge-ok", exit_code=0, error=""),
            )

    def _forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("bridge route must not call the unguarded adapter path")

    monkeypatch.setattr(loader_mod.ConfigLoader, "load", lambda self: {"sentinel": True})
    monkeypatch.setattr(dc_mod, "Dispatcher", _FakeDispatcher)
    monkeypatch.setattr(agent_proxy_router.agent_service, "bridge_call", _forbidden)

    resp = app_client.post(
        "/api/bridge/call",
        json={
            "adapter": "kilo", "task": "review", "scopes": ["write"],
            "kwargs": {"workdir": "/tmp/w"},
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"] == "bridge-ok"
    assert seen["agent"] == "kilo"
    assert seen["task"] == "review"
    assert seen["workdir"] == "/tmp/w"
    assert seen["trace_id"]
    assert seen["config"] == {"sentinel": True}


def test_bridge_call_rejects_ungoverned_kwargs(app_client) -> None:
    resp = app_client.post(
        "/api/bridge/call",
        json={"adapter": "kilo", "task": "review", "kwargs": {"api_key": "x"}},
    )
    assert resp.status_code == 400
    assert "unsupported bridge kwargs" in resp.text


def test_bridge_call_failure_is_502(app_client, monkeypatch) -> None:
    from maop.config import loader as loader_mod
    from maop.delegate import dispatch_core as dc_mod

    class _FailedDispatcher:
        def __init__(self, config: Any = None) -> None:
            pass

        async def dispatch(self, **kwargs: Any) -> Any:
            return SimpleNamespace(
                result=SimpleNamespace(ok=False, stdout="", exit_code=-2, error="not found"),
            )

    monkeypatch.setattr(loader_mod.ConfigLoader, "load", lambda self: {})
    monkeypatch.setattr(dc_mod, "Dispatcher", _FailedDispatcher)
    resp = app_client.post(
        "/api/bridge/call",
        json={"adapter": "kilo", "task": "review", "scopes": ["write"]},
    )
    assert resp.status_code == 502
