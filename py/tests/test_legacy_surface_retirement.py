"""ADR-032: retired legacy memory/market/evolution APIs return 410 by default.

Existing tests opt back into legacy APIs in conftest; these tests remove the
switch for the production default, then restore it to prove the rollback.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from maop.dashboard._legacy_surfaces import is_legacy_surface_api
from maop.dashboard.server import app

RETIRED_GET_PATHS = [
    "/api/memory/stats",
    "/api/memory/search?q=x",
    "/api/evolution/cycles",
    "/api/evolve/status",
    "/api/mcp/marketplace/tools",
    "/api/vector/stats",
    "/api/graph/stats",
    "/api/knowledge/stats",
    "/api/knowledge-graph",
    "/api/chat/memory/stats",
    "/api/agents/upgrade/status",
    "/api/v1/memory/stats",
    "/api/v1/evolution/cycles",
]


def test_legacy_path_classifier_is_precise() -> None:
    for path in RETIRED_GET_PATHS:
        assert is_legacy_surface_api(path), path
    assert is_legacy_surface_api("/api/agents/opencode/memory") is True
    assert is_legacy_surface_api("/api/agents/opencode/evolve") is True
    assert is_legacy_surface_api("/api/agents/opencode/evolution-status") is True
    assert is_legacy_surface_api("/api/agents/opencode/upgrade/check") is True
    # Governance-owned endpoints and unrelated agent CRUD must not be caught.
    for path in (
        "/api/engine/delegate", "/api/run/delegations", "/api/audit/events",
        "/api/agents", "/api/agents/opencode", "/api/agents/opencode/routes",
        "/api/chat", "/api/chat/sessions", "/api/mcp/servers", "/api/models",
    ):
        assert is_legacy_surface_api(path) is False, path


def test_retired_legacy_apis_return_410_unless_rollback_switch_set(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.delenv("MAOP_LEGACY_SURFACES_ENABLED", raising=False)
    for path in RETIRED_GET_PATHS:
        response = client.get(path)
        assert response.status_code == 410, (path, response.status_code, response.text[:300])
        assert response.headers.get("X-MAOP-Legacy-Surface") == "retired"
        assert "retired" in response.json()["detail"].lower()

    # POST on a retired surface is rejected by the same path gate.
    response = client.post("/api/chat/memory/search", json={"query": "x"})
    assert response.status_code == 410

    # Rollback switch: the retained legacy router becomes reachable again.
    monkeypatch.setenv("MAOP_LEGACY_SURFACES_ENABLED", "1")
    response = client.get("/api/evolve/status")
    assert response.status_code != 410


def test_retired_api_dependency_does_not_break_websocket_handshake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: app-level HTTP gate once ran on /ws and raised TypeError.

    The dependency now accepts ``HTTPConnection`` and skips websocket scope,
    so the real /ws handler must still complete its hello/ping exchange.
    """
    monkeypatch.delenv("MAOP_LEGACY_SURFACES_ENABLED", raising=False)
    with TestClient(app).websocket_connect("/ws") as websocket:
        hello = websocket.receive_json()
        assert hello["type"] == "hello"
        websocket.send_text("ping")
        assert websocket.receive_json()["type"] == "pong"
