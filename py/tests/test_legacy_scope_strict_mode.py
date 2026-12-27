"""Opt-in strict scopes mode for legacy DAG and bridge entry points."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


class _RecordingDispatcher:
    seen: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, config: Any = None) -> None:
        self.config = config

    async def dispatch(self, **kwargs: Any) -> Any:
        self.seen.append(kwargs)
        return SimpleNamespace(
            result=SimpleNamespace(
                ok=True, stdout="ok", stderr="", error="", exit_code=0, usage=None, model=""
            )
        )


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> type[_RecordingDispatcher]:
    from maop.delegate import dispatch_core

    _RecordingDispatcher.seen = []
    monkeypatch.setattr(dispatch_core, "Dispatcher", _RecordingDispatcher)
    return _RecordingDispatcher


@pytest.fixture
def legacy_app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    from maop.dashboard.routers import agent_proxy, dag

    app = FastAPI()

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.tenant_id = ""
        return await call_next(request)

    app.include_router(dag.router)
    app.include_router(agent_proxy.router)
    monkeypatch.setattr(agent_proxy, "require_admin", lambda request: None)
    monkeypatch.setattr(dag, "require_admin", lambda request: None)
    return app


def _set_strict(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    from maop.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "legacy_scopes_required", enabled)


def _dag_payload(scopes: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "nodes": [
            {"id": "n1", "type": "agent", "label": "step", "config": {"agent": "kilo"}}
        ],
        "edges": [],
        **extra,
    }
    if scopes is not None:
        payload["scopes"] = scopes
    return payload


def test_setting_defaults_off_and_env_can_enable(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config.settings import MAOPSettings

    monkeypatch.delenv("MAOP_LEGACY_SCOPES_REQUIRED", raising=False)
    assert MAOPSettings().legacy_scopes_required is False
    monkeypatch.setenv("MAOP_LEGACY_SCOPES_REQUIRED", "1")
    assert MAOPSettings().legacy_scopes_required is True


def test_dag_strict_mode_rejects_omitted_scopes_before_dispatch(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_strict(monkeypatch, True)
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: events.append({"kind": kind, **kw}),
    )

    response = TestClient(legacy_app).post("/api/dag/execute", json=_dag_payload())

    assert response.status_code == 400, response.text
    assert "scopes" in response.text
    assert recorder.seen == []
    assert not any(
        e.get("payload", {}).get("decision") == "legacy_unscoped" for e in events
    )


def test_dag_default_compat_still_records_legacy_unscoped(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_strict(monkeypatch, False)
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "maop.core.run_events.record_run_event",
        lambda trace_id, kind, **kw: events.append({"kind": kind, **kw}),
    )

    response = TestClient(legacy_app).post("/api/dag/execute", json=_dag_payload())

    assert response.status_code == 200, response.text
    assert recorder.seen
    assert any(
        e.get("payload", {}).get("decision") == "legacy_unscoped" for e in events
    )


def test_dag_strict_mode_still_allows_explicit_scopes(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    _set_strict(monkeypatch, True)
    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "a.txt").write_text("original", encoding="utf-8")

    response = TestClient(legacy_app).post(
        "/api/dag/execute",
        json=_dag_payload(scopes=["read"], workdir=str(workdir)),
    )

    assert response.status_code == 200, response.text
    assert recorder.seen and recorder.seen[0]["workdir"] != str(workdir)


def test_bridge_strict_mode_rejects_omitted_scopes_before_dispatch(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_strict(monkeypatch, True)

    response = TestClient(legacy_app).post(
        "/api/bridge/call", json={"adapter": "kilo", "task": "review"}
    )

    assert response.status_code == 400, response.text
    assert "scopes" in response.text
    assert recorder.seen == []


def test_bridge_default_compat_still_allows_omitted_scopes(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_strict(monkeypatch, False)

    response = TestClient(legacy_app).post(
        "/api/bridge/call", json={"adapter": "kilo", "task": "review"}
    )

    assert response.status_code == 200, response.text
    assert recorder.seen


def test_bridge_strict_mode_still_allows_explicit_read_scope(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    _set_strict(monkeypatch, True)
    workdir = tmp_path / "work"
    workdir.mkdir()

    response = TestClient(legacy_app).post(
        "/api/bridge/call",
        json={
            "adapter": "kilo",
            "task": "review",
            "scopes": ["read"],
            "kwargs": {"workdir": str(workdir)},
        },
    )

    assert response.status_code == 200, response.text
    assert recorder.seen and recorder.seen[0]["workdir"] != str(workdir)


def test_dag_default_compat_logs_warning(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """省略 scopes 走兼容路径时必须留 WARNING（可观测，不用翻事件表找）。"""
    _set_strict(monkeypatch, False)
    monkeypatch.setattr("maop.core.run_events.record_run_event", lambda *a, **kw: None)
    with caplog.at_level("WARNING"):
        response = TestClient(legacy_app).post("/api/dag/execute", json=_dag_payload())
    assert response.status_code == 200, response.text
    messages = [r.getMessage() for r in caplog.records]
    assert any("legacy_unscoped" in m and "/api/dag/execute" in m for m in messages), messages


def test_bridge_default_compat_logs_warning(
    legacy_app: FastAPI,
    recorder: type[_RecordingDispatcher],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _set_strict(monkeypatch, False)
    monkeypatch.setattr("maop.core.run_events.record_run_event", lambda *a, **kw: None)
    with caplog.at_level("WARNING"):
        response = TestClient(legacy_app).post(
            "/api/bridge/call", json={"adapter": "kilo", "task": "review"}
        )
    assert response.status_code == 200, response.text
    messages = [r.getMessage() for r in caplog.records]
    assert any("legacy_unscoped" in m and "/api/bridge/call" in m for m in messages), messages
