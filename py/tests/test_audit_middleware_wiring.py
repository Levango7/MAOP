"""AuditMiddleware is actually installed in the production security stack."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.dashboard._middleware_stack import setup_security_middleware


def _installed_middleware_names(app: FastAPI) -> list[str]:
    names: list[str] = []
    for mw in app.user_middleware:
        cls = getattr(mw, "cls", None) or getattr(mw, "middleware_class", None)
        if cls is not None:
            names.append(getattr(cls, "__name__", str(cls)))
    return names


def test_audit_middleware_is_on_production_stack() -> None:
    app = FastAPI()
    setup_security_middleware(app)
    names = _installed_middleware_names(app)
    assert "AuditMiddleware" in names, names
    assert names.index("MetricsMiddleware") < names.index("AuditMiddleware")
    assert names.index("AuditMiddleware") < names.index("AuthMiddleware")


def test_audit_middleware_records_write_with_identity(caplog: Any) -> None:
    from maop.core.security.middleware import AuditMiddleware

    app = FastAPI()

    @app.post("/api/probe")
    async def _probe() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(AuditMiddleware, enabled=True)

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        request.state.auth_identity = "alice"
        request.state.auth_roles = ["operator"]
        request.state.tenant_id = "tenant-a"
        return await call_next(request)

    caplog.set_level(logging.INFO, logger="maop.audit")
    with TestClient(app) as client:
        assert client.post("/api/probe").status_code == 200
    text = "\n".join(r.getMessage() for r in caplog.records if r.name == "maop.audit")
    assert "audit: method=POST path=/api/probe" in text
    assert "identity=alice" in text
    assert "roles=operator" in text
    assert "tenant=tenant-a" in text
